"""Dilution of precision (DOP): a score for how good the layout of the satellites is.

Imagine finding your position from distances to a few satellites. If the satellites are spread
all around the sky, the distances pin you down well. If they are bunched in one corner, a small
distance error moves your position a lot. DOP turns the layout into one number:

    DOP below 1   ideal           2 to 5   good           above 10   poor
    1 to 2        excellent       5 to 10  moderate

    PDOP  3D position            HDOP  horizontal (East and North)
    VDOP  vertical (Up)          TDOP  receiver clock          GDOP  everything together

DOP describes the **geometry only**. It does not say how big the real error was. The real
error is roughly DOP times the error in the individual distance measurements.
"""

import numpy as np


def geometry_dop(elevation_deg, azimuth_deg) -> dict:
    """Calculate the DOP values from the direction of each satellite.

    Each satellite is a direction from the receiver, given as elevation (angle above the
    horizon) and azimuth (compass direction). We turn it into a unit vector pointing East,
    North and Up, and build the matrix G with one row per satellite:

        row = [east, north, up, 1]    (the 1 is for the receiver clock error)

    Then Q = inverse(G^T G), and the DOP values are square roots of sums of its diagonal.
    Needs at least 4 satellites. Raises numpy.linalg.LinAlgError if they all lie in a line
    or a plane so that the position cannot be found.
    """
    elevation = np.radians(np.asarray(elevation_deg, dtype=float))
    azimuth = np.radians(np.asarray(azimuth_deg, dtype=float))
    if elevation.shape != azimuth.shape or elevation.ndim != 1:
        raise ValueError("elevation and azimuth must be 1-D lists of the same length")
    if len(elevation) < 4:
        raise ValueError("need at least 4 satellites to calculate DOP")

    east = np.cos(elevation) * np.sin(azimuth)
    north = np.cos(elevation) * np.cos(azimuth)
    up = np.sin(elevation)
    geometry = np.column_stack([east, north, up, np.ones(len(elevation))])

    q = np.linalg.inv(geometry.T @ geometry)
    horizontal = q[0, 0] + q[1, 1]
    return {
        "pdop": float(np.sqrt(horizontal + q[2, 2])),
        "hdop": float(np.sqrt(horizontal)),
        "vdop": float(np.sqrt(q[2, 2])),
        "tdop": float(np.sqrt(q[3, 3])),
        "gdop": float(np.sqrt(np.trace(q))),
    }


def dop_per_epoch(sat: dict, *, used_only=True) -> dict:
    """Calculate DOP for every epoch of a NAV-SAT recording (see ubx_reader.load_nav_sat).

    With `used_only=True` (default) only satellites the receiver used in its position are
    counted, because only those shape the real solution. Epochs with fewer than 4 such
    satellites, or with a degenerate layout, get NaN.

    Returns arrays with one entry per epoch: itow_ms, num_sats, pdop, hdop, vdop, tdop, gdop.
    """
    keep = sat["used"] if used_only else np.ones(len(sat["used"]), dtype=bool)
    itow = sat["itow_ms"][keep]
    elevation = sat["elevation_deg"][keep]
    azimuth = sat["azimuth_deg"][keep]

    epochs, starts, counts = np.unique(itow, return_index=True, return_counts=True)
    names = ("pdop", "hdop", "vdop", "tdop", "gdop")
    result = {name: np.full(len(epochs), np.nan) for name in names}
    for i, (start, count) in enumerate(zip(starts, counts)):
        window = slice(start, start + count)
        try:
            values = geometry_dop(elevation[window], azimuth[window])
        except (ValueError, np.linalg.LinAlgError):
            continue  # too few satellites or a degenerate layout: leave NaN
        for name in names:
            result[name][i] = values[name]
    return {"itow_ms": epochs, "num_sats": counts, **result}


def compare_dop(own: dict, receiver: dict, names=("pdop", "hdop", "vdop")) -> dict:
    """Compare our DOP with the receiver's own DOP on the epochs both have.

    `receiver` comes from ubx_reader.load_nav_dop. For each name returns the number of epochs
    compared and the mean, 95th-percentile and largest absolute difference.
    """
    common, own_index, receiver_index = np.intersect1d(
        own["itow_ms"], receiver["itow_ms"], return_indices=True)
    result = {}
    for name in names:
        difference = np.abs(own[name][own_index] - receiver[name][receiver_index])
        difference = difference[~np.isnan(difference)]
        result[name] = {
            "epochs": int(len(difference)),
            "mean_abs": float(difference.mean()),
            "p95_abs": float(np.percentile(difference, 95)),
            "max_abs": float(difference.max()),
        }
    return result
