"""Solve GPS single-point positioning from exported satellite states."""

import numpy as np
from pandas import DataFrame, Timestamp

from ..constants.constants import SPEED_OF_LIGHT_M_S
from .gps_satellite_state import _ecef_to_geodetic

class SPPSolution:
    """Fit one GPS observation epoch from a satellite-state DataFrame.

    The input must have one row per satellite.

    Attributes:
        timestamp: GPS observation time.
        x, y, z: Receiver ECEF coordinates in meters.
        latitude, longitude: WGS84 geodetic coordinates in degrees.
        height: Height above the WGS84 ellipsoid in meters.
        clock_bias: Receiver clock bias expressed in meters.
        iterations: Number of least-squares updates applied.
        converged: Whether the update reached the convergence tolerance.
        satellite_count: Number of satellites used in the solve.
        satellite_ids: Satellite identifiers in input row order.
        residuals: Final pseudorange residuals in meters, in satellite ID order.
        jacobian: Final Jacobian with rows in satellite ID order and columns
            for x, y, z, and clock bias.
    """

    timestamp: Timestamp
    x: float
    y: float
    z: float
    latitude: float
    longitude: float
    height: float
    clock_bias: float
    iterations: int
    converged: bool
    satellite_count: int
    satellite_ids: list[str]
    residuals: np.ndarray

    def __init__(
        self,
        satellite_states: DataFrame,
        *,
        max_iterations: int = 15,
        tolerance_m: float = 1e-3,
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

        satellite_positions = satellite_states[["x_m", "y_m", "z_m"]].to_numpy(dtype=float)
        corrected_pseudoranges = self.calculate_corrected_pseudoranges(satellite_states)
        if not np.isfinite(satellite_positions).all() or not np.isfinite(corrected_pseudoranges).all():
            raise ValueError("satellite positions and corrected pseudoranges must be finite")

        estimate = np.zeros(4)
        self.converged = False
        for self.iterations in range(1, max_iterations + 1):
            residuals, jacobian = self._linearize(estimate, satellite_positions, corrected_pseudoranges)
            update, _, rank, _ = np.linalg.lstsq(jacobian, residuals, rcond=None)
            if rank < estimate.size:
                raise ValueError("satellite geometry cannot determine position and clock bias")
            estimate += update
            if np.linalg.norm(update) <= tolerance_m:
                self.converged = True
                break

        self.timestamp = Timestamp(epochs.iloc[0])
        self.x, self.y, self.z, self.clock_bias = map(float, estimate)
        self.latitude, self.longitude, self.height = _ecef_to_geodetic(self.x, self.y, self.z)
        self.satellite_ids = satellites.tolist()
        self.satellite_count = len(self.satellite_ids)
        self.residuals, self.jacobian = self._linearize(
            estimate, satellite_positions, corrected_pseudoranges,
        )

    @property
    def position_geodetic(self) -> tuple[float, float, float]:
        """Receiver position as latitude and longitude in degrees, then height in meters."""
        return self.latitude, self.longitude, self.height

    @staticmethod
    def calculate_corrected_pseudoranges(satellite_states: DataFrame) -> np.ndarray:
        pseudoranges = satellite_states["pseudorange_m"].to_numpy(dtype=float)
        clock_offsets = satellite_states["satellite_clock_offset_s"].to_numpy(dtype=float)
        return pseudoranges + SPEED_OF_LIGHT_M_S * clock_offsets

    @staticmethod
    def _linearize(
        estimate: np.ndarray, satellite_positions: np.ndarray, corrected_pseudoranges: np.ndarray,
    ) -> tuple[np.ndarray, np.ndarray]:
        difference = estimate[:3] - satellite_positions
        ranges = np.linalg.norm(difference, axis=1)
        if np.any(ranges == 0):
            raise ValueError("receiver estimate coincides with a satellite position")
        residuals = corrected_pseudoranges - (ranges + estimate[3])
        jacobian = np.column_stack((difference / ranges[:, None], np.ones(len(ranges))))
        return residuals, jacobian

