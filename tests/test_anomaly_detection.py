import unittest
from pathlib import Path

import numpy as np

from lib.anomaly_detection import (
    Event, fix_type_changes, flag_epochs, group_events, robust_threshold, step_measures,
)
from lib.trajectory_analysis import find_initial_stationary_period, to_enu
from lib.ubx_reader import load_nav_pvt

ROOT = Path(__file__).resolve().parents[1]
RECORDING = ROOT / "gnss-logs" / "f9p-20261213-1915-2016-combined.ubx"


def walking_pvt(count=300):
    """A steady walk: 1 m/s east, one epoch per second, constant height, constant quality."""
    itow = np.arange(count) * 1000
    enu = np.column_stack([np.arange(count, dtype=float), np.zeros(count), np.zeros(count)])
    pvt = {
        "itow_ms": itow, "height_m": np.full(count, 10.0), "h_acc_m": np.full(count, 2.0),
        "num_sv": np.full(count, 29), "differential": np.zeros(count, dtype=bool),
    }
    return pvt, enu


class RobustThresholdTest(unittest.TestCase):
    def test_one_huge_value_does_not_raise_the_threshold(self):
        # median 3, MAD 1, so the spread is 1.4826 and the threshold at k=4 is 3 + 4 * 1.4826
        median, spread, threshold = robust_threshold([1, 2, 3, 4, 100], 4)
        self.assertAlmostEqual(median, 3.0)
        self.assertAlmostEqual(spread, 1.4826)
        self.assertAlmostEqual(threshold, 3 + 4 * 1.4826)

    def test_ignores_nan(self):
        self.assertAlmostEqual(robust_threshold([1, 2, 3, np.nan], 0)[0], 2.0)


class StepMeasuresTest(unittest.TestCase):
    def test_speed_height_and_time_gap(self):
        itow = [0, 1000, 2000, 5000]  # a 3 s gap before the last epoch
        enu = [[0, 0, 0], [3, 4, 0], [3, 4, 0], [30, 40, 0]]
        measures = step_measures(itow, enu, [10.0, 10.0, 12.0, 15.0])
        self.assertTrue(np.isnan(measures["implied_speed_m_s"][0]))
        self.assertAlmostEqual(measures["implied_speed_m_s"][1], 5.0)  # 3-4-5 triangle in 1 s
        self.assertAlmostEqual(measures["implied_speed_m_s"][2], 0.0)
        self.assertAlmostEqual(measures["height_change_m"][2], 2.0)
        self.assertEqual(measures["seconds_since_previous"][3], 3.0)
        self.assertTrue(np.isnan(measures["implied_speed_m_s"][3]))   # cannot judge speed across a gap
        self.assertTrue(np.isnan(measures["height_change_m"][3]))


class FlagEpochsTest(unittest.TestCase):
    def test_a_steady_walk_has_no_flags(self):
        pvt, enu = walking_pvt()
        flags = flag_epochs(pvt, enu)
        self.assertEqual({kind: int(values.sum()) for kind, values in flags.items()},
                         {"time_gap": 0, "speed_jump": 0, "height_jump": 0, "poor_accuracy": 0, "few_satellites": 0})

    def test_each_rule_catches_its_own_problem(self):
        pvt, enu = walking_pvt()
        pvt["height_m"] = pvt["height_m"].copy()
        pvt["height_m"][100:] += 5.0          # height jumps by 5 m at epoch 100
        enu[150:, 0] += 9.0                   # position jumps 9 m at epoch 150 (a 10 m/s step)
        pvt["h_acc_m"] = pvt["h_acc_m"].copy()
        pvt["h_acc_m"][200] = 20.0            # poor accuracy at epoch 200
        pvt["num_sv"] = pvt["num_sv"].copy()
        pvt["num_sv"][250] = 20               # few satellites at epoch 250
        pvt["itow_ms"] = pvt["itow_ms"].copy()
        pvt["itow_ms"][280:] += 5000          # 5 s time gap before epoch 280
        flags = flag_epochs(pvt, enu)
        for kind, epoch in (("height_jump", 100), ("speed_jump", 150), ("poor_accuracy", 200),
                            ("few_satellites", 250), ("time_gap", 280)):
            with self.subTest(kind=kind):
                self.assertEqual(list(np.flatnonzero(flags[kind])), [epoch])

    def test_standing_still_is_not_judged_by_walking_rules(self):
        pvt, enu = walking_pvt()
        enu[:50, 0] = 0.0                     # standing still for 50 epochs, then walking
        enu[50:, 0] = np.arange(250.0)
        flags = flag_epochs(pvt, enu, walking_from=50)
        self.assertFalse(flags["speed_jump"][:50].any())


class GroupEventsTest(unittest.TestCase):
    def test_nearby_flags_become_one_event_with_all_kinds(self):
        pvt, enu = walking_pvt()
        flags = {kind: np.zeros(300, dtype=bool) for kind in ("time_gap", "speed_jump", "height_jump", "poor_accuracy", "few_satellites")}
        flags["height_jump"][[50, 55]] = True
        flags["few_satellites"][58] = True
        flags["speed_jump"][120] = True       # far from the others: its own event
        pvt["num_sv"] = pvt["num_sv"].copy()
        pvt["num_sv"][58] = 22
        events = group_events(flags, pvt, enu)
        self.assertEqual(len(events), 2)
        first, second = events
        self.assertEqual((first.start, first.end), (50, 58))
        self.assertEqual(first.kinds, ("height_jump", "few_satellites"))
        self.assertEqual(first.min_satellites, 22)
        self.assertAlmostEqual(first.start_min, 50 / 60)
        self.assertEqual((second.start, second.end, second.kinds), (120, 120, ("speed_jump",)))

    def test_no_flags_no_events(self):
        pvt, enu = walking_pvt()
        self.assertEqual(group_events(flag_epochs(pvt, enu), pvt, enu), [])

    def test_major_and_minor(self):
        def event(kinds):
            return Event(0, 0, 0.0, 0.0, kinds, 0.0, 0.0, 0.0, 0.0, 0.0, 29)
        self.assertTrue(event(("speed_jump",)).is_major)
        self.assertTrue(event(("poor_accuracy",)).is_major)
        self.assertTrue(event(("height_jump", "few_satellites")).is_major)
        self.assertFalse(event(("height_jump",)).is_major)
        self.assertFalse(event(("few_satellites",)).is_major)
        self.assertFalse(event(("time_gap",)).is_major)


class FixTypeChangesTest(unittest.TestCase):
    def test_indices_where_it_switches(self):
        self.assertEqual(list(fix_type_changes([False, False, True, True, False])), [2, 4])


class RealRecordingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pvt = load_nav_pvt(RECORDING)
        cls.enu = to_enu(cls.pvt["lat_deg"], cls.pvt["lon_deg"], cls.pvt["height_m"])
        period = find_initial_stationary_period(cls.pvt["speed_m_s"], cls.pvt["itow_ms"])
        cls.flags = flag_epochs(cls.pvt, cls.enu, walking_from=period.end)
        cls.events = group_events(cls.flags, cls.pvt, cls.enu)

    def minutes(self, event):
        return event.start_min, event.end_min

    def test_the_three_time_gaps_are_found(self):
        # A 30 s gap after epoch 9, a 2 s gap after epoch 297 and a 384 s gap after epoch 3011.
        self.assertEqual(list(np.flatnonzero(self.flags["time_gap"])), [10, 298, 3012])

    def test_finds_the_speed_spike_around_minute_22_6(self):
        self.assertTrue(any(e.is_major and "speed_jump" in e.kinds and e.start_min < 22.8 and e.end_min > 22.5
                            for e in self.events))

    def test_finds_the_poor_accuracy_around_minute_31_3(self):
        self.assertTrue(any("poor_accuracy" in e.kinds and e.start_min < 31.5 and e.end_min > 31.2
                            for e in self.events))

    def test_there_are_few_major_events(self):
        major = [e for e in self.events if e.is_major]
        self.assertTrue(3 <= len(major) <= 15, len(major))

    def test_dgps_only_in_the_first_20_minutes(self):
        minutes = (self.pvt["itow_ms"] - self.pvt["itow_ms"][0]) / 60000
        self.assertTrue(self.pvt["differential"][minutes < 20].any())
        self.assertFalse(self.pvt["differential"][minutes >= 21].any())
        self.assertEqual(len(fix_type_changes(self.pvt["differential"])), 60)


if __name__ == "__main__":
    unittest.main()
