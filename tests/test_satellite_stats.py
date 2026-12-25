import unittest
from pathlib import Path

import numpy as np

from lib.satellite_stats import cno_by_elevation, counts_per_epoch, mean_cno_per_epoch
from lib.ubx_reader import load_nav_sat

ROOT = Path(__file__).resolve().parents[1]
RECORDING = ROOT / "gnss-logs" / "f9p-20261213-1915-2016-combined.ubx"


def make_sat():
    """Two epochs. Epoch 1000: GPS used (40 dB-Hz), GPS tracked not used (20), GPS not tracked,
    Galileo used (30). Epoch 2000: only one GPS satellite, used (36 dB-Hz)."""
    return {
        "itow_ms": np.array([1000, 1000, 1000, 1000, 2000]),
        "gnss_id": np.array([0, 0, 0, 2, 0]),
        "sv_id": np.array([1, 2, 3, 4, 1]),
        "cno_dbhz": np.array([40, 20, 0, 30, 36]),
        "elevation_deg": np.array([70.0, 15.0, 5.0, 40.0, 65.0]),
        "azimuth_deg": np.array([0.0, 90.0, 180.0, 270.0, 10.0]),
        "used": np.array([True, False, False, True, True]),
        "quality": np.zeros(5, dtype=int),
    }


class CountsTest(unittest.TestCase):
    def test_counts_each_system_and_all(self):
        counts = counts_per_epoch(make_sat())
        self.assertEqual(list(counts["itow_ms"]), [1000, 2000])
        self.assertEqual(list(counts["visible"]["All"]), [4, 1])
        self.assertEqual(list(counts["visible"]["GPS"]), [3, 1])
        self.assertEqual(list(counts["tracked"]["All"]), [3, 1])   # the cno == 0 satellite is not tracked
        self.assertEqual(list(counts["used"]["All"]), [2, 1])
        self.assertEqual(list(counts["used"]["Galileo"]), [1, 0])

    def test_real_recording_average_counts(self):
        counts = counts_per_epoch(load_nav_sat(RECORDING))
        self.assertEqual(len(counts["itow_ms"]), 3246)
        self.assertAlmostEqual(counts["visible"]["All"].mean(), 51.4, delta=0.1)
        self.assertAlmostEqual(counts["tracked"]["All"].mean(), 37.7, delta=0.1)
        self.assertAlmostEqual(counts["used"]["All"].mean(), 28.7, delta=0.1)
        self.assertEqual(counts["used"]["SBAS"].sum(), 0)  # SBAS satellites are never used here


class MeanCnoTest(unittest.TestCase):
    def test_average_of_used_satellites_per_epoch(self):
        result = mean_cno_per_epoch(make_sat())
        np.testing.assert_allclose(result["mean_cno_dbhz"], [35.0, 36.0])  # (40 + 30) / 2 and 36

    def test_average_of_tracked_satellites(self):
        result = mean_cno_per_epoch(make_sat(), used_only=False)
        np.testing.assert_allclose(result["mean_cno_dbhz"], [30.0, 36.0])  # (40 + 20 + 30) / 3 and 36

    def test_epoch_without_any_selected_satellite_is_nan(self):
        sat = make_sat()
        sat["used"][:] = False
        self.assertTrue(np.isnan(mean_cno_per_epoch(sat)["mean_cno_dbhz"]).all())


class CnoByElevationTest(unittest.TestCase):
    def test_groups_by_elevation(self):
        # Tracked satellites: 70 deg (40), 15 deg (20), 40 deg (30), 65 deg (36). The 5 deg one has no signal.
        table = cno_by_elevation(make_sat(), edges=(0, 30, 60, 90))
        self.assertEqual(list(table["count"]), [1, 1, 2])
        np.testing.assert_allclose(table["mean_dbhz"], [20.0, 30.0, 38.0])
        np.testing.assert_allclose(table["used_share"], [0.0, 1.0, 1.0])

    def test_empty_group_gives_nan(self):
        table = cno_by_elevation(make_sat(), edges=(0, 10, 90))
        self.assertEqual(table["count"][0], 0)
        self.assertTrue(np.isnan(table["mean_dbhz"][0]))

    def test_real_recording_signal_gets_stronger_with_elevation(self):
        table = cno_by_elevation(load_nav_sat(RECORDING))
        self.assertTrue(np.all(np.diff(table["mean_dbhz"][:4]) > 0))  # up to 45 degrees it keeps rising
        self.assertEqual(table["used_share"][0], 0.0)                 # nothing below 10 degrees is used
        self.assertGreater(table["used_share"][-1], 0.99)             # nearly everything above 60 degrees is used


if __name__ == "__main__":
    unittest.main()
