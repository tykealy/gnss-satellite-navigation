import unittest
from pathlib import Path

import numpy as np

from lib.trajectory_analysis import route_length_m, summarize_trajectory, to_enu
from lib.ubx_reader import load_nav_pvt

ROOT = Path(__file__).resolve().parents[1]
RECORDING = ROOT / "gnss-logs" / "f9p-20261213-1915-2016-combined.ubx"


class EnuTest(unittest.TestCase):
    def test_first_position_is_the_origin(self):
        enu = to_enu([23.0, 23.001], [113.0, 113.0], [10.0, 10.0])
        np.testing.assert_allclose(enu[0], [0, 0, 0], atol=1e-9)

    def test_moving_north_changes_only_north(self):
        # One thousandth of a degree of latitude is about 110.6 km / 1000 near latitude 23.
        enu = to_enu([23.0, 23.001], [113.0, 113.0], [10.0, 10.0])
        self.assertAlmostEqual(enu[1, 0], 0, delta=0.01)
        self.assertAlmostEqual(enu[1, 1], 110.6, delta=0.2)
        self.assertAlmostEqual(enu[1, 2], 0, delta=0.01)

    def test_moving_east_and_up(self):
        # One thousandth of a degree of longitude at latitude 23 is about 102.5 m.
        enu = to_enu([23.0, 23.0], [113.0, 113.001], [10.0, 15.0])
        self.assertAlmostEqual(enu[1, 0], 102.5, delta=0.2)
        self.assertAlmostEqual(enu[1, 1], 0, delta=0.01)
        self.assertAlmostEqual(enu[1, 2], 5.0, delta=0.01)

    def test_route_length_adds_up_steps(self):
        enu = np.array([[0, 0, 0], [3, 4, 0], [3, 10, 0]], dtype=float)
        self.assertAlmostEqual(route_length_m(enu), 5 + 6)


class SummaryTest(unittest.TestCase):
    def test_real_recording_summary(self):
        summary = summarize_trajectory(load_nav_pvt(RECORDING))
        self.assertEqual(summary["epochs"], 3249)
        self.assertEqual(summary["single_epochs"] + summary["dgps_epochs"], 3249)
        self.assertAlmostEqual(summary["single_share"], 0.832, places=3)
        self.assertAlmostEqual(summary["duration_s"], 3661, delta=1)


if __name__ == "__main__":
    unittest.main()
