"""Export all GPS satellite states over a RINEX 3 observation file."""

import argparse
import csv
from itertools import islice
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
import warnings

import georinex as gr
from georinex.rio import opener
import numpy as np

from lib.classes.gps_satellite_state import GPS_PSEUDORANGE_CODES, GpsSatelliteCalculator, GpsSatelliteState


COLUMNS = (
    "satellite", "observation_epoch_gps", "ephemeris_epoch_gps",
    "transmission_time_gps", "pseudorange_m", "satellite_clock_offset_s",
    "x_m", "y_m", "z_m", "latitude_deg", "longitude_deg", "ellipsoidal_height_m",
    "signal",
)


def load_observations(path: Path, signal: str):
    if int(gr.rinexinfo(path)["version"]) != 3:
        raise ValueError("expected a RINEX 3 observation file")
    code = GPS_PSEUDORANGE_CODES.get(signal)
    if code is None:
        raise ValueError(f"unsupported GPS signal {signal!r}; expected L1 or L2")
    if code not in gr.obsheader3(path)["fields"].get("G", ()):
        raise ValueError(f"GPS {signal} requires the {code} pseudorange observable")

    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Converting non-nanosecond precision")
        obs = gr.load(path, use={"G"}, meas=[code])
    if obs.attrs.get("time_system") != "GPS":
        raise ValueError("expected GPS-time observations")

    # GeoRinex 1.16.2 truncates epoch fractions through floating-point microseconds.
    epochs = []
    gps_epochs = []
    with opener(path) as rinex:
        for line in rinex:
            if line[60:].strip() == "END OF HEADER":
                break
        for line in rinex:
            if not line.startswith("> "):
                raise ValueError("expected a RINEX observation epoch")
            records = list(islice(rinex, int(line[32:35])))
            if line[31] not in "01":
                continue
            year, month, day, hour, minute, second = line[2:30].split()
            seconds, dot, fraction = second.partition(".")
            timestamp = f"{year}-{month}-{day}T{hour}:{minute}:{seconds.zfill(2)}{dot}{fraction}"
            epoch = np.datetime64(timestamp, "ns")
            epochs.append(epoch)
            if any(record.startswith("G") for record in records):
                gps_epochs.append(epoch)

    exact_times = np.array(gps_epochs, dtype="datetime64[ns]")
    loaded_times = obs.time.values.astype("datetime64[ns]")
    if (
        len(exact_times) != len(loaded_times)
        or np.isnat(loaded_times).any()
        or np.any(abs(exact_times - loaded_times) > np.timedelta64(1, "us"))
    ):
        raise ValueError("could not align GeoRinex observations with the exact RINEX epochs")
    return obs.assign_coords(time=exact_times).reindex(time=epochs).sortby("time")


def state_row(state: GpsSatelliteState):
    timestamps = (state.observation_epoch, state.ephemeris_epoch, state.transmission_time_gps)
    latitude, longitude, height = state.position_geodetic
    values = (
        state.pseudorange_m, state.satellite_clock_offset_s,
        *state.position_ecef_m, latitude, longitude, height,
    )
    if (
        np.isnat(timestamps).any()
        or state.transmission_time_gps >= state.observation_epoch
        or not all(map(isfinite, values))
        or state.pseudorange_m <= 0
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
        or not 15_000_000 <= height <= 25_000_000
    ):
        return None
    return (
        state.satellite,
        *(np.datetime_as_string(time, unit="ns") for time in timestamps),
        *(float(value) for value in values),
    )


def export_states(obs_path: Path, nav_path: Path, output: Path, *, signal: str = "L1"):
    signal = signal.upper()
    obs = load_observations(obs_path, signal)
    epoch_count = obs.sizes["time"]
    if GPS_PSEUDORANGE_CODES[signal] not in obs:
        return 0, 0, epoch_count, 0
    nav = gr.load(nav_path, use={"G"})
    calculator = GpsSatelliteCalculator(obs, nav, signal=signal)
    satellites = sorted(obs.sv.values)
    exported_epochs = 0
    written = 0
    invalid = 0
    with TemporaryDirectory(dir=output.parent) as directory:
        pending = Path(directory) / output.name
        with pending.open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(COLUMNS)
            for index in range(epoch_count):
                rows_before_epoch = written
                for satellite in satellites:
                    try:
                        states = calculator.at_epoch(index, satellite)
                    except (ArithmeticError, ValueError):
                        invalid += 1
                        continue
                    for state in states:
                        row = state_row(state)
                        if row is None:
                            invalid += 1
                            continue
                        writer.writerow((*row, signal))
                        written += 1
                if written > rows_before_epoch:
                    exported_epochs += 1
        if written:
            output.hardlink_to(pending)
    return written, exported_epochs, epoch_count, invalid


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--obs", required=True, type=Path, help="RINEX 3 observation file")
    parser.add_argument("--nav", required=True, type=Path, help="RINEX navigation file")
    parser.add_argument("--constellation", type=str.upper, choices=("G",), default="G",
                        help="Satellite constellation (G = GPS; default: G)")
    parser.add_argument("--signal", type=str.upper, choices=GPS_PSEUDORANGE_CODES, default="L1",
                        help="GPS signal (default: L1)")
    parser.add_argument("--output", type=Path, help="New CSV file (default: next to the observation file)")
    args = parser.parse_args(argv)
    output = args.output or args.obs.with_name(f"{args.obs.stem}_GPS_{args.signal}_satellite_states.csv")

    try:
        written, exported_epochs, epoch_count, invalid = export_states(
            args.obs, args.nav, output, signal=args.signal,
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")

    summary = (
        f"GPS {args.signal}: {written} satellite states across {exported_epochs}/{epoch_count} epochs; "
        f"{invalid} invalid states skipped."
    )
    if not written:
        parser.exit(1, f"{summary} No CSV written.\n")
    print(f"{summary}\nSaved to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
