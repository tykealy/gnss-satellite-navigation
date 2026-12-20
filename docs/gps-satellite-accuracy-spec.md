# GPS satellite state accuracy specification

`GpsSatelliteCalculator.at_epoch()` returns the satellite position at signal transmission in ECEF meters and as WGS84 geodetic coordinates. `position_geodetic` is ordered as `(latitude_deg, longitude_deg, ellipsoidal_height_m)`.

## Acceptance criteria

| Quantity | Pass criterion |
| --- | --- |
| GPS transmission timestamp | Within 2 ns of an independent calculation using the same receive timestamp, C1C pseudorange, and broadcast ephemeris record. Include the orbital relativistic clock correction and exclude the signal-specific group delay (TGD). |
| Broadcast ECEF position | Within 1 cm in 3D of an independent broadcast-orbit calculation using the same ephemeris record and transmission timestamp. Compare in transmission-time ECEF; apply Earth rotation separately if comparing in the receiver's reception-time frame. |
| WGS84 conversion | For identical ECEF inputs, agree with GeographicLib's WGS84 geocentric inverse to within `1e-8°` for latitude and longitude and 1 mm for ellipsoidal height. Compare longitude modulo 360° and skip the longitude comparison at the exact poles, where it is undefined. |
| Notebook display | Each row in `lib/reverse-tramission-time.ipynb` displays the ECEF and geodetic coordinates from its own satellite state. Check all seven satellite rows at observation index 5 in the notebook's campus-log example. |

The timestamp and ECEF tolerances measure agreement with a reference implementation of the broadcast calculation. They are not claims about the satellite's true position.

## Verification data

- Start with `gnss-logs/campus.obs` and `gnss-logs/campus.nav`, using the observation window configured in the notebook. Record the selected ephemeris epoch alongside each expected timestamp and position.
- Cover a GPS week boundary and a case with multiple candidate ephemeris records. Verify record selection separately from the orbit calculation so an incorrect selection cannot pass the position check.
- Check synthetic WGS84 cases at the equator, at and near the poles, near the antimeridian, and at GPS orbital altitude.
- Record the reference software and version, inputs, and expected values. Generate expected values independently of the code under test.

### Run the campus regression tests

From the repository root in the `gnss` environment defined by `environment.yml`:

```sh
python -m unittest discover -s tests
```

The [campus reference fixture](../tests/fixtures/campus_gps_states.csv) uses the C1C observations at index 5 (`2026-12-13T11:15:37.999` GPS time). RTKLIB Explorer (`00af5adf724b5ffd2cc6f25cab6db3d4b11b6a3a`) parsed `campus.nav`. For each satellite, select the ephemeris with the clock reference epoch nearest to receive time minus C1C light travel time. Iterate the clock offset returned by RTKLIB's `eph2pos` at the candidate transmission time, subtracting it from the preliminary transmission time. This offset includes relativity and excludes TGD. Use `eph2pos` again at the corrected transmission time for the ECEF coordinates, and convert those coordinates using GeographicLib 2.6 (`CartConvert -r -p 10`). The reference tools are needed to regenerate the fixture, not to run the tests.

## Real-world orbit accuracy

Compare positions computed from healthy broadcast ephemerides within their fit intervals against matching IGS SP3 precise orbits. Match satellite IDs and GPS timestamps, account for differences in the terrestrial reference frame and satellite reference point, and document any interpolation. Report the median, 95th percentile, and maximum 3D error. Set the pass threshold for this comparison from the accuracy requirements of the receiver-position solution.
