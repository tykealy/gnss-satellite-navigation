import unittest
from pathlib import Path

import numpy as np

from lib.signal_environment import (
    azimuth_concentration, circular_mean_deg, compare_to_typical, epoch_signal_metrics,
    fixed_satellites, residual_rms_by, signal_drops, sky_grid,
)
from lib.ubx_reader import load_nav_pvt, load_nav_sat

ROOT = Path(__file__).resolve().parents[1]
RECORDING = ROOT / "gnss-logs" / "f9p-20261213-1915-2016-combined.ubx"


def make_sat(cno, elevation, azimuth, used, residual, itow=None, gnss_id=None, sv_id=None):
    count = len(cno)
    return {
        "itow_ms": np.array(itow if itow is not None else [1000] * count),
        "gnss_id": np.array(gnss_id if gnss_id is not None else [0] * count),
        "sv_id": np.array(sv_id if sv_id is not None else range(1, count + 1)),
        "cno_dbhz": np.array(cno), "elevation_deg": np.array(elevation, dtype=float),
        "azimuth_deg": np.array(azimuth, dtype=float), "used": np.array(used, dtype=bool),
        "pr_residual_m": np.array(residual, dtype=float), "quality": np.zeros(count, dtype=int),
    }


class CompassTest(unittest.TestCase):
    def test_average_of_350_and_10_degrees_is_north(self):
        result = circular_mean_deg([350, 10])
        self.assertAlmostEqual(min(result, 360 - result), 0.0, places=6)  # 0 degrees, not 180

    def test_concentration(self):
        self.assertAlmostEqual(azimuth_concentration([90, 90, 90]), 1.0)
        self.assertAlmostEqual(azimuth_concentration([0, 90, 180, 270]), 0.0, places=9)
        self.assertGreater(azimuth_concentration([310, 320, 330]), 0.98)


class ResidualRmsTest(unittest.TestCase):
    def test_groups_used_satellites_and_ignores_unused(self):
        sat = make_sat(cno=[15, 18, 40, 45, 15], elevation=[10] * 5, azimuth=[0] * 5,
                       used=[True, True, True, True, False], residual=[3, -4, 1, -1, 100])
        table = residual_rms_by(sat, sat["cno_dbhz"], [0, 30, 60])
        self.assertEqual(list(table["count"]), [2, 2])               # the unused 100 m reading is ignored
        np.testing.assert_allclose(table["rms_m"], [np.sqrt((9 + 16) / 2), 1.0])  # sqrt(12.5) and 1

    def test_real_recording_weak_signals_have_larger_residuals(self):
        sat = load_nav_sat(RECORDING)
        table = residual_rms_by(sat, sat["cno_dbhz"], [0, 20, 25, 30, 35, 60])
        self.assertTrue(np.all(np.diff(table["rms_m"]) < 0))   # stronger signal, smaller residual
        self.assertGreater(table["rms_m"][0], 4 * table["rms_m"][-1])


class SkyGridTest(unittest.TestCase):
    def test_average_and_tracked_share_per_patch(self):
        # Two satellites in the north (0-45 deg) at 20 deg elevation: one tracked at 30, one not tracked.
        # One tracked at 40 in the east (45-90 deg). A fourth reading (satellite 9) is left out.
        sat = make_sat(cno=[30, 0, 40, 25], elevation=[20, 20, 20, 20], azimuth=[10, 20, 60, 10],
                       used=[True, False, True, False], residual=[0] * 4, sv_id=[1, 2, 3, 9])
        grid = sky_grid(sat, azimuth_step=45, elevation_edges=(10, 30, 50), exclude_keys=[9])
        self.assertEqual(grid["count"][0, 0], 2)
        self.assertAlmostEqual(grid["mean_cno_dbhz"][0, 0], 30.0)
        self.assertAlmostEqual(grid["tracked_share"][0, 0], 0.5)
        self.assertAlmostEqual(grid["mean_cno_dbhz"][0, 1], 40.0)
        self.assertTrue(np.isnan(grid["mean_cno_dbhz"][1, 0]))  # nothing in this patch
        self.assertEqual(grid["count"].sum(), 3)

    def test_rows_option_selects_part_of_the_recording(self):
        sat = make_sat(cno=[30, 40], elevation=[20, 20], azimuth=[10, 10], used=[True, True], residual=[0, 0])
        grid = sky_grid(sat, rows=np.array([False, True]), elevation_edges=(10, 50))
        self.assertAlmostEqual(grid["mean_cno_dbhz"][0, 0], 40.0)


class FixedSatellitesTest(unittest.TestCase):
    def test_finds_the_satellite_that_does_not_move(self):
        count = 600
        elevation = np.r_[np.full(count, 47.0), np.linspace(10, 80, count)]   # satellite 1 fixed, satellite 2 moving
        sat = make_sat(cno=[30] * (2 * count), elevation=elevation, azimuth=[100.0] * (2 * count),
                       used=[True] * (2 * count), residual=[0] * (2 * count),
                       itow=list(range(count)) * 2, gnss_id=[1] * count + [0] * count, sv_id=[128] * count + [5] * count)
        self.assertEqual(fixed_satellites(sat), [1128])

    def test_a_satellite_with_too_few_readings_is_not_judged(self):
        sat = make_sat(cno=[30] * 10, elevation=[47.0] * 10, azimuth=[100.0] * 10, used=[True] * 10, residual=[0] * 10)
        self.assertEqual(fixed_satellites(sat), [])

    def test_real_recording_finds_sbas_and_the_fixed_qzss_satellite(self):
        sat, pvt = load_nav_sat(RECORDING), load_nav_pvt(RECORDING)
        fixed = fixed_satellites(sat, rows=sat["itow_ms"] >= pvt["itow_ms"][391])
        self.assertTrue({1127, 1128, 1129, 1137, 5008} <= set(fixed))        # four SBAS satellites and QZSS 8
        self.assertFalse(any(key // 1000 == 0 for key in fixed))             # no GPS satellite is fixed


class EpochMetricsAndComparisonTest(unittest.TestCase):
    def test_epoch_metrics(self):
        sat = make_sat(cno=[40, 30, 20, 36], elevation=[60, 20, 45, 50], azimuth=[0] * 4,
                       used=[True, True, False, True], residual=[3, -4, 50, 0], itow=[1000, 1000, 1000, 2000])
        metrics = epoch_signal_metrics(sat)
        self.assertEqual(list(metrics["itow_ms"]), [1000, 2000])
        np.testing.assert_allclose(metrics["mean_cno_dbhz"], [35.0, 36.0])
        np.testing.assert_allclose(metrics["rms_residual_m"], [np.sqrt((9 + 16) / 2), 0.0])
        self.assertEqual(list(metrics["tracked"]), [3, 1])
        self.assertEqual(list(metrics["used"]), [2, 1])
        self.assertEqual(list(metrics["used_below_30deg"]), [1, 0])

    def test_compare_to_typical_flags_unusual_values(self):
        metrics = {"itow_ms": np.arange(100), "mean_cno_dbhz": np.r_[np.full(90, 28.0) + np.linspace(-1, 1, 90), np.full(10, 20.0)]}
        window = np.arange(100) >= 90
        row = compare_to_typical(metrics, window, ~window)[0]
        self.assertAlmostEqual(row["during"], 20.0)
        self.assertAlmostEqual(row["typical"], 28.0, places=1)
        self.assertTrue(row["outside"])
        calm = compare_to_typical(metrics, (np.arange(100) >= 40) & (np.arange(100) < 50), ~window)[0]
        self.assertFalse(calm["outside"])


class SignalDropsTest(unittest.TestCase):
    @staticmethod
    def two_satellites():
        """Satellite A (north-west) and B (south-east), each at 30 dB-Hz for 10 minutes; A falls to 15
        dB-Hz between seconds 300 and 330 while B stays at 30."""
        itow, cno, elevation, azimuth, sv = [], [], [], [], []
        for second in range(0, 600):
            for sat_id, direction in ((1, 315.0), (2, 135.0)):
                itow.append(second * 1000)
                sv.append(sat_id)
                elevation.append(40.0)
                azimuth.append(direction)
                cno.append(15 if sat_id == 1 and 300 <= second <= 330 else 30)
        count = len(itow)
        return make_sat(cno=cno, elevation=elevation, azimuth=azimuth, used=[True] * count, residual=[0] * count,
                        itow=itow, sv_id=sv)

    def test_finds_the_satellite_that_faded_and_its_direction(self):
        drops = signal_drops(self.two_satellites(), 300_000, 330_000)
        self.assertEqual(list(drops["sv_id"]), [1, 2])               # largest drop first
        self.assertAlmostEqual(drops["drop_db"][0], 15.0)
        self.assertAlmostEqual(drops["drop_db"][1], 0.0)
        self.assertAlmostEqual(drops["azimuth_deg"][0], 315.0, places=6)
        self.assertAlmostEqual(drops["baseline_dbhz"][0], 30.0)
        self.assertAlmostEqual(drops["during_dbhz"][0], 15.0)

    def test_satellite_with_too_few_readings_is_skipped(self):
        sat = self.two_satellites()
        keep = ~((sat["sv_id"] == 2) & (sat["itow_ms"] > 240_000))  # B has no readings during the stretch
        sat = {name: values[keep] for name, values in sat.items()}
        self.assertEqual(list(signal_drops(sat, 300_000, 330_000)["sv_id"]), [1])  # only A can be compared

    def test_real_recording_event_at_minute_31_fades_the_north_west(self):
        sat, pvt = load_nav_sat(RECORDING), load_nav_pvt(RECORDING)
        drops = signal_drops(sat, pvt["itow_ms"][1842], pvt["itow_ms"][1884])
        top = drops["azimuth_deg"][:4]
        self.assertGreater(drops["drop_db"][3], 10)                  # four satellites lost more than 10 dB
        self.assertGreater(azimuth_concentration(top), 0.95)         # all in the same part of the sky
        self.assertTrue(300 < circular_mean_deg(top) < 340)          # north-west


if __name__ == "__main__":
    unittest.main()
