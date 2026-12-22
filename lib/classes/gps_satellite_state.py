"""Compute GPS satellite states from RINEX observations and broadcast ephemerides."""

from dataclasses import dataclass, field
from datetime import datetime
from math import atan2, cos, degrees, hypot, isfinite, sin, sqrt

import numpy as np
import xarray as xr

if __package__:
    from ..constants.constants import (
        GPS_EARTH_ROTATION_RATE_RAD_S, GPS_EPOCH, GPS_GRAVITATIONAL_CONSTANT_M3_S2,
        SPEED_OF_LIGHT_M_S, WGS84_ECCENTRICITY_SQUARED, WGS84_SEMI_MAJOR_AXIS_M,
    )
else:  # Notebook launched from lib/
    from constants import (
        GPS_EARTH_ROTATION_RATE_RAD_S, GPS_EPOCH, GPS_GRAVITATIONAL_CONSTANT_M3_S2,
        SPEED_OF_LIGHT_M_S, WGS84_ECCENTRICITY_SQUARED, WGS84_SEMI_MAJOR_AXIS_M,
    )

GPS_PSEUDORANGE_CODES = {"L1": "C1C", "L2": "C2X"}

_SECOND = np.timedelta64(1, "s")
_NAV_FIELDS = (
    "SVclockBias", "SVclockDrift", "SVclockDriftRate", "GPSWeek", "Toe",
    "sqrtA", "Eccentricity", "M0", "DeltaN", "omega", "Cuc", "Cus",
    "Crc", "Crs", "Io", "IDOT", "Cic", "Cis", "Omega0", "OmegaDot",
)


@dataclass(frozen=True)
class GpsSatelliteState:
    satellite: str
    observation_epoch: np.datetime64
    ephemeris_epoch: np.datetime64
    pseudorange_m: float
    transmission_time_gps: np.datetime64
    position_ecef_m: tuple[float, float, float]
    satellite_clock_offset_s: float
    position_geodetic: tuple[float, float, float] = field(init=False)

    def __post_init__(self):
        object.__setattr__(self, "position_geodetic", _ecef_to_geodetic(*self.position_ecef_m))


class GpsSatelliteCalculator:
    """Calculate GPS satellite states using L1 C/A (default) or L2 pseudorange."""

    def __init__(self, obs: xr.Dataset, nav: xr.Dataset, *, signal: str = "L1"):
        signal = signal.upper()
        code = GPS_PSEUDORANGE_CODES.get(signal)
        if code is None:
            raise ValueError(f"unsupported GPS signal {signal!r}; expected L1 or L2")
        if code not in obs:
            raise ValueError(f"GPS {signal} requires the {code} pseudorange observable")
        pseudoranges = obs[code]
        gps_satellites = [sv for sv in pseudoranges.sv.values if sv.startswith("G")]
        self._pseudoranges = pseudoranges.sel(sv=gps_satellites).sortby("time")
        self._ephemerides = {}
        if all(name in nav for name in _NAV_FIELDS):
            for sv in gps_satellites:
                if sv in nav.indexes["sv"]:
                    records = nav[list(_NAV_FIELDS)].sel(sv=sv).dropna("time")
                    if records.sizes["time"]:
                        self._ephemerides[sv] = records.sortby("time")

    def at_epoch(
        self, epoch: int | np.integer | str | datetime | np.datetime64,
        sat_code: str | None = None,
    ) -> list[GpsSatelliteState]:
        """Select an observation by index or by nearest RINEX timestamp.

        Omit sat_code or use "G" for all GPS satellites. A full identifier
        such as "G03" selects one satellite. Matching is case-insensitive
        and returns an empty list when no usable satellite matches.

        Integer indices are zero-based and follow chronological order. Negative
        indices count from the end. Results include the actual
        observation timestamp and the navigation clock reference epoch selected
        nearest to each satellite's preliminary transmission time. Satellites
        without a positive pseudorange for the selected signal or complete
        ephemeris are skipped.
        Each state includes the transmission-time ECEF position and the WGS84
        position_geodetic tuple (latitude_deg, longitude_deg, ellipsoidal_height_m).
        Clock offsets include the orbital relativistic correction and exclude
        signal-specific group delay (TGD).
        """
        epoch_count = self._pseudoranges.sizes["time"]
        if isinstance(epoch, (int, np.integer)) and not isinstance(epoch, (bool, np.timedelta64)):
            index = int(epoch)
            if not -epoch_count <= index < epoch_count:
                raise IndexError(f"Observation epoch index {index} is out of range for {epoch_count} epochs")
            observations = self._pseudoranges.isel(time=index)
        elif isinstance(epoch, (str, datetime, np.datetime64)):
            requested_epoch = np.datetime64(epoch, "ns")
            if np.isnat(requested_epoch):
                raise ValueError("epoch must be a valid observation timestamp")
            if not epoch_count:
                return []
            observations = self._pseudoranges.sel(time=requested_epoch, method="nearest")
        else:
            raise TypeError("epoch must be an integer observation index or a timestamp")
        receive_time = observations.time.values[()]
        if sat_code is not None:
            sat_code = sat_code.upper()
        states = []
        for sv, pseudorange in zip(observations.sv.values, observations.values):
            if sat_code is not None and sat_code not in (sv[0], sv):
                continue
            if sv not in self._ephemerides or not isfinite(pseudorange) or pseudorange <= 0:
                continue

            satellite_time = receive_time - _duration(pseudorange / SPEED_OF_LIGHT_M_S)
            eph = self._ephemerides[sv].sel(time=satellite_time, method="nearest")
            clock_reference = eph.time.values[()]
            p = {name: eph[name].item() for name in _NAV_FIELDS}

            week_start = GPS_EPOCH + np.timedelta64(int(p["GPSWeek"]) * 7, "D")
            orbit_reference = week_start + _duration(p["Toe"])
            semi_major_axis = p["sqrtA"] ** 2
            eccentricity = p["Eccentricity"]
            mean_motion = sqrt(GPS_GRAVITATIONAL_CONSTANT_M3_S2 / semi_major_axis**3) + p["DeltaN"]

            def anomaly_at(time):
                seconds_from_toe = (time - orbit_reference) / _SECOND
                mean_anomaly = p["M0"] + mean_motion * seconds_from_toe
                return _eccentric_anomaly(mean_anomaly, eccentricity)

            # The clock correction depends on orbital phase at transmission.
            transmit_time = satellite_time
            for _ in range(4):
                dt = (transmit_time - clock_reference) / _SECOND
                relativistic = -2 * sqrt(GPS_GRAVITATIONAL_CONSTANT_M3_S2 * semi_major_axis) * eccentricity
                relativistic *= sin(anomaly_at(transmit_time)) / SPEED_OF_LIGHT_M_S**2
                clock_offset = p["SVclockBias"] + p["SVclockDrift"] * dt
                clock_offset += p["SVclockDriftRate"] * dt**2 + relativistic
                corrected_time = satellite_time - _duration(clock_offset)
                if corrected_time == transmit_time:
                    break
                transmit_time = corrected_time

            tk = (transmit_time - orbit_reference) / _SECOND
            position = _ecef_position(p, tk, semi_major_axis, anomaly_at(transmit_time))
            states.append(GpsSatelliteState(
                satellite=str(sv),
                observation_epoch=receive_time,
                ephemeris_epoch=clock_reference,
                pseudorange_m=float(pseudorange),
                transmission_time_gps=transmit_time,
                position_ecef_m=position,
                satellite_clock_offset_s=float(clock_offset),
            ))
        return states


def _duration(seconds: float) -> np.timedelta64:
    return np.timedelta64(round(seconds * 1e9), "ns")

def calculateRcvPosWithoutAmostphereicDelay():

    pass


def _eccentric_anomaly(mean_anomaly: float, eccentricity: float) -> float:
    anomaly = mean_anomaly
    for _ in range(10):
        step = (anomaly - eccentricity * sin(anomaly) - mean_anomaly) / (
            1 - eccentricity * cos(anomaly)
        )
        anomaly -= step
        if abs(step) < 1e-13:
            break
    return anomaly


def _ecef_position(
    p: dict[str, float], tk: float, semi_major_axis: float, anomaly: float,
) -> tuple[float, float, float]:
    e = p["Eccentricity"]
    true_anomaly = atan2(sqrt(1 - e**2) * sin(anomaly), cos(anomaly) - e)
    phi = true_anomaly + p["omega"]
    cos_2phi, sin_2phi = cos(2 * phi), sin(2 * phi)
    u = phi + p["Cuc"] * cos_2phi + p["Cus"] * sin_2phi
    r = semi_major_axis * (1 - e * cos(anomaly)) + p["Crc"] * cos_2phi + p["Crs"] * sin_2phi
    i = p["Io"] + p["IDOT"] * tk + p["Cic"] * cos_2phi + p["Cis"] * sin_2phi
    omega = p["Omega0"] + (p["OmegaDot"] - GPS_EARTH_ROTATION_RATE_RAD_S) * tk - GPS_EARTH_ROTATION_RATE_RAD_S * p["Toe"]

    x_orbit, y_orbit = r * cos(u), r * sin(u)
    return (
        x_orbit * cos(omega) - y_orbit * cos(i) * sin(omega),
        x_orbit * sin(omega) + y_orbit * cos(i) * cos(omega),
        y_orbit * sin(i),
    )


def _ecef_to_geodetic(x: float, y: float, z: float) -> tuple[float, float, float]:
    horizontal = hypot(x, y)
    longitude = atan2(y, x)
    latitude = atan2(z, horizontal * (1 - WGS84_ECCENTRICITY_SQUARED))
    for _ in range(10):
        sin_latitude = sin(latitude)
        prime_vertical_radius = WGS84_SEMI_MAJOR_AXIS_M / sqrt(
            1 - WGS84_ECCENTRICITY_SQUARED * sin_latitude**2
        )
        updated_latitude = atan2(
            z + WGS84_ECCENTRICITY_SQUARED * prime_vertical_radius * sin_latitude,
            horizontal,
        )
        if abs(updated_latitude - latitude) < 1e-14:
            latitude = updated_latitude
            break
        latitude = updated_latitude

    sin_latitude = sin(latitude)
    # Project onto the ellipsoid normal to avoid dividing by cos(latitude) at the poles.
    height = (
        horizontal * cos(latitude) + z * sin_latitude
        - WGS84_SEMI_MAJOR_AXIS_M * sqrt(1 - WGS84_ECCENTRICITY_SQUARED * sin_latitude**2)
    )
    return degrees(latitude), degrees(longitude), height
