"""Read the receiver's own results from a u-blox UBX recording.

A UBX file is a long stream of small messages ("frames"). Each frame looks like this:

    0xB5 0x62 | class | id | length (2 bytes) | payload ... | checksum A | checksum B

We only need the NAV-PVT messages here. The receiver sends one per second and it holds the
position it calculated (latitude, longitude, height), its speed and some quality flags.
"""

import struct

import numpy as np

SYNC = b"\xb5\x62"
NAV_PVT = (0x01, 0x07)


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
