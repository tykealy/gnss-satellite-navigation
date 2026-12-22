"""Reusable functions that score a trajectory (a list of positions over time).

Anyone on the team can call `evaluate_trajectory` on their own result, for example the position
from our own Single Point Positioning (SPP) code, and get the same set of numbers that we used
for the receiver's trajectory. Then `compare_trajectories` puts several results side by side.

Positions are East / North / Up metres (see `trajectory_analysis.to_enu`), one row per second.
"""

import numpy as np

if __package__:
    from .trajectory_analysis import position_spread
else:  # Notebook launched from lib/
    from trajectory_analysis import position_spread

MAX_NORMAL_STEP_S = 1.5  # A step longer than this in time is a gap in the data, not a normal second.


def align_by_time(times_s, positions, reference_times_s, reference_positions):
    """Keep only the seconds that exist in both trajectories, so they can be compared one to one.

    Times are matched to the nearest millisecond. Returns (positions, reference_positions) with the
    same number of rows, in time order.
    """
    key = np.round(np.asarray(times_s, dtype=float) * 1000).astype(np.int64)
    ref_key = np.round(np.asarray(reference_times_s, dtype=float) * 1000).astype(np.int64)
    _, in_a, in_b = np.intersect1d(key, ref_key, return_indices=True)
    return np.asarray(positions, dtype=float)[in_a], np.asarray(reference_positions, dtype=float)[in_b]


def difference_to_reference(positions, reference) -> dict:
    """How far each position is from the reference position, in metres.

    The reference is only a comparison, not the truth, so this is a *difference*, not an error.
    Returns bias (average difference) and rms (typical size) in East / North / Up, the horizontal
    and 3D rms, the 95th percentile of the horizontal distance, and the largest horizontal distance.
    """
    delta = np.asarray(positions, dtype=float) - np.asarray(reference, dtype=float)
    delta = delta[~np.isnan(delta).any(axis=1)]
    if len(delta) == 0:
        raise ValueError("no epochs where both trajectories have a position")
    horizontal = np.hypot(delta[:, 0], delta[:, 1])
    rms = np.sqrt((delta**2).mean(axis=0))
    return {
        "compared_epochs": int(len(delta)),
        "bias_east_m": float(delta[:, 0].mean()),
        "bias_north_m": float(delta[:, 1].mean()),
        "bias_up_m": float(delta[:, 2].mean()),
        "rms_east_m": float(rms[0]),
        "rms_north_m": float(rms[1]),
        "rms_up_m": float(rms[2]),
        "rms_horizontal_m": float(np.sqrt((horizontal**2).mean())),
        "rms_3d_m": float(np.sqrt((delta**2).sum(axis=1).mean())),
        "p95_horizontal_m": float(np.percentile(horizontal, 95)),
        "max_horizontal_m": float(horizontal.max()),
    }


def evaluate_trajectory(positions, *, times_s=None, reference=None, reference_times_s=None,
                        stationary=None, expected_step_s=1.0) -> dict:
    """Score a trajectory. Returns one flat dictionary of numbers (metres and seconds).

    positions         (N, 3) East / North / Up metres, one row per epoch. A row with NaN means "no position".
    times_s           N times in seconds. Default: 0, 1, 2 ... (one epoch per second).
    reference         optional trajectory to compare with. Same length as `positions`, unless both
                      `times_s` and `reference_times_s` are given: then only matching times are compared.
    stationary        optional `slice` of epochs when the receiver stood still, e.g. `period.epochs`.
                      We then also report the precision (spread) of those epochs.
    expected_step_s   the normal time between epochs, to work out availability.

    What is returned:
        epochs, positioned_epochs   rows given, and rows that have a position
        availability                positioned epochs / epochs that should exist for the time span
        duration_s, longest_gap_s   time covered, and the longest stretch without a new epoch
        route_length_m              total horizontal distance travelled
        median_step_m, max_step_m   typical and largest horizontal move in one normal epoch
        max_jump_m                  same as max_step_m (large = a sudden jump)
        std_*, cep*                 (only with `stationary`) see `trajectory_analysis.position_spread`
        diff_*                      (only with `reference`) see `difference_to_reference`
    """
    positions = np.asarray(positions, dtype=float)
    if positions.ndim != 2 or positions.shape[1] != 3 or len(positions) < 2:
        raise ValueError("positions must be an (N, 3) array with at least 2 rows")
    times = np.arange(len(positions)) * expected_step_s if times_s is None else np.asarray(times_s, dtype=float)
    if len(times) != len(positions):
        raise ValueError("times_s and positions must have the same length")

    has_position = ~np.isnan(positions).any(axis=1)
    duration = float(times[-1] - times[0])
    expected_epochs = round(duration / expected_step_s) + 1
    gaps = np.diff(times)

    # Horizontal move between neighbouring epochs; only count normal one-second steps.
    steps = np.hypot(*np.diff(positions[:, :2], axis=0).T)
    normal = (gaps <= MAX_NORMAL_STEP_S * expected_step_s) & has_position[1:] & has_position[:-1]
    steps = steps[normal]
    good = positions[has_position]
    route = float(np.hypot(*np.diff(good[:, :2], axis=0).T).sum()) if len(good) > 1 else 0.0

    result = {
        "epochs": int(len(positions)),
        "positioned_epochs": int(has_position.sum()),
        "availability": float(min(1.0, has_position.sum() / expected_epochs)),
        "duration_s": duration,
        "longest_gap_s": float(gaps.max()),
        "route_length_m": route,
        "median_step_m": float(np.median(steps)) if len(steps) else float("nan"),
        "max_step_m": float(steps.max()) if len(steps) else float("nan"),
    }
    result["max_jump_m"] = result["max_step_m"]

    if stationary is not None:
        still = positions[stationary]
        still = still[~np.isnan(still).any(axis=1)]
        result.update(position_spread(still))

    if reference is not None:
        reference = np.asarray(reference, dtype=float)
        if times_s is not None and reference_times_s is not None:
            own, ref = align_by_time(times, positions, reference_times_s, reference)
        elif len(reference) == len(positions):
            own, ref = positions, reference
        else:
            raise ValueError("reference needs the same length as positions, or both time arrays")
        result.update({f"diff_{name}": value for name, value in difference_to_reference(own, ref).items()})
    return result


def compare_trajectories(results: dict, names=None) -> dict:
    """Put several `evaluate_trajectory` results side by side.

    `results` maps a label (for example "SPP", "receiver") to one result dictionary. Returns a
    dictionary {metric: {label: value}}, ready for `pandas.DataFrame(...)`. Only metrics that every
    result has are kept, unless `names` picks the metrics to show (a missing value is NaN).
    """
    labels = list(results)
    if names is None:
        shared = set.intersection(*(set(r) for r in results.values()))
        names = [name for name in next(iter(results.values())) if name in shared]
    return {name: {label: results[label].get(name, float("nan")) for label in labels} for name in names}
