import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

from lib.ubx_reader import iter_frames, load_nav_dop, load_nav_pvt, load_nav_sat

ROOT = Path(__file__).resolve().parents[1]
RECORDING = ROOT / "gnss-logs" / "f9p-20261213-1915-2016-combined.ubx"


def make_frame(message_class, message_id, payload):
    """Build a valid UBX frame, computing the checksum the slow, simple way."""
    body = struct.pack("<BBH", message_class, message_id, len(payload)) + payload
    a = b = 0
    for byte in body:
        a = (a + byte) & 0xFF
        b = (b + a) & 0xFF
    return b"\xb5\x62" + body + bytes([a, b])


class FrameReaderTest(unittest.TestCase):
    def test_reads_valid_frames_and_skips_junk(self):
        data = b"junk" + make_frame(1, 7, b"\x01\x02\x03") + b"\xb5\x62??" + make_frame(2, 15, b"")
        frames = list(iter_frames(data))
        self.assertEqual(frames, [(1, 7, b"\x01\x02\x03"), (2, 15, b"")])

    def test_rejects_a_frame_with_a_bad_checksum(self):
        damaged = bytearray(make_frame(1, 7, b"\x01\x02\x03"))
        damaged[-1] ^= 0xFF
        self.assertEqual(list(iter_frames(bytes(damaged))), [])


class NavPvtTest(unittest.TestCase):
    def test_decodes_one_synthetic_epoch(self):
        payload = bytearray(92)
        struct.pack_into("<IHBBBBBB", payload, 0, 1000, 2026, 12, 13, 11, 15, 32, 0b111)
        struct.pack_into("<i", payload, 16, 500_000_000)       # nano: half a second
        struct.pack_into("<BBBB", payload, 20, 3, 0b11, 0, 12)  # fix 3D, differential, 12 satellites
        struct.pack_into("<iiiiII", payload, 24, 1_132_916_631, 230_939_302, 15_062, 0, 2770, 4474)
        struct.pack_into("<i", payload, 60, 1250)               # 1.25 m/s
        struct.pack_into("<H", payload, 76, 111)                # PDOP 1.11
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "one-epoch.ubx"
            path.write_bytes(make_frame(1, 7, bytes(payload)))
            pvt = load_nav_pvt(path)

        self.assertEqual(pvt["time_utc"][0], np.datetime64("2026-12-13T11:15:32.5", "ns"))
        self.assertAlmostEqual(pvt["lat_deg"][0], 23.0939302, places=7)
        self.assertAlmostEqual(pvt["lon_deg"][0], 113.2916631, places=7)
        self.assertAlmostEqual(pvt["height_m"][0], 15.062)
        self.assertAlmostEqual(pvt["speed_m_s"][0], 1.25)
        self.assertAlmostEqual(pvt["pdop"][0], 1.11)
        self.assertTrue(pvt["differential"][0])
        self.assertEqual(pvt["num_sv"][0], 12)

    def test_real_recording_has_every_epoch(self):
        pvt = load_nav_pvt(RECORDING)
        self.assertEqual(len(pvt["lat_deg"]), 3249)  # MRTKLIB also reports 3,249 epochs
        self.assertTrue((pvt["fix_type"] == 3).all())
        self.assertFalse(np.isnat(pvt["time_utc"]).any())
        # MRTKLIB shows SINGLE 2,703 epochs and DGPS 546 epochs.
        self.assertEqual(int(pvt["differential"].sum()), 546)


def write_recording(directory, *frames):
    path = Path(directory) / "recording.ubx"
    path.write_bytes(b"".join(frames))
    return path


class NavSatTest(unittest.TestCase):
    @staticmethod
    def sat_entry(gnss_id, sv_id, cno, elevation, azimuth, flags, residual=0):
        return struct.pack("<BBBbhhI", gnss_id, sv_id, cno, elevation, azimuth, residual, flags)

    def test_decodes_two_satellites_in_one_epoch(self):
        payload = struct.pack("<IBBH", 5000, 1, 2, 0)
        payload += self.sat_entry(0, 3, 34, 41, 69, 0b1100, residual=-123)  # GPS 3: quality 4, used
        payload += self.sat_entry(6, 11, 26, -2, 236, 0b0110)   # GLONASS 11: quality 6, not used
        with tempfile.TemporaryDirectory() as directory:
            sat = load_nav_sat(write_recording(directory, make_frame(1, 0x35, payload)))

        self.assertEqual(list(sat["itow_ms"]), [5000, 5000])
        self.assertEqual(list(sat["gnss_id"]), [0, 6])
        self.assertEqual(list(sat["sv_id"]), [3, 11])
        self.assertEqual(list(sat["cno_dbhz"]), [34, 26])
        self.assertEqual(list(sat["elevation_deg"]), [41, -2])
        self.assertEqual(list(sat["azimuth_deg"]), [69, 236])
        self.assertEqual(list(sat["used"]), [True, False])
        self.assertEqual(list(sat["quality"]), [4, 6])
        self.assertAlmostEqual(sat["pr_residual_m"][0], -12.3)  # stored in units of 0.1 m

    def test_unknown_angles_become_nan(self):
        payload = struct.pack("<IBBH", 5000, 1, 1, 0) + self.sat_entry(3, 9, 31, -91, 400, 0b0010)
        with tempfile.TemporaryDirectory() as directory:
            sat = load_nav_sat(write_recording(directory, make_frame(1, 0x35, payload)))
        self.assertTrue(np.isnan(sat["elevation_deg"][0]))
        self.assertTrue(np.isnan(sat["azimuth_deg"][0]))

    def test_skips_a_message_whose_length_does_not_match_its_count(self):
        broken = struct.pack("<IBBH", 5000, 1, 3, 0) + self.sat_entry(0, 3, 34, 41, 69, 0b1000)  # says 3, holds 1
        good = struct.pack("<IBBH", 6000, 1, 1, 0) + self.sat_entry(0, 3, 34, 41, 69, 0b1000)
        with tempfile.TemporaryDirectory() as directory:
            sat = load_nav_sat(write_recording(directory, make_frame(1, 0x35, broken), make_frame(1, 0x35, good)))
        self.assertEqual(list(sat["itow_ms"]), [6000])

    def test_real_recording(self):
        sat = load_nav_sat(RECORDING)
        self.assertEqual(len(np.unique(sat["itow_ms"])), 3246)
        known = ~np.isnan(sat["elevation_deg"])
        self.assertTrue(((sat["elevation_deg"][known] >= -90) & (sat["elevation_deg"][known] <= 90)).all())
        self.assertTrue(((sat["azimuth_deg"][known] >= 0) & (sat["azimuth_deg"][known] <= 360)).all())
        self.assertEqual(int((~known).sum()), 360)       # BeiDou entries with an unknown angle
        self.assertFalse(sat["used"][~known].any())      # none of them was used in a position
        self.assertGreater(sat["used"].sum(), 0)


class NavDopTest(unittest.TestCase):
    def test_decodes_dop_values_stored_times_one_hundred(self):
        payload = struct.pack("<I7H", 7000, 131, 111, 70, 96, 56, 38, 41)
        with tempfile.TemporaryDirectory() as directory:
            dop = load_nav_dop(write_recording(directory, make_frame(1, 4, payload)))
        self.assertEqual(list(dop["itow_ms"]), [7000])
        self.assertAlmostEqual(dop["gdop"][0], 1.31)
        self.assertAlmostEqual(dop["pdop"][0], 1.11)
        self.assertAlmostEqual(dop["tdop"][0], 0.70)
        self.assertAlmostEqual(dop["vdop"][0], 0.96)
        self.assertAlmostEqual(dop["hdop"][0], 0.56)

    def test_real_recording(self):
        self.assertEqual(len(load_nav_dop(RECORDING)["itow_ms"]), 3247)


if __name__ == "__main__":
    unittest.main()
