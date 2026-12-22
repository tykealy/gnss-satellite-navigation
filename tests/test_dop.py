import unittest
from pathlib import Path

import numpy as np

from lib.dop import compare_dop, dop_per_epoch, geometry_dop
from lib.ubx_reader import load_nav_dop, load_nav_sat

ROOT = Path(__file__).resolve().parents[1]
RECORDING = ROOT / "gnss-logs" / "f9p-20261213-1915-2016-combined.ubx"


class GeometryDopTest(unittest.TestCase):
    def test_ideal_layout_matches_hand_calculation(self):
        # One satellite overhead and three on the horizon, 120 degrees apart.
        # By hand: Q = diag(2/3, 2/3) for East/North, and [[4/3, -1/3], [-1/3, 1/3]] for Up/clock.
        dop = geometry_dop([90, 0, 0, 0], [0, 0, 120, 240])
        self.assertAlmostEqual(dop["hdop"], np.sqrt(4 / 3), places=6)
        self.assertAlmostEqual(dop["vdop"], np.sqrt(4 / 3), places=6)
        self.assertAlmostEqual(dop["pdop"], np.sqrt(8 / 3), places=6)
        self.assertAlmostEqual(dop["tdop"], np.sqrt(1 / 3), places=6)
        self.assertAlmostEqual(dop["gdop"], np.sqrt(3), places=6)

    def test_bunched_satellites_are_worse_than_spread_satellites(self):
        spread = geometry_dop([30, 30, 30, 30, 80], [0, 90, 180, 270, 0])
        bunched = geometry_dop([40, 45, 50, 55, 60], [10, 20, 30, 40, 50])
        self.assertGreater(bunched["pdop"], 3 * spread["pdop"])

    def test_more_satellites_never_make_it_worse(self):
        four = geometry_dop([90, 0, 0, 0], [0, 0, 120, 240])
        five = geometry_dop([90, 0, 0, 0, 30], [0, 0, 120, 240, 60])
        self.assertLessEqual(five["pdop"], four["pdop"] + 1e-12)

    def test_needs_four_satellites(self):
        with self.assertRaises(ValueError):
            geometry_dop([10, 20, 30], [0, 90, 180])

    def test_satellites_in_one_direction_cannot_give_a_position(self):
        with self.assertRaises(np.linalg.LinAlgError):
            geometry_dop([45, 45, 45, 45], [90, 90, 90, 90])


class DopPerEpochTest(unittest.TestCase):
    @staticmethod
    def sat(itow, elevation, azimuth, used):
        count = len(itow)
        return {"itow_ms": np.array(itow), "elevation_deg": np.array(elevation, dtype=float),
                "azimuth_deg": np.array(azimuth, dtype=float), "used": np.array(used, dtype=bool),
                "gnss_id": np.zeros(count, dtype=int), "sv_id": np.arange(count), "cno_dbhz": np.zeros(count, dtype=int)}

    def test_groups_by_epoch_and_counts_only_used_satellites(self):
        # Epoch 1000: the ideal layout (4 used) plus one unused satellite. Epoch 2000: only 3 used.
        sat = self.sat(
            [1000] * 5 + [2000] * 4,
            [90, 0, 0, 0, 45, 90, 0, 0, 0],
            [0, 0, 120, 240, 10, 0, 0, 120, 240],
            [True, True, True, True, False, True, True, True, False],
        )
        result = dop_per_epoch(sat)
        self.assertEqual(list(result["itow_ms"]), [1000, 2000])
        self.assertEqual(list(result["num_sats"]), [4, 3])
        self.assertAlmostEqual(result["pdop"][0], np.sqrt(8 / 3), places=6)
        self.assertTrue(np.isnan(result["pdop"][1]))  # only 3 used satellites

    def test_using_all_satellites_changes_the_answer(self):
        sat = self.sat([1000] * 5, [90, 0, 0, 0, 45], [0, 0, 120, 240, 10], [True, True, True, True, False])
        self.assertLess(dop_per_epoch(sat, used_only=False)["pdop"][0], dop_per_epoch(sat)["pdop"][0])


class CompareWithReceiverTest(unittest.TestCase):
    def test_compares_only_epochs_both_have(self):
        own = {"itow_ms": np.array([1, 2, 3]), "pdop": np.array([1.0, 2.0, 3.0]),
               "hdop": np.array([0.5, 0.5, 0.5]), "vdop": np.array([1.0, 1.0, np.nan])}
        receiver = {"itow_ms": np.array([2, 3, 4]), "pdop": np.array([2.5, 3.0, 9.0]),
                    "hdop": np.array([0.5, 0.5, 0.5]), "vdop": np.array([1.0, 1.0, 1.0])}
        result = compare_dop(own, receiver)
        self.assertEqual(result["pdop"]["epochs"], 2)
        self.assertAlmostEqual(result["pdop"]["mean_abs"], 0.25)
        self.assertAlmostEqual(result["pdop"]["max_abs"], 0.5)
        self.assertEqual(result["vdop"]["epochs"], 1)  # the NaN epoch is left out

    def test_real_recording_agrees_with_the_receiver(self):
        own = dop_per_epoch(load_nav_sat(RECORDING))
        result = compare_dop(own, load_nav_dop(RECORDING))
        self.assertEqual(result["pdop"]["epochs"], 3246)
        # Measured: PDOP differs by 0.057 on average and 0.22 at the 95th percentile.
        self.assertLess(result["pdop"]["mean_abs"], 0.1)
        self.assertLess(result["pdop"]["p95_abs"], 0.3)
        self.assertLess(result["hdop"]["mean_abs"], 0.05)
        self.assertLess(result["vdop"]["mean_abs"], 0.1)


if __name__ == "__main__":
    unittest.main()
