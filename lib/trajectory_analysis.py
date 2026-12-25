"""Tools for studying a trajectory (a list of positions over time).

Positions arrive as latitude, longitude and height. For analysis it is easier to think in metres,
so we convert them to East / North / Up (ENU) relative to one chosen point:

    East  = metres towards the east
    North = metres towards the north
    Up    = metres upwards
"""

from dataclasses import dataclass

import numpy as np

if __package__:
    from .constants.constants import WGS84_ECCENTRICITY_SQUARED, WGS84_SEMI_MAJOR_AXIS_M
else:  # Notebook launched from lib/
    from constants.constants import WGS84_ECCENTRICITY_SQUARED, WGS84_SEMI_MAJOR_AXIS_M


def geodetic_to_ecef(lat_deg, lon_deg, height_m):
    """Convert latitude, longitude, height to Earth-centred x, y, z in metres (WGS84)."""
    lat, lon = np.radians(lat_deg), np.radians(lon_deg)
    # Distance along the ellipsoid normal from the surface to the Earth's axis.
    radius = WGS84_SEMI_MAJOR_AXIS_M / np.sqrt(1 - WGS84_ECCENTRICITY_SQUARED * np.sin(lat) ** 2)
    x = (radius + height_m) * np.cos(lat) * np.cos(lon)
    y = (radius + height_m) * np.cos(lat) * np.sin(lon)
    z = (radius * (1 - WGS84_ECCENTRICITY_SQUARED) + height_m) * np.sin(lat)
    return np.stack([x, y, z], axis=-1)


def to_enu(lat_deg, lon_deg, height_m, origin=None):
    """Convert positions to an (N, 3) array of East, North, Up metres.

    `origin` is a (lat_deg, lon_deg, height_m) point that becomes (0, 0, 0).
    By default the first position is the origin.
    """
    lat_deg, lon_deg, height_m = (np.asarray(v, dtype=float) for v in (lat_deg, lon_deg, height_m))
    if origin is None:
        origin = (lat_deg[0], lon_deg[0], height_m[0])
    lat0, lon0 = np.radians(origin[0]), np.radians(origin[1])

    delta = geodetic_to_ecef(lat_deg, lon_deg, height_m) - geodetic_to_ecef(*origin)
    # Rotate the x, y, z difference so the axes point East, North and Up at the origin.
    rotation = np.array([
        [-np.sin(lon0), np.cos(lon0), 0],
        [-np.sin(lat0) * np.cos(lon0), -np.sin(lat0) * np.sin(lon0), np.cos(lat0)],
        [np.cos(lat0) * np.cos(lon0), np.cos(lat0) * np.sin(lon0), np.sin(lat0)],
    ])
    return delta @ rotation.T


def route_length_m(enu) -> float:
    """Total horizontal distance travelled, adding up the steps between neighbouring positions."""
    steps = np.diff(np.asarray(enu)[:, :2], axis=0)
    return float(np.hypot(steps[:, 0], steps[:, 1]).sum())


def summarize_trajectory(pvt: dict) -> dict:
    """The headline numbers for a NAV-PVT recording (see ubx_reader.load_nav_pvt)."""
    enu = to_enu(pvt["lat_deg"], pvt["lon_deg"], pvt["height_m"])
    differential = pvt["differential"]
    epochs = len(differential)
    # Time from the receiver's own clock (GPS time of week); wrap-safe within one week.
    duration_s = (pvt["itow_ms"][-1] - pvt["itow_ms"][0]) / 1000
    return {
        "epochs": epochs,
        "duration_s": float(duration_s),
        "route_length_m": route_length_m(enu),
        "single_epochs": int((~differential).sum()),
        "dgps_epochs": int(differential.sum()),
        "single_share": float((~differential).mean()),
        "dgps_share": float(differential.mean()),
        "east_range_m": float(np.ptp(enu[:, 0])),
        "north_range_m": float(np.ptp(enu[:, 1])),
    }


@dataclass(frozen=True)
class StationaryPeriod:
    """A stretch of epochs where the receiver was standing still.

    `start` is the first epoch and `end` is one past the last epoch, so the epochs are
    `slice(start, end)`. If the receiver never stood still at the start, start == end.
    """
    start: int
    end: int
    duration_s: float

    @property
    def epochs(self) -> slice:
        return slice(self.start, self.end)

    @property
    def count(self) -> int:
        return self.end - self.start


def find_initial_stationary_period(speed_m_s, itow_ms, *, speed_limit_m_s=0.3, sustained_epochs=5):
    """Find how long the receiver stood still at the start of the recording.

    The receiver reports its own speed. Standing still, that speed is noise of a few cm/s
    (in our recording never above 0.21 m/s). Walking is about 1 m/s. We say the walk has
    started at the first epoch where the speed stays above `speed_limit_m_s` for
    `sustained_epochs` epochs in a row. Asking for several epochs in a row stops one noisy
    reading from ending the stationary period too early.
    """
    speed = np.asarray(speed_m_s, dtype=float)
    itow = np.asarray(itow_ms)
    moving = speed > speed_limit_m_s
    # A window of `sustained_epochs` epochs is "all moving" when its count of moving epochs is full.
    counts = np.convolve(moving, np.ones(sustained_epochs, dtype=int), mode="valid")
    walking = np.flatnonzero(counts == sustained_epochs)
    end = int(walking[0]) if len(walking) else len(speed)
    duration_s = float(itow[end - 1] - itow[0]) / 1000 if end > 0 else 0.0
    return StationaryPeriod(start=0, end=end, duration_s=duration_s)


def position_spread(enu) -> dict:
    """Measure how much a set of positions is spread out around their own average.

    `enu` is an (N, 3) array of East, North, Up metres (see `to_enu`). When the receiver was
    standing still, every position should be the same, so the spread is the receiver's
    **precision**: how repeatable its answers are. It is NOT accuracy: a receiver can repeat
    the same wrong answer, which would look precise.

    Returns metres:
        std_east_m, std_north_m, std_up_m   standard deviation in each direction
        std_horizontal_m                    sqrt(std_east**2 + std_north**2)
        std_3d_m                            sqrt(std_east**2 + std_north**2 + std_up**2)
        cep50_m, cep95_m                    half / 95% of positions are within this horizontal
                                            distance of the average
        max_horizontal_m                    the largest horizontal distance from the average
    """
    enu = np.asarray(enu, dtype=float)
    if len(enu) < 2:
        raise ValueError("need at least two positions to measure a spread")
    east, north, up = np.std(enu, axis=0, ddof=1)  # sample standard deviation
    from_average = enu[:, :2] - enu[:, :2].mean(axis=0)
    horizontal = np.hypot(from_average[:, 0], from_average[:, 1])
    return {
        "std_east_m": float(east),
        "std_north_m": float(north),
        "std_up_m": float(up),
        "std_horizontal_m": float(np.hypot(east, north)),
        "std_3d_m": float(np.sqrt(east**2 + north**2 + up**2)),
        "cep50_m": float(np.percentile(horizontal, 50)),
        "cep95_m": float(np.percentile(horizontal, 95)),
        "max_horizontal_m": float(horizontal.max()),
    }


def lag1_autocorrelation(values) -> float:
    """How much each value looks like the one just before it, from -1 to +1.

    Near 0: the values are independent random noise. Near +1: they drift slowly, so
    neighbouring values are almost the same (the errors are not independent).
    """
    values = np.asarray(values, dtype=float)
    centred = values - values.mean()
    return float((centred[1:] * centred[:-1]).sum() / (centred * centred).sum())
