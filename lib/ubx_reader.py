"""Read the receiver's own results from a u-blox UBX recording.

A UBX file is a long stream of small messages ("frames"). Each frame looks like this:

    0xB5 0x62 | class | id | length (2 bytes) | payload ... | checksum A | checksum B

We read three kinds of message, each sent by the receiver once per second:

    NAV-PVT  the position it calculated (latitude, longitude, height), its speed and quality flags
    NAV-SAT  for every satellite it can see: signal strength, elevation and azimuth angles, and
             whether the satellite was used in the position
    NAV-DOP  the receiver's own dilution-of-precision numbers (how good the satellite layout is)
"""

import struct

import numpy as np

SYNC = b"\xb5\x62"
NAV_PVT = (0x01, 0x07)
NAV_DOP = (0x01, 0x04)
NAV_SAT = (0x01, 0x35)

# The satellite navigation systems ("constellations") in the u-blox gnssId field.
GNSS_NAMES = {0: "GPS", 1: "SBAS", 2: "Galileo", 3: "BeiDou", 5: "QZSS", 6: "GLONASS"}

# One satellite entry inside a NAV-SAT message is 12 bytes.
_SAT_ENTRY = np.dtype([
    ("gnss_id", "u1"), ("sv_id", "u1"), ("cno", "u1"), ("elevation", "i1"),
    ("azimuth", "<i2"), ("pr_residual", "<i2"), ("flags", "<u4"),
])


def iter_frames(data: bytes):
    """Yield (message_class, message_id, payload) for every valid frame in `data`.

    Damaged frames (wrong checksum) and any junk between frames are skipped.
    """
    position = data.find(SYNC)
    while position != -1 and position + 8 <= len(data):
        message_class, message_id, length = struct.unpack_from("<BBH", data, position + 2)
        end = position + 6 + length  # where the payload ends
        if end + 2 <= len(data) and _checksum(data, position + 2, end) == (data[end], data[end + 1]):
            yield message_class, message_id, data[position + 6:end]
            position = data.find(SYNC, end + 2)
        else:
            position = data.find(SYNC, position + 1)  # false sync: look further on


def _checksum(data: bytes, start: int, end: int) -> tuple[int, int]:
    """The UBX 8-bit Fletcher checksum over bytes data[start:end] (class, id, length, payload)."""
    values = np.frombuffer(data, dtype=np.uint8, count=end - start, offset=start).astype(np.int64)
    weights = np.arange(len(values), 0, -1)
    return int(values.sum() % 256), int((values * weights).sum() % 256)


def load_nav_pvt(path) -> dict[str, np.ndarray]:
    """Return the receiver's position solution for each epoch as a dictionary of arrays.

    Keys (all arrays have one entry per NAV-PVT message):
        time_utc       UTC time of the epoch (numpy datetime64[ns])
        itow_ms        GPS time of week in milliseconds
        lat_deg, lon_deg   position in degrees
        height_m       height above the WGS84 ellipsoid in metres
        h_acc_m, v_acc_m   the receiver's own horizontal / vertical accuracy estimate, metres
        speed_m_s      ground speed in metres per second
        fix_type       3 means a normal 3D fix
        differential   True when the receiver used correction data (shown as DGPS in MRTKLIB)
        num_sv         number of satellites used in the solution
        pdop           position dilution of precision reported by the receiver
    """
    with open(path, "rb") as file:
        data = file.read()

    rows = []
    for message_class, message_id, payload in iter_frames(data):
        if (message_class, message_id) == NAV_PVT and len(payload) >= 78:
            rows.append(_decode_pvt(payload))
    if not rows:
        raise ValueError(f"no NAV-PVT messages found in {path}")

    columns = list(zip(*rows))
    (itow, year, month, day, hour, minute, second, valid, nano, fix_type, flags, num_sv,
     lon, lat, height, h_acc, v_acc, speed, pdop) = (np.array(column) for column in columns)

    # Build the UTC time. If the receiver says the date or time is not valid, use NaT ("no time").
    seconds = (
        np.array([f"{y:04d}-{m:02d}-{d:02d}T{h:02d}:{mi:02d}:{s:02d}"
                  for y, m, d, h, mi, s in zip(year, month, day, hour, minute, second)],
                 dtype="datetime64[s]").astype("datetime64[ns]")
    )
    time_utc = seconds + nano.astype("timedelta64[ns]")
    time_utc[(valid & 0b11) != 0b11] = np.datetime64("NaT", "ns")

    return {
        "time_utc": time_utc,
        "itow_ms": itow,
        "lat_deg": lat * 1e-7,
        "lon_deg": lon * 1e-7,
        "height_m": height / 1000,
        "h_acc_m": h_acc / 1000,
        "v_acc_m": v_acc / 1000,
        "speed_m_s": speed / 1000,
        "fix_type": fix_type,
        "differential": (flags & 0b10) != 0,  # flags bit 1 = "differential corrections applied"
        "num_sv": num_sv,
        "pdop": pdop * 0.01,
    }


def load_nav_sat(path) -> dict[str, np.ndarray]:
    """Return every satellite the receiver saw, in "long" form: one entry per satellite per epoch.

    All arrays have the same length. Entries of one epoch share the same `itow_ms`.
    Keys:
        itow_ms        GPS time of week of the epoch, milliseconds
        gnss_id        0 GPS, 1 SBAS, 2 Galileo, 3 BeiDou, 5 QZSS, 6 GLONASS (see GNSS_NAMES)
        sv_id          satellite number inside its system
        cno_dbhz       signal strength (carrier-to-noise ratio) in dB-Hz; higher is stronger
        elevation_deg  angle above the horizon: 0 on the horizon, 90 straight up.
                       NaN when the receiver does not know it (it reports -91 then)
        azimuth_deg    compass direction: 0 north, 90 east, 180 south, 270 west.
                       NaN when unknown
        used           True if the satellite was used in the position solution
        quality        receiver's signal quality indicator, 0 (none) to 7 (best)
        pr_residual_m  pseudorange residual in metres: how far the satellite's measured distance is
                       from the distance the final position implies. Only meaningful when `used`.
                       Large values point to errors in that satellite's measurement (for example
                       signals bounced off a wall, or a long path through the atmosphere).
    """
    with open(path, "rb") as file:
        data = file.read()

    itow, entries = [], []
    for message_class, message_id, payload in iter_frames(data):
        if (message_class, message_id) != NAV_SAT or len(payload) < 8:
            continue
        count = payload[5]  # number of satellites in this message
        if len(payload) != 8 + 12 * count:
            continue  # damaged or unexpected layout
        entries.append(np.frombuffer(payload, dtype=_SAT_ENTRY, count=count, offset=8))
        itow.append(np.full(count, struct.unpack_from("<I", payload, 0)[0], dtype=np.int64))
    if not entries:
        raise ValueError(f"no NAV-SAT messages found in {path}")

    sat = np.concatenate(entries)
    elevation = sat["elevation"].astype(float)
    azimuth = sat["azimuth"].astype(float)
    # The u-blox manual says an angle outside its normal range means "unknown".
    elevation[np.abs(elevation) > 90] = np.nan
    azimuth[(azimuth < 0) | (azimuth > 360)] = np.nan
    return {
        "itow_ms": np.concatenate(itow),
        "gnss_id": sat["gnss_id"].astype(int),
        "sv_id": sat["sv_id"].astype(int),
        "cno_dbhz": sat["cno"].astype(int),
        "elevation_deg": elevation,
        "azimuth_deg": azimuth,
        "used": (sat["flags"] & 0b1000) != 0,  # flags bit 3 = "satellite used in the solution"
        "quality": (sat["flags"] & 0b111).astype(int),
        "pr_residual_m": sat["pr_residual"] / 10.0,  # the receiver reports it in units of 0.1 m
    }


def load_nav_dop(path) -> dict[str, np.ndarray]:
    """Return the receiver's own dilution-of-precision numbers, one entry per epoch.

    Keys: itow_ms, gdop, pdop, tdop, vdop, hdop, ndop, edop. DOP is a score for how good the
    layout of the satellites is: the lower, the better (see lib/dop.py).
    """
    with open(path, "rb") as file:
        data = file.read()

    rows = []
    for message_class, message_id, payload in iter_frames(data):
        if (message_class, message_id) == NAV_DOP and len(payload) == 18:
            rows.append(struct.unpack("<I7H", payload))
    if not rows:
        raise ValueError(f"no NAV-DOP messages found in {path}")

    columns = np.array(rows, dtype=np.int64).T
    names = ("gdop", "pdop", "tdop", "vdop", "hdop", "ndop", "edop")
    result = {"itow_ms": columns[0]}
    result.update({name: columns[1 + i] * 0.01 for i, name in enumerate(names)})  # stored x100
    return result


def _decode_pvt(payload: bytes) -> tuple:
    """Pick the fields we need out of one 92-byte NAV-PVT payload (byte positions from the u-blox manual)."""
    itow, year, month, day, hour, minute, second, valid = struct.unpack_from("<IHBBBBBB", payload, 0)
    nano = struct.unpack_from("<i", payload, 16)[0]
    fix_type, flags, _flags2, num_sv = struct.unpack_from("<BBBB", payload, 20)
    lon, lat, height, _height_msl, h_acc, v_acc = struct.unpack_from("<iiiiII", payload, 24)
    speed = struct.unpack_from("<i", payload, 60)[0]
    pdop = struct.unpack_from("<H", payload, 76)[0]
    return (itow, year, month, day, hour, minute, second, valid, nano, fix_type, flags, num_sv,
            lon, lat, height, h_acc, v_acc, speed, pdop)
