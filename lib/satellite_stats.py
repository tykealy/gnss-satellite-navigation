"""How many satellites did the receiver have, and how strong were their signals?

The numbers come from NAV-SAT (see ubx_reader.load_nav_sat). For every satellite and every second
the receiver tells us whether it knows about the satellite, whether it is receiving its signal, and
how strong that signal is. We use three words:

    visible   the receiver lists the satellite (it should be above the horizon)
    tracked   the receiver really receives its signal (signal strength above 0)
    used      the receiver used it to calculate the position

Signal strength is the carrier-to-noise ratio C/N0 in dB-Hz. Higher is stronger. Very roughly,
under open sky good signals are 40 dB-Hz or more, and below about 25 dB-Hz a signal is weak.
"""

import numpy as np

if __package__:
    from .ubx_reader import GNSS_NAMES
else:  # Notebook launched from lib/
    from ubx_reader import GNSS_NAMES


def counts_per_epoch(sat: dict) -> dict:
    """Count satellites every second, for each navigation system and for all of them together.

    Returns {"itow_ms": array, "visible": {...}, "tracked": {...}, "used": {...}}. Each inner
    dictionary maps a system name ("GPS", "Galileo", ... and "All") to an array with one
    count per epoch.
    """
    epochs, epoch_index = np.unique(sat["itow_ms"], return_inverse=True)
    flags = {
        "visible": np.ones(len(epoch_index), dtype=bool),
        "tracked": sat["cno_dbhz"] > 0,
        "used": sat["used"],
    }
    result = {"itow_ms": epochs}
    for kind, selected in flags.items():
        counts = {"All": np.bincount(epoch_index[selected], minlength=len(epochs))}
        for gnss_id in np.unique(sat["gnss_id"]):
            chosen = selected & (sat["gnss_id"] == gnss_id)
            counts[GNSS_NAMES.get(int(gnss_id), f"system {gnss_id}")] = np.bincount(
                epoch_index[chosen], minlength=len(epochs))
        result[kind] = counts
    return result


def mean_cno_per_epoch(sat: dict, *, used_only=True) -> dict:
    """The average signal strength (dB-Hz) of the satellites in each epoch.

    Only used satellites by default; with `used_only=False` all tracked ones (signal above 0).
    Returns {"itow_ms": array, "mean_cno_dbhz": array}. An epoch with no such satellite gets NaN.
    """
    selected = sat["used"] if used_only else sat["cno_dbhz"] > 0
    epochs, epoch_index = np.unique(sat["itow_ms"], return_inverse=True)
    totals = np.bincount(epoch_index[selected], weights=sat["cno_dbhz"][selected], minlength=len(epochs))
    counts = np.bincount(epoch_index[selected], minlength=len(epochs))
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(counts > 0, totals / counts, np.nan)
    return {"itow_ms": epochs, "mean_cno_dbhz": mean}


def cno_by_elevation(sat: dict, edges=(0, 10, 20, 30, 45, 60, 90)) -> dict:
    """Signal strength of tracked satellites, grouped by elevation angle.

    `edges` are the group boundaries in degrees; a group includes its lower edge, not its upper
    edge (the last group includes 90). Satellites with an unknown elevation or no signal are left out.
    Returns arrays with one entry per group: low_deg, high_deg, count, mean_dbhz, median_dbhz,
    p10_dbhz (10% of signals are weaker than this) and used_share (share the receiver used).
    """
    elevation = sat["elevation_deg"]
    tracked = (sat["cno_dbhz"] > 0) & ~np.isnan(elevation)
    names = ("low_deg", "high_deg", "count", "mean_dbhz", "median_dbhz", "p10_dbhz", "used_share")
    rows = {name: [] for name in names}
    for position, (low, high) in enumerate(zip(edges[:-1], edges[1:])):
        last = position == len(edges) - 2
        chosen = tracked & (elevation >= low) & ((elevation <= high) if last else (elevation < high))
        cno = sat["cno_dbhz"][chosen]
        rows["low_deg"].append(low)
        rows["high_deg"].append(high)
        rows["count"].append(int(chosen.sum()))
        rows["mean_dbhz"].append(float(cno.mean()) if len(cno) else np.nan)
        rows["median_dbhz"].append(float(np.median(cno)) if len(cno) else np.nan)
        rows["p10_dbhz"].append(float(np.percentile(cno, 10)) if len(cno) else np.nan)
        rows["used_share"].append(float(sat["used"][chosen].mean()) if len(cno) else np.nan)
    return {name: np.array(values) for name, values in rows.items()}
