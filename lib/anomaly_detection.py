"""Find abnormal moments in a recorded trajectory.

"Abnormal" has to be measured against what is normal for this recording. So every rule compares a
value with the usual value and with the usual scatter of that value, using the median and the
MAD (median absolute deviation). These are not thrown off by the few strange values we are looking for,
unlike the average and the standard deviation.

    threshold = median + k * (1.4826 * MAD)        (1.4826 * MAD behaves like a standard deviation)

The rules (each one flags single epochs):

    time_gap         the receiver sent nothing for more than 1.5 s before this epoch
    speed_jump       the speed implied by the position change is far above the usual walking speed
    height_jump      the height changed far more than usual in one second
    poor_accuracy    the receiver's own horizontal accuracy estimate is far worse than usual
    few_satellites   the receiver used several satellites fewer than usual

Flagged epochs close together are merged into one "event". An event is **major** when more than
one rule fired, or when the speed jumped, or when the accuracy estimate was poor. Events with only
a height jump, only few satellites, or only a time gap are **minor**: a single height change of
about 1 m in one second happens now and then even when nothing is wrong.
"""

from dataclasses import dataclass

import numpy as np

KINDS = ("time_gap", "speed_jump", "height_jump", "poor_accuracy", "few_satellites")
MAX_NORMAL_STEP_S = 1.5  # a gap between epochs longer than this is a time gap


def robust_threshold(values, k: float) -> tuple[float, float, float]:
    """Return (median, robust spread, median + k * spread), ignoring NaN values."""
    values = np.asarray(values, dtype=float)
    median = np.nanmedian(values)
    spread = 1.4826 * np.nanmedian(np.abs(values - median))
    return float(median), float(spread), float(median + k * spread)


def step_measures(itow_ms, enu, height_m) -> dict:
    """For each epoch, how far it moved since the previous epoch.

    All arrays have one entry per epoch. The first epoch, and any epoch that follows a time gap,
    has NaN because we cannot tell how fast the receiver moved across missing time.
        seconds_since_previous   time since the previous epoch
        implied_speed_m_s        horizontal distance moved divided by the time, in m/s
        height_change_m          absolute height change since the previous epoch
    """
    itow = np.asarray(itow_ms, dtype=float)
    enu = np.asarray(enu, dtype=float)
    seconds = np.full(len(itow), np.nan)
    seconds[1:] = np.diff(itow) / 1000
    horizontal = np.full(len(itow), np.nan)
    horizontal[1:] = np.hypot(*np.diff(enu[:, :2], axis=0).T)
    height = np.full(len(itow), np.nan)
    height[1:] = np.abs(np.diff(np.asarray(height_m, dtype=float)))

    contiguous = seconds <= MAX_NORMAL_STEP_S
    with np.errstate(invalid="ignore", divide="ignore"):
        speed = np.where(contiguous, horizontal / seconds, np.nan)
    return {
        "seconds_since_previous": seconds,
        "implied_speed_m_s": speed,
        "height_change_m": np.where(contiguous, height, np.nan),
    }


def flag_epochs(pvt: dict, enu, *, walking_from: int = 0, k: float = 4.0, fewer_satellites_by: int = 4) -> dict:
    """Mark the abnormal epochs, one True/False array per rule in KINDS.

    `walking_from` is the first epoch of the walk (the end of the stationary period). The usual
    speed and height change are measured on the walking part only, since standing still is
    not a normal walk. Rules that need "normal walking" are applied from that epoch on.
    """
    measures = step_measures(pvt["itow_ms"], enu, pvt["height_m"])
    count = len(pvt["itow_ms"])
    walking = np.arange(count) >= walking_from

    flags = {"time_gap": measures["seconds_since_previous"] > MAX_NORMAL_STEP_S}
    for kind, name in (("speed_jump", "implied_speed_m_s"), ("height_jump", "height_change_m")):
        values = measures[name]
        threshold = robust_threshold(values[walking], k)[2]
        with np.errstate(invalid="ignore"):
            flags[kind] = walking & (values > threshold)
    flags["poor_accuracy"] = pvt["h_acc_m"] > robust_threshold(pvt["h_acc_m"], k)[2]
    flags["few_satellites"] = pvt["num_sv"] <= np.median(pvt["num_sv"]) - fewer_satellites_by
    return {kind: np.asarray(flags[kind], dtype=bool) for kind in KINDS}


@dataclass(frozen=True)
class Event:
    """A group of nearby abnormal epochs."""
    start: int                  # first epoch index
    end: int                    # last epoch index (inclusive)
    start_min: float            # minutes since the first epoch
    end_min: float
    kinds: tuple                # which rules fired
    east_m: float               # position at the start of the event (metres from the first position)
    north_m: float
    max_speed_m_s: float        # largest implied speed in the event (NaN if not measurable)
    max_height_change_m: float
    max_h_acc_m: float
    min_satellites: int

    @property
    def is_major(self) -> bool:
        return len(self.kinds) >= 2 or "speed_jump" in self.kinds or "poor_accuracy" in self.kinds


def group_events(flags: dict, pvt: dict, enu, *, merge_within_s: float = 10.0) -> list[Event]:
    """Merge flagged epochs that are within `merge_within_s` seconds of each other into events."""
    itow = np.asarray(pvt["itow_ms"], dtype=float)
    flagged = np.flatnonzero(np.any([flags[kind] for kind in KINDS], axis=0))
    if len(flagged) == 0:
        return []

    measures = step_measures(pvt["itow_ms"], enu, pvt["height_m"])
    groups, current = [], [flagged[0]]
    for index in flagged[1:]:
        if (itow[index] - itow[current[-1]]) / 1000 <= merge_within_s:
            current.append(index)
        else:
            groups.append(current)
            current = [index]
    groups.append(current)

    events = []
    for group in groups:
        first, last = group[0], group[-1]
        window = slice(first, last + 1)
        speed = measures["implied_speed_m_s"][window]
        height = measures["height_change_m"][window]
        events.append(Event(
            start=int(first), end=int(last),
            start_min=float((itow[first] - itow[0]) / 60000), end_min=float((itow[last] - itow[0]) / 60000),
            kinds=tuple(kind for kind in KINDS if flags[kind][group].any()),
            east_m=float(enu[first, 0]), north_m=float(enu[first, 1]),
            max_speed_m_s=float(np.nanmax(speed)) if not np.all(np.isnan(speed)) else float("nan"),
            max_height_change_m=float(np.nanmax(height)) if not np.all(np.isnan(height)) else float("nan"),
            max_h_acc_m=float(np.max(pvt["h_acc_m"][window])),
            min_satellites=int(np.min(pvt["num_sv"][window])),
        ))
    return events


def fix_type_changes(differential) -> np.ndarray:
    """Indices of the epochs where the receiver switched between SINGLE and DGPS."""
    return np.flatnonzero(np.diff(np.asarray(differential, dtype=int)) != 0) + 1
