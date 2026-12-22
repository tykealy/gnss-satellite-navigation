import csv
import json
import math
import unittest
import warnings
from dataclasses import replace
from pathlib import Path

import georinex as gr
import numpy as np
import pandas as pd

from lib.classes.gps_satellite_state import GpsSatelliteCalculator


ROOT = Path(__file__).resolve().parents[1]
WINDOW = ("2026-12-13T11:15:32", "2026-12-13T11:15:50")
EPOCH_INDEX = 5
OBSERVATION_EPOCH = np.datetime64("2026-12-13T11:15:37.999", "ns")
ECEF_COLUMNS = ("x_m", "y_m", "z_m")
GEODETIC_COLUMNS = ("latitude_deg", "longitude_deg", "ellipsoidal_height_m")


class CampusGpsStateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        logs = ROOT / "gnss-logs"
        cls.nav = gr.load(logs / "campus.nav")
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="Converting non-nanosecond precision")
            cls.obs = gr.load(logs / "campus.obs", tlim=WINDOW)
        states = GpsSatelliteCalculator(cls.obs, cls.nav).at_epoch(EPOCH_INDEX, "G")
        cls.states = {state.satellite: state for state in states}
        with (ROOT / "tests/fixtures/campus_gps_states.csv").open(newline="") as fixture:
            cls.reference = {row["satellite"]: row for row in csv.DictReader(fixture)}

    def test_epoch_against_independent_reference(self):
        self.assertEqual(self.states.keys(), self.reference.keys())
        for satellite, expected in self.reference.items():
            with self.subTest(satellite=satellite):
                state = self.states[satellite]
                self.assertEqual(state.observation_epoch, OBSERVATION_EPOCH)
                self.assertEqual(state.ephemeris_epoch, np.datetime64(expected["ephemeris_epoch"]))
                self.assertAlmostEqual(state.pseudorange_m, float(expected["pseudorange_m"]), delta=1e-6)
                expected_time = np.datetime64(expected["transmission_time_gps"], "ns")
                time_error = abs(state.transmission_time_gps - expected_time)
                self.assertLessEqual(time_error, np.timedelta64(2, "ns"))

                expected_ecef = tuple(float(expected[column]) for column in ECEF_COLUMNS)
                self.assertLessEqual(math.dist(state.position_ecef_m, expected_ecef), 0.01)

                # Use identical ECEF input for the inverse conversion comparison.
                latitude, longitude, height = replace(state, position_ecef_m=expected_ecef).position_geodetic
                expected_latitude, expected_longitude, expected_height = (
                    float(expected[column]) for column in GEODETIC_COLUMNS
                )
                self.assertAlmostEqual(latitude, expected_latitude, delta=1e-8)
                self.assertLessEqual(abs(math.remainder(longitude - expected_longitude, 360)), 1e-8)
                self.assertAlmostEqual(height, expected_height, delta=0.001)

    def test_notebook_displays_each_satellites_coordinates(self):
        path = ROOT / "lib/reverse-tramission-time.ipynb"
        notebook = json.loads(path.read_text(encoding="utf-8"))
        cell = next(cell for cell in notebook["cells"] if cell.get("id") == "4abd0036")
        displayed = []
        namespace = {
            "GpsSatelliteCalculator": GpsSatelliteCalculator,
            "obs": self.obs,
            "nav": self.nav,
            "pd": pd,
            "display": displayed.append,
        }
        exec(compile("".join(cell["source"]), str(path), "exec"), namespace)

        self.assertEqual(len(displayed), 1)
        frame = displayed[0]
        self.assertCountEqual(frame.index, self.reference.keys())
        for satellite, state in self.states.items():
            with self.subTest(satellite=satellite):
                self.assertEqual(tuple(frame.loc[satellite, list(ECEF_COLUMNS)]), state.position_ecef_m)
                self.assertEqual(tuple(frame.loc[satellite, list(GEODETIC_COLUMNS)]), state.position_geodetic)

    def test_l1_is_the_default(self):
        explicit = GpsSatelliteCalculator(self.obs, self.nav, signal="L1")
        states = {state.satellite: state for state in explicit.at_epoch(EPOCH_INDEX, "G")}
        self.assertEqual(states, self.states)

    def test_l2_uses_c2x_without_requiring_or_falling_back_to_l1(self):
        obs = self.obs.isel(time=slice(EPOCH_INDEX, EPOCH_INDEX + 2)).sel(sv=["G03", "G06"]).copy(deep=True)
        obs["C2X"].values[:] = [[20_985_472.06, 23_983_396.64], [np.nan, 23_983_396.64]]
        nav = self.nav.copy()
        for field in ("Eccentricity", "SVclockBias", "SVclockDrift", "SVclockDriftRate"):
            nav[field] = nav[field].where(nav[field].isnull(), 0)
        calculator = GpsSatelliteCalculator(obs, nav, signal="L2")
        l2_only = GpsSatelliteCalculator(obs.drop_vars("C1C"), nav, signal="L2")

        states = calculator.at_epoch(0, "G")
        self.assertEqual(states, l2_only.at_epoch(0, "G"))
        l2_state = next(state for state in states if state.satellite == "G03")
        self.assertEqual(l2_state.pseudorange_m, 20_985_472.06)
        self.assertEqual(l2_state.transmission_time_gps, OBSERVATION_EPOCH - np.timedelta64(70, "ms"))
        self.assertTrue(np.isfinite(obs["C1C"].sel(sv="G03").values[1]))
        self.assertEqual([state.satellite for state in calculator.at_epoch(1, "G")], ["G06"])
        with self.assertRaisesRegex(ValueError, "L2.*C2X"):
            GpsSatelliteCalculator(obs.drop_vars("C2X"), nav, signal="L2")
