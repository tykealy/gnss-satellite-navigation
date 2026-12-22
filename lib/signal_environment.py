"""Clues about what the surroundings did to the satellite signals.

Buildings and trees can hurt a GNSS receiver in two ways:

    Obstruction   something is in the way, so the signal arrives weak or not at all. Satellites in
                  the same part of the sky then get weaker *together*.
    Multipath     the signal bounces off a wall and arrives late, so the measured distance is wrong.
                  Bounced signals are usually weak, and the measured distance disagrees with the position.

We cannot see the surroundings, so we can only collect clues: signal strength (C/N0), which satellites
fade and in which direction, and the pseudorange residual (see ubx_reader.load_nav_sat). The
clues can support an explanation. They cannot prove it.
"""

import numpy as np

if __package__:
    from .ubx_reader import GNSS_NAMES
else:  # Notebook launched from lib/
    from ubx_reader import GNSS_NAMES

def fixed_satellites(sat: dict, rows=None, *, max_change_deg=2.0, min_readings=500) -> list[int]:
    """Satellites that hang at one spot in the sky (geostationary ones such as SBAS satellites).

    Satellites that circle the Earth cross the sky, so their elevation changes a lot. A satellite whose
    elevation changes by `max_change_deg` or less during the selected readings is fixed in the sky.
    The receiver often does not track these, so they would look like a blocked patch of sky. Returns
    their keys, `gnss_id * 1000 + sv_id`. A satellite needs at least `min_readings` readings to be judged.
    """
    selected = np.ones(len(sat["itow_ms"]), dtype=bool) if rows is None else np.asarray(rows, dtype=bool)
    selected = selected & ~np.isnan(sat["elevation_deg"])
    key = sat["gnss_id"] * 1000 + sat["sv_id"]
    fixed = []
    for satellite in np.unique(key[selected]):
        elevation = sat["elevation_deg"][selected & (key == satellite)]
        if len(elevation) >= min_readings and np.ptp(elevation) <= max_change_deg:
            fixed.append(int(satellite))
    return fixed


def residual_rms_by(sat: dict, values, edges) -> dict:
    """Group the used satellites by `values` (for example C/N0 or elevation) and measure the residuals.

    `values` has one entry per row of `sat`. Group i holds values from edges[i] up to (not including)
    edges[i + 1]; the last group includes its upper edge. Returns arrays: low, high, count, rms_m
    (root mean square of the residual) and p95_abs_m (95% of residuals are smaller than this).
    """
    values = np.asarray(values, dtype=float)
    chosen_rows = sat["used"] & ~np.isnan(values)
    result = {"low": [], "high": [], "count": [], "rms_m": [], "p95_abs_m": []}
    for position, (low, high) in enumerate(zip(edges[:-1], edges[1:])):
        last = position == len(edges) - 2
        rows = chosen_rows & (values >= low) & ((values <= high) if last else (values < high))
        residual = sat["pr_residual_m"][rows]
        result["low"].append(low)
        result["high"].append(high)
        result["count"].append(int(rows.sum()))
        result["rms_m"].append(float(np.sqrt(np.mean(residual**2))) if len(residual) else np.nan)
        result["p95_abs_m"].append(float(np.percentile(np.abs(residual), 95)) if len(residual) else np.nan)
    return {name: np.array(values_) for name, values_ in result.items()}


def sky_grid(sat: dict, *, rows=None, azimuth_step=45, elevation_edges=(10, 30, 50, 70, 90),
             exclude_keys=()) -> dict:
    """Average signal strength for each patch of the sky (compass direction x elevation).

    `rows` is an optional True/False array to pick a part of the recording, for example only the walk.
    `exclude_keys` lists satellites to leave out (`gnss_id * 1000 + sv_id`), typically the result of
    `fixed_satellites`. Returns 2-D arrays shaped (elevation groups, azimuth groups):
        mean_cno_dbhz   average C/N0 of the satellites the receiver tracked in this patch
        tracked_share   share of the listed satellites in this patch that the receiver really tracked
        count           number of readings (listed satellites) in this patch
    plus azimuth_start (compass start of each column) and elevation_low / elevation_high (each row).
    """
    selected = np.ones(len(sat["itow_ms"]), dtype=bool) if rows is None else np.asarray(rows, dtype=bool)
    selected = selected & ~np.isnan(sat["elevation_deg"]) & ~np.isnan(sat["azimuth_deg"])
    if len(exclude_keys):
        selected &= ~np.isin(sat["gnss_id"] * 1000 + sat["sv_id"], list(exclude_keys))

    azimuth_edges = np.arange(0, 360 + azimuth_step, azimuth_step)
    shape = (len(elevation_edges) - 1, len(azimuth_edges) - 1)
    mean_cno, tracked_share, count = np.full(shape, np.nan), np.full(shape, np.nan), np.zeros(shape, dtype=int)
    for row, (low, high) in enumerate(zip(elevation_edges[:-1], elevation_edges[1:])):
        last_row = row == shape[0] - 1
        in_row = selected & (sat["elevation_deg"] >= low) & ((sat["elevation_deg"] <= high) if last_row else (sat["elevation_deg"] < high))
        for column in range(shape[1]):
            in_patch = in_row & (sat["azimuth_deg"] >= azimuth_edges[column]) & (sat["azimuth_deg"] < azimuth_edges[column + 1])
            tracked = in_patch & (sat["cno_dbhz"] > 0)
            count[row, column] = in_patch.sum()
            if in_patch.any():
                tracked_share[row, column] = tracked.sum() / in_patch.sum()
            if tracked.any():
                mean_cno[row, column] = sat["cno_dbhz"][tracked].mean()
    return {"azimuth_start": azimuth_edges[:-1], "azimuth_step": azimuth_step,
            "elevation_low": np.array(elevation_edges[:-1]), "elevation_high": np.array(elevation_edges[1:]),
            "mean_cno_dbhz": mean_cno, "tracked_share": tracked_share, "count": count}


def epoch_signal_metrics(sat: dict) -> dict:
    """Summarize the signals of each epoch in a few numbers (arrays with one entry per epoch).

        itow_ms              the epoch
        mean_cno_dbhz        average signal strength of the used satellites
        rms_residual_m       root mean square of the used satellites' pseudorange residuals
        mean_elevation_deg   average elevation of the used satellites
        tracked, used        number of satellites tracked / used
        used_below_30deg     number of used satellites lower than 30 degrees above the horizon
    """
    epochs, index = np.unique(sat["itow_ms"], return_inverse=True)
    count = len(epochs)
    used = sat["used"]
    used_count = np.bincount(index[used], minlength=count)

    def mean_of_used(values):
        ok = used & ~np.isnan(values)
        n = np.bincount(index[ok], minlength=count)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(n > 0, np.bincount(index[ok], weights=values[ok], minlength=count) / n, np.nan)

    low = used & (sat["elevation_deg"] < 30)
    return {
        "itow_ms": epochs,
        "mean_cno_dbhz": mean_of_used(sat["cno_dbhz"].astype(float)),
        "rms_residual_m": np.sqrt(mean_of_used(sat["pr_residual_m"] ** 2)),
        "mean_elevation_deg": mean_of_used(sat["elevation_deg"]),
        "tracked": np.bincount(index[sat["cno_dbhz"] > 0], minlength=count),
        "used": used_count,
        "used_below_30deg": np.bincount(index[low], minlength=count),
    }


def compare_to_typical(metrics: dict, window, baseline, names=None) -> list[dict]:
    """Compare one stretch of time with the usual values, metric by metric.

    `window` and `baseline` are True/False arrays over the epochs of `metrics`. For each metric
    we return the average inside the window, the usual (median) value over the baseline, the range
    in which the baseline lies 90% of the time (5th to 95th percentile), and whether the window
    average falls outside that range.
    """
    names = names or [name for name in metrics if name != "itow_ms"]
    rows = []
    for name in names:
        values = np.asarray(metrics[name], dtype=float)
        during = float(np.nanmean(values[window]))
        low, typical, high = np.nanpercentile(values[baseline], [5, 50, 95])
        rows.append({"metric": name, "during": during, "typical": float(typical),
                     "low_5": float(low), "high_95": float(high),
                     "outside": bool(during < low or during > high)})
    return rows


def circular_mean_deg(azimuths_deg) -> float:
    """The average compass direction (so that 350 and 10 degrees average to 0, not 180)."""
    radians = np.radians(np.asarray(azimuths_deg, dtype=float))
    return float(np.degrees(np.arctan2(np.sin(radians).mean(), np.cos(radians).mean())) % 360)


def azimuth_concentration(azimuths_deg) -> float:
    """How much a set of compass directions point the same way: 1 = identical, 0 = evenly spread."""
    radians = np.radians(np.asarray(azimuths_deg, dtype=float))
    return float(np.hypot(np.cos(radians).mean(), np.sin(radians).mean()))


def signal_drops(sat: dict, start_itow_ms, end_itow_ms, *, reference_s=180, skip_s=12, min_readings=4) -> dict:
    """Which satellites got weaker during a stretch of time, and in which direction are they?

    For every satellite we compare its average C/N0 during [start, end] with its average in the
    `reference_s` seconds before and after (leaving out `skip_s` seconds next to the stretch, so the
    edges of the problem do not blur the comparison). Only readings with a signal (C/N0 above 0)
    count, and a satellite needs at least `min_readings` in both periods.

    Returns arrays sorted from the largest drop: system, sv_id, baseline_dbhz, during_dbhz,
    drop_db, elevation_deg and azimuth_deg (average direction during the stretch).
    """
    start, end = float(start_itow_ms), float(end_itow_ms)
    itow = sat["itow_ms"].astype(float)
    tracked = (sat["cno_dbhz"] > 0) & ~np.isnan(sat["elevation_deg"]) & ~np.isnan(sat["azimuth_deg"])
    during = tracked & (itow >= start) & (itow <= end)
    before = (itow >= start - 1000 * reference_s) & (itow < start - 1000 * skip_s)
    after = (itow > end + 1000 * skip_s) & (itow <= end + 1000 * reference_s)
    baseline = tracked & (before | after)

    key = sat["gnss_id"] * 1000 + sat["sv_id"]
    rows = []
    for satellite in np.unique(key[during]):
        now, usual = during & (key == satellite), baseline & (key == satellite)
        if now.sum() < min_readings or usual.sum() < min_readings:
            continue
        rows.append((
            sat["cno_dbhz"][usual].mean() - sat["cno_dbhz"][now].mean(),
            GNSS_NAMES.get(int(satellite // 1000), "?"), int(satellite % 1000),
            sat["cno_dbhz"][usual].mean(), sat["cno_dbhz"][now].mean(),
            sat["elevation_deg"][now].mean(), circular_mean_deg(sat["azimuth_deg"][now]),
        ))
    rows.sort(key=lambda row: row[0], reverse=True)
    names = ("drop_db", "system", "sv_id", "baseline_dbhz", "during_dbhz", "elevation_deg", "azimuth_deg")
    return {name: np.array([row[i] for row in rows]) for i, name in enumerate(names)}
