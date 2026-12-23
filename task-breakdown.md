# GNSS Campus Experiment — Task Division

## Objective

Independently implement the standard Single Point Positioning (SPP) algorithm, evaluate the reconstructed campus trajectory, investigate positioning problems, and test potential improvements. Algorithmic novelty is not an explicit requirement of the assignment.

## Existing progress

- Campus GNSS data collection completed (approximately five minutes stationary, followed by walking).
- UBX recording and converted RINEX OBS/NAV files available.
- Satellite transmission time, clock offset and ECEF position calculations completed, according to current project progress.
- Receiver-generated MRTKLIB trajectory available for comparison.

No data recollection or repetition of completed tasks is required. This plan covers experimental work only, excluding report writing and presentation preparation.

## Member 1 — Standard SPP Implementation

**Objective:** Independently implement the established SPP positioning algorithm.

- [x] Implement the pseudorange observation model.
- [x] Construct the Jacobian matrix.
- [x] Implement iterative least squares.
- [x] Estimate receiver coordinates and clock bias.
- [x] Convert ECEF to latitude, longitude and ellipsoidal height.
- [x] Handle convergence and invalid solutions.
- [x] Generate the baseline SPP trajectory.

**Input:** Existing satellite positions, pseudoranges and satellite clock corrections.

**Deliverable:** Working baseline SPP solver and estimated trajectory.

## Member 2 — SPP Correction and Improvement

**Objective:** Investigate measurement errors and develop potential solutions.

- [ ] Investigate ionospheric and tropospheric delays.
- [ ] Verify Earth rotation correction and implement it if missing.
- [ ] Analyze L1 and L2 measurement differences.
- [ ] Develop satellite filtering strategies using elevation and signal strength.
- [ ] Implement measurement weighting for weighted least squares.
- [ ] Investigate dual-frequency corrections if justified by the measurements (optional).

**Input:** Existing OBS/NAV data, satellite positions and MRTKLIB receiver positions as approximate coordinates during development.

**Deliverable:** Independent, configurable correction and optimization modules, with mathematical justification for each method.

## Member 3 — Experimental Analysis and Validation

**Objective:** Evaluate positioning performance and identify unexpected phenomena.

- [ ] Analyze the existing MRTKLIB trajectory.
- [ ] Analyze the initial five-minute stationary period.
- [ ] Calculate stationary position standard deviation in East, North and Up directions.
- [ ] Calculate and visualize PDOP, HDOP and VDOP.
- [ ] Analyze satellite availability and signal strength.
- [ ] Identify abnormal positions, trajectory deviations and discontinuities.
- [ ] Investigate potential environmental effects, including obstruction and multipath.
- [ ] Develop reusable evaluation functions for comparing positioning algorithms.

**Input:** Existing UBX recording, satellite positions and MRTKLIB trajectory.

**Deliverable:** Experimental findings, trajectory plots, statistical metrics and reusable evaluation tools.

## Parallel Development

All three members can begin immediately using the existing data. No member needs to wait for another to complete their module before starting.

```mermaid
flowchart TD
    A[Existing GNSS data and satellite calculations] --> B[Member 1: Standard SPP]
    A --> C[Member 2: Corrections and improvements]
    A --> D[Member 3: Experimental analysis]
    B --> E[Joint integration and comparative experiments]
    C --> E
    D --> E
    E --> F[Identify problems, propose solutions, evaluate results]
```

| Member | Independent development approach | Suggested interface |
| --- | --- | --- |
| 1 | Develop the baseline solver using existing satellite calculations. | `solve_position(observations)` |
| 2 | Develop correction and weighting functions using approximate receiver positions from MRTKLIB. | `correct_observations(observations, position)` |
| 3 | Develop evaluation tools using the existing MRTKLIB trajectory. | `evaluate_trajectory(positions)` |

Agree on shared data formats, timestamps, coordinate systems and units before development. Integrate the modules once available, and repeat the evaluation using the team's own SPP results.

## Joint Comparative Experiments

| Experiment | Purpose |
| --- | --- |
| Baseline SPP | Establish reference performance using the team's implementation. |
| SPP with atmospheric corrections | Evaluate the influence of atmospheric delay models. |
| Weighted least squares | Evaluate measurement weighting. |
| Satellite filtering | Evaluate the effect of satellite selection and geometry. |
| Dual-frequency SPP (optional) | Evaluate ionospheric correction using L1 and L2. |
| Combined improved SPP | Evaluate the overall effect of justified improvements. |
| MRTKLIB comparison | Compare the team's trajectory against receiver-generated positions. |

Use identical observations and consistent evaluation metrics when comparing configurations. Introduce changes individually where possible to isolate their effects. Record failed solutions and changes in solution availability as well as precision.

## Alignment with Professor's Requirements

| Requirement | Responsibility |
| --- | --- |
| Collect GNSS data on campus for more than 10 minutes | Already completed |
| Design and implement SPP | Member 1 |
| Plot the estimated trajectory | Member 3 |
| Analyze standard deviation and PDOP | Member 3 |
| Identify unexpected phenomena | Members 2 and 3 |
| Investigate possible causes | Members 2 and 3 |
| Attempt to solve identified problems | Members 1 and 2 |
| Evaluate proposed solutions | All members |

## Experimental Principles and Limitations

- Reimplementing established SPP formulas independently satisfies the implementation component; inventing a new algorithm is not explicitly required.
- Correction methods are candidate improvements, not mandatory features. Select them based on experimental findings.
- MRTKLIB positions are a comparison reference, not independently verified ground truth.
- Stationary standard deviation measures precision, not absolute accuracy. Do not interpret the standard deviation of the entire walking trajectory as positioning precision.
- PDOP describes satellite geometry, not directly measured positioning error.
- Existing satellite calculations are assumed usable based on the team's stated progress; verify them during integration.
- The professor prioritizes algorithm design, implementation and analysis over the absolute precision achieved. Negative experimental results are valuable when their causes are investigated.
