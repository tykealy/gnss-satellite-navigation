import csv
import io
import unittest
from contextlib import redirect_stdout
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

import georinex as gr
import numpy as np

from lib.classes.gps_satellite_state import GPS_PSEUDORANGE_CODES, GpsSatelliteCalculator
from tools.export_satellite_states import load_observations, main


ROOT = Path(__file__).resolve().parents[1]
LOGS = ROOT / "gnss-logs"
REFERENCE_EPOCH = "2026-12-13T11:15:37.999000000"
PRECISE_EPOCH = "2026-12-13T11:16:04.999000000"


class SatelliteExportTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.obs_path = Path(directory.name) / "campus.obs"
        self.nav_path = LOGS / "campus.nav"
        epoch_prefixes = (
            "> 2026 12 13 11 15 37.999",
            "> 2026 12 13 11 16 04.999",
            "> 2026 12 13 11 16 05.999",
        )
        with (LOGS / "campus.obs").open() as observations:
            lines = []
            for line in observations:
                lines.append(line)
                if line[60:].strip() == "END OF HEADER":
                    break
            for line in observations:
                if line.startswith(epoch_prefixes):
                    lines.append(line)
                    lines.extend(islice(observations, int(line[32:35])))
        self.obs_path.write_text("".join(lines), encoding="ascii")
        self.cli_args = ["--obs", str(self.obs_path), "--nav", str(self.nav_path)]

    def test_exports_all_gps_satellites_for_each_signal(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(self.cli_args), 0)
            l1 = self.obs_path.with_name("campus_GPS_L1_satellite_states.csv")
            explicit = self.obs_path.with_name("explicit.csv")
            self.assertEqual(main([*self.cli_args, "--signal", "L1", "--output", str(explicit)]), 0)
            self.assertEqual(main([*self.cli_args, "--constellation", "G", "--signal", "L2"]), 0)
            l2 = self.obs_path.with_name("campus_GPS_L2_satellite_states.csv")
        self.assertEqual(l1.read_bytes(), explicit.read_bytes())
        for signal, path in (("L1", l1), ("L2", l2)):
            with self.subTest(signal=signal), path.open(newline="") as file:
                rows = list(csv.DictReader(file))
                self.assert_rows_match_observations(rows, signal)

        with l1.open(newline="") as file:
            rows = list(csv.DictReader(file))
        sample = {row["satellite"]: row for row in rows if row["observation_epoch_gps"] == REFERENCE_EPOCH}
        with (ROOT / "tests/fixtures/campus_gps_states.csv").open(newline="") as file:
            reference = {row["satellite"]: row for row in csv.DictReader(file)}
        self.assertEqual(sample.keys(), reference.keys())
        for satellite, expected in reference.items():
            self.assertEqual(float(sample[satellite]["pseudorange_m"]), float(expected["pseudorange_m"]))
            time = np.datetime64(sample[satellite]["transmission_time_gps"])
            self.assertLessEqual(abs(time - np.datetime64(expected["transmission_time_gps"])),
                                 np.timedelta64(2, "ns"))
        row = next(row for row in rows if row["observation_epoch_gps"] == PRECISE_EPOCH
                   and row["satellite"] == "G03")
        self.assertEqual(row["transmission_time_gps"], "2026-12-13T11:16:04.927011264")

    def assert_rows_match_observations(self, rows, signal):
        obs = load_observations(self.obs_path, signal)
        nav = gr.load(self.nav_path, use={"G"})
        calculator = GpsSatelliteCalculator(obs, nav, signal=signal)
        expected = {}
        observed_ranges = obs[GPS_PSEUDORANGE_CODES[signal]]
        for index in range(obs.sizes["time"]):
            for state in calculator.at_epoch(index, "G"):
                key = (np.datetime_as_string(state.observation_epoch, unit="ns"), state.satellite)
                expected[key] = state
        keys = [(row["observation_epoch_gps"], row["satellite"]) for row in rows]
        self.assertEqual(keys, sorted(expected))
        self.assertGreater(len(keys), obs.sizes["time"])
        for key, row in zip(keys, rows, strict=True):
            state = expected[key]
            self.assertEqual(row["signal"], signal)
            self.assertEqual(float(row["pseudorange_m"]),
                             observed_ranges.sel(time=np.datetime64(key[0]), sv=key[1]).item())
            self.assertEqual(np.datetime64(row["ephemeris_epoch_gps"]), state.ephemeris_epoch)
            self.assertEqual(np.datetime64(row["transmission_time_gps"]), state.transmission_time_gps)
            self.assertEqual(float(row["satellite_clock_offset_s"]), state.satellite_clock_offset_s)
            self.assertEqual(tuple(float(row[col]) for col in ("x_m", "y_m", "z_m")),
                             state.position_ecef_m)
            self.assertEqual(tuple(float(row[col]) for col in (
                "latitude_deg", "longitude_deg", "ellipsoidal_height_m",
            )), state.position_geodetic)

    def test_missing_l2_observable_reports_an_error(self):
        text = self.obs_path.read_text(encoding="ascii")
        self.obs_path.write_text(text.replace(" C2X ", " C2L ", 1), encoding="ascii")
        with self.assertRaisesRegex(ValueError, "GPS L2 requires the C2X"):
            load_observations(self.obs_path, "L2")
