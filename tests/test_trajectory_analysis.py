import unittest
from pathlib import Path

import numpy as np

from lib.trajectory_analysis import (
    find_initial_stationary_period, route_length_m, summarize_trajectory, to_enu,
)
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


class StationaryPeriodTest(unittest.TestCase):
    @staticmethod
    def one_hz(speeds):
        return np.asarray(speeds, dtype=float), np.arange(len(speeds)) * 1000

    def test_finds_where_walking_starts(self):
        speed, itow = self.one_hz([0.02] * 100 + [1.0] * 50)
        period = find_initial_stationary_period(speed, itow)
        self.assertEqual((period.start, period.end), (0, 100))
        self.assertEqual(period.count, 100)
        self.assertAlmostEqual(period.duration_s, 99)  # first to last epoch: 99 one-second steps

    def test_one_noisy_reading_does_not_end_the_period(self):
        speed, itow = self.one_hz([0.02] * 50 + [0.9] + [0.02] * 50 + [1.0] * 20)
        self.assertEqual(find_initial_stationary_period(speed, itow).end, 101)

    def test_never_moving_is_all_stationary(self):
        speed, itow = self.one_hz([0.01] * 30)
        self.assertEqual(find_initial_stationary_period(speed, itow).end, 30)

    def test_moving_from_the_start_has_no_stationary_period(self):
        speed, itow = self.one_hz([1.0] * 30)
        period = find_initial_stationary_period(speed, itow)
        self.assertEqual((period.start, period.end, period.duration_s), (0, 0, 0.0))

    def test_real_recording_stands_still_for_391_epochs(self):
        pvt = load_nav_pvt(RECORDING)
        period = find_initial_stationary_period(pvt["speed_m_s"], pvt["itow_ms"])
        self.assertEqual(period.end, 391)
        # The clock span is 420 s, not 390 s: the recording has a 30 s gap after epoch 9.
        self.assertAlmostEqual(period.duration_s, 420, delta=1)


if __name__ == "__main__":
    unittest.main()
