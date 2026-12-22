import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np

from lib.ubx_reader import iter_frames, load_nav_pvt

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


if __name__ == "__main__":
    unittest.main()
