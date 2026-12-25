"""Single-epoch SPP with an optional initial ECEF position and clock bias."""

import numpy as np
from numpy.typing import ArrayLike
from pandas import DataFrame

from .gps_satellite_state import _ecef_to_geodetic
from .ssp_solution import SPPSolution


class WarmStartSPPSolution(SPPSolution):
    """Use [X, Y, Z, clock bias] in metres as a starting point, without a prior constraint."""

    def __init__(
        self,
        satellite_states: DataFrame,
        *,
        initial_estimate: ArrayLike | None = None,
        max_iterations: int = 10,
        tolerance_m: float = 0.01,
        weights: ArrayLike | None = None,
    ) -> None:
        if max_iterations < 1 or not np.isfinite(tolerance_m) or tolerance_m <= 0:
            raise ValueError("max_iterations and tolerance_m must be positive")
        if len(satellite_states) < 4:
            raise ValueError("at least four satellites are required")
        epochs = satellite_states["observation_epoch_gps"]
        if epochs.isna().any() or epochs.nunique() != 1:
            raise ValueError("satellite states must belong to one observation epoch")
        satellites = satellite_states["satellite"]
        if satellites.isna().any() or not satellites.is_unique:
            raise ValueError("expected one observation per satellite")

        positions = satellite_states[["x_m", "y_m", "z_m"]].to_numpy(dtype=float)
        ranges = self.calculate_corrected_pseudoranges(satellite_states)
        if not np.isfinite(positions).all() or not np.isfinite(ranges).all():
            raise ValueError("satellite positions and corrected pseudoranges must be finite")

        estimate = np.zeros(4) if initial_estimate is None else np.array(initial_estimate, dtype=float, copy=True)
        if estimate.shape != (4,) or not np.isfinite(estimate).all():
            raise ValueError("initial_estimate must contain four finite values in metres")
        scale = None
        if weights is not None:
            w = np.asarray(weights, dtype=float)
            if w.shape != ranges.shape or not np.isfinite(w).all() or (w <= 0).any():
                raise ValueError("expected one finite positive weight per satellite")
            scale = np.sqrt(w)

        self.converged = False
        for self.iterations in range(1, max_iterations + 1):
            residuals, jacobian = self._linearize(estimate, positions, ranges)
            if scale is not None:
                jacobian = jacobian * scale[:, None]
                residuals = residuals * scale
            update, _, rank, _ = np.linalg.lstsq(jacobian, residuals, rcond=None)
            if rank < 4:
                raise ValueError("satellite geometry cannot determine position and clock bias")
            estimate += update
            if np.linalg.norm(update) <= tolerance_m:
                self.converged = True
                break

        self.timestamp = epochs.iloc[0]
        self.x, self.y, self.z, self.clock_bias = map(float, estimate)
        self.latitude, self.longitude, self.height = _ecef_to_geodetic(self.x, self.y, self.z)
        self.satellite_ids = satellites.tolist()
        self.satellite_count = len(satellites)
        self.residuals, self.jacobian = self._linearize(estimate, positions, ranges)
