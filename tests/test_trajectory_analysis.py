import unittest
from pathlib import Path

import numpy as np

from lib.trajectory_analysis import (
    find_initial_stationary_period, lag1_autocorrelation, position_spread, route_length_m,
    summarize_trajectory, to_enu,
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


class PositionSpreadTest(unittest.TestCase):
    def test_spread_of_a_simple_set_of_positions(self):
        # East 1..5 has sample std sqrt(2.5); North is twice that; Up never changes.
        enu = [[1, 2, 7], [2, 4, 7], [3, 6, 7], [4, 8, 7], [5, 10, 7]]
        spread = position_spread(enu)
        self.assertAlmostEqual(spread["std_east_m"], 1.5811, places=4)
        self.assertAlmostEqual(spread["std_north_m"], 3.1623, places=4)
        self.assertAlmostEqual(spread["std_up_m"], 0.0)
        self.assertAlmostEqual(spread["std_horizontal_m"], 3.5355, places=4)
        self.assertAlmostEqual(spread["std_3d_m"], 3.5355, places=4)
        # Distances from the average (3, 6): 4.472, 2.236, 0, 2.236, 4.472
        self.assertAlmostEqual(spread["cep50_m"], 2.2361, places=4)
        self.assertAlmostEqual(spread["max_horizontal_m"], 4.4721, places=4)

    def test_needs_at_least_two_positions(self):
        with self.assertRaises(ValueError):
            position_spread([[0, 0, 0]])

    def test_real_stationary_period_spread(self):
        pvt = load_nav_pvt(RECORDING)
        period = find_initial_stationary_period(pvt["speed_m_s"], pvt["itow_ms"])
        still = {name: values[period.epochs] for name, values in pvt.items()}
        average = (still["lat_deg"].mean(), still["lon_deg"].mean(), still["height_m"].mean())
        spread = position_spread(to_enu(still["lat_deg"], still["lon_deg"], still["height_m"], origin=average))
        self.assertAlmostEqual(spread["std_east_m"], 0.625, delta=0.01)
        self.assertAlmostEqual(spread["std_north_m"], 1.073, delta=0.01)
        self.assertAlmostEqual(spread["std_up_m"], 2.714, delta=0.01)
        self.assertGreater(spread["std_up_m"], spread["std_horizontal_m"])  # height is the weakest direction


class AutocorrelationTest(unittest.TestCase):
    def test_slow_drift_is_close_to_one(self):
        self.assertGreater(lag1_autocorrelation(np.linspace(0, 10, 200)), 0.95)

    def test_alternating_values_are_negative(self):
        self.assertLess(lag1_autocorrelation([1, -1] * 50), -0.9)

    def test_random_noise_is_close_to_zero(self):
        noise = np.random.default_rng(0).normal(size=2000)
        self.assertLess(abs(lag1_autocorrelation(noise)), 0.1)


if __name__ == "__main__":
    unittest.main()
