import unittest
from pathlib import Path

import numpy as np

from lib.evaluation import align_by_time, compare_trajectories, difference_to_reference, evaluate_trajectory
from lib.trajectory_analysis import find_initial_stationary_period, to_enu
from lib.ubx_reader import load_nav_pvt

RECORDING = Path(__file__).resolve().parents[1] / "gnss-logs" / "f9p-20261213-1915-2016-combined.ubx"


def straight_walk(count=11, speed=1.0):
    """A walk due east at `speed` m/s, one position per second."""
    return np.column_stack([np.arange(count) * speed, np.zeros(count), np.zeros(count)])


class EvaluateTrajectoryTest(unittest.TestCase):
    def test_straight_walk_has_known_numbers(self):
        result = evaluate_trajectory(straight_walk(11, 1.5))
        self.assertEqual(result["epochs"], 11)
        self.assertAlmostEqual(result["route_length_m"], 15.0)
        self.assertAlmostEqual(result["median_step_m"], 1.5)
        self.assertAlmostEqual(result["max_jump_m"], 1.5)
        self.assertAlmostEqual(result["duration_s"], 10.0)
        self.assertAlmostEqual(result["availability"], 1.0)

    def test_a_sudden_jump_shows_up_in_max_jump(self):
        walk = straight_walk()
        walk[6:, 1] += 20.0  # everything after epoch 5 is 20 m to the north
        result = evaluate_trajectory(walk)
        self.assertAlmostEqual(result["max_jump_m"], np.hypot(1.0, 20.0))
        self.assertAlmostEqual(result["median_step_m"], 1.0)

    def test_missing_epochs_lower_availability_and_make_a_gap(self):
        times = [0, 1, 2, 3, 8, 9, 10]  # epochs 4 to 7 never arrived
        result = evaluate_trajectory(straight_walk(7), times_s=times)
        self.assertAlmostEqual(result["availability"], 7 / 11)
        self.assertAlmostEqual(result["longest_gap_s"], 5.0)
        self.assertAlmostEqual(result["max_step_m"], 1.0)  # the 5 s gap is not counted as a "jump"

    def test_nan_position_counts_as_unavailable(self):
        walk = straight_walk()
        walk[3] = np.nan
        result = evaluate_trajectory(walk)
        self.assertEqual(result["positioned_epochs"], 10)
        self.assertAlmostEqual(result["availability"], 10 / 11)

    def test_stationary_spread_is_reported(self):
        rng = np.random.default_rng(1)
        still = rng.normal(0, [0.5, 1.0, 2.0], size=(2000, 3))
        result = evaluate_trajectory(still, stationary=slice(0, 2000))
        self.assertAlmostEqual(result["std_east_m"], 0.5, delta=0.05)
        self.assertAlmostEqual(result["std_up_m"], 2.0, delta=0.1)
        self.assertNotIn("diff_rms_3d_m", result)

    def test_constant_offset_from_reference_is_pure_bias(self):
        reference = straight_walk()
        result = evaluate_trajectory(reference + [3.0, 4.0, 0.0], reference=reference)
        self.assertAlmostEqual(result["diff_bias_east_m"], 3.0)
        self.assertAlmostEqual(result["diff_bias_north_m"], 4.0)
        self.assertAlmostEqual(result["diff_rms_horizontal_m"], 5.0)
        self.assertAlmostEqual(result["diff_rms_3d_m"], 5.0)
        self.assertAlmostEqual(result["diff_max_horizontal_m"], 5.0)

    def test_comparing_with_itself_gives_zero(self):
        walk = straight_walk()
        result = evaluate_trajectory(walk, reference=walk)
        self.assertEqual(result["diff_rms_3d_m"], 0.0)

    def test_reference_matched_by_time(self):
        reference = straight_walk(11)
        own_times = [2, 3, 4, 5]
        own = reference[2:6] + [0, 2.0, 0]  # the same seconds, 2 m north
        result = evaluate_trajectory(own, times_s=own_times, reference=reference,
                                     reference_times_s=np.arange(11))
        self.assertEqual(result["diff_compared_epochs"], 4)
        self.assertAlmostEqual(result["diff_rms_horizontal_m"], 2.0)

    def test_wrong_inputs_are_refused(self):
        with self.assertRaises(ValueError):
            evaluate_trajectory(np.zeros((5, 2)))
        with self.assertRaises(ValueError):
            evaluate_trajectory(straight_walk(5), reference=straight_walk(4))
        with self.assertRaises(ValueError):
            difference_to_reference(np.full((3, 3), np.nan), np.zeros((3, 3)))

    def test_align_by_time_keeps_common_seconds(self):
        a, b = align_by_time([0, 1, 2], [[0, 0, 0], [1, 0, 0], [2, 0, 0]], [1, 2, 3], [[10, 0, 0], [20, 0, 0], [30, 0, 0]])
        self.assertEqual(a[:, 0].tolist(), [1, 2])
        self.assertEqual(b[:, 0].tolist(), [10, 20])


class CompareTrajectoriesTest(unittest.TestCase):
    def test_side_by_side(self):
        good = evaluate_trajectory(straight_walk(), reference=straight_walk())
        bad = evaluate_trajectory(straight_walk() + [0, 5.0, 0], reference=straight_walk())
        table = compare_trajectories({"good": good, "bad": bad}, names=["diff_rms_3d_m", "availability", "std_east_m"])
        self.assertAlmostEqual(table["diff_rms_3d_m"]["bad"], 5.0)
        self.assertEqual(table["diff_rms_3d_m"]["good"], 0.0)
        self.assertTrue(np.isnan(table["std_east_m"]["good"]))  # not measured, so NaN

    def test_default_keeps_only_shared_metrics(self):
        a = evaluate_trajectory(straight_walk())
        b = evaluate_trajectory(straight_walk(), reference=straight_walk())
        table = compare_trajectories({"a": a, "b": b})
        self.assertIn("epochs", table)
        self.assertNotIn("diff_rms_3d_m", table)


@unittest.skipUnless(RECORDING.is_file(), "recording not found")
class RealRecordingTest(unittest.TestCase):
    def test_receiver_trajectory(self):
        pvt = load_nav_pvt(RECORDING)
        enu = to_enu(pvt["lat_deg"], pvt["lon_deg"], pvt["height_m"])
        period = find_initial_stationary_period(pvt["speed_m_s"], pvt["itow_ms"])
        result = evaluate_trajectory(enu, times_s=pvt["itow_ms"] / 1000, stationary=period.epochs)
        self.assertEqual(result["epochs"], 3249)
        self.assertAlmostEqual(result["availability"], 0.887, delta=0.005)  # 3249 of 3662 seconds
        self.assertAlmostEqual(result["longest_gap_s"], 384.0, delta=1)
        self.assertAlmostEqual(result["std_east_m"], 0.62, delta=0.02)


if __name__ == "__main__":
    unittest.main()
