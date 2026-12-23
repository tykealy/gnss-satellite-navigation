# GPS Single Point Positioning (SPP)
### Implementation, Experimental Investigation & Findings

---

## Slide 1 — Experiment Objective

### What are we trying to achieve?

- Independently implement GPS Single Point Positioning (SPP).
- Reconstruct our walking trajectory around campus.
- Compare our estimated positions with the receiver-generated trajectory displayed in MRTKLIB.
- Investigate unexpected positioning errors and identify their possible causes.
- Evaluate potential improvements to positioning reliability.

**The main objective is to understand how GNSS positioning works and what affects its performance.**

---

## Slide 2 — Our SPP Implementation

### How did we calculate our receiver position?

```mermaid
flowchart TD
    A[GPS L1 Observations] --> B[Calculate Signal Transmission Time]
    B --> C[Calculate Satellite Positions]
    C --> D[Apply Satellite Clock Corrections]
    D --> E[Construct Pseudorange Observation Model]
    E --> F[Iterative Least Squares]
    F --> G[Estimate Receiver Position and Clock Bias]
    G --> H[Convert ECEF to Latitude, Longitude and Height]
    H --> I[Reconstruct Campus Trajectory]
```

### Why this approach?

- GPS L1 provides a straightforward baseline for single-frequency positioning.
- Least squares allows us to combine measurements from multiple satellites.
- Iterative estimation allows us to determine our position without knowing the initial receiver coordinates.

---

## Slide 3 — Baseline SPP Performance

### Did our implementation work?

| Metric | Result |
|---|---:|
| Total observation epochs | 3,261 |
| Successfully converged | 3,258 |
| Failed solutions | 3 |
| Success rate | **99.91%** |
| Median satellites used | 7 |
| Convergence tolerance | 0.01 m |
| Maximum iterations | 10 |

The three failed epochs contained fewer than four available satellites.

### Initial finding

Our implementation successfully calculated receiver positions throughout almost the entire recording.

However, several converged solutions produced physically implausible positions.

**Numerical convergence alone cannot guarantee positioning accuracy.**

---

## Slide 4 — Comparison with MRTKLIB

### How close is our reconstructed trajectory?

*Visual: Interactive campus map overlay from `compare-spp-mrtklib.ipynb`.*

- 🔵 Our GPS L1 SPP implementation
- 🟠 Receiver-generated positions displayed in MRTKLIB

We synchronized both trajectories using GPS timestamps and obtained **3,247 matched positions**.

| Position difference | Mean | RMS | Maximum absolute |
|---|---:|---:|---:|
| East | 32.18 m | 33.72 m | 172.41 m |
| North | 7.44 m | 13.47 m | 175.65 m |
| Up | 29.44 m | 40.02 m | 537.55 m |
| Horizontal | 34.81 m | 36.31 m | 219.38 m |

### Key observations

- Our trajectory exhibits a substantial systematic eastward displacement.
- Vertical positioning shows particularly large deviations.
- Some individual positions differ by hundreds of meters.

MRTKLIB displays the recorded receiver solution, which we use as a comparison reference. Its absolute accuracy has not been independently verified.

---

## Slide 5 — Stationary Positioning Analysis

### What happens when the receiver is not moving?

We examined the initial five-minute stationary period to evaluate positioning precision without the influence of receiver movement.

*Visual: Horizontal scatter plot of both positioning methods.*

| Standard deviation | Our SPP | MRTKLIB receiver |
|---|---:|---:|
| East | 3.26 m | 0.53 m |
| North | 4.56 m | 1.14 m |
| Up | 14.47 m | 2.66 m |

### Findings

- Our SPP positions fluctuate more in every direction.
- Vertical positioning is significantly less stable than horizontal positioning.
- Even when stationary, our estimated receiver position continuously changes.

### Possible explanation

Our baseline implementation uses independent, equally weighted GPS L1 measurements. The receiver may benefit from additional satellite systems, correction models and internal filtering.

---

## Slide 6 — Unexpected Finding: Extreme Height Variations

### Why does our estimated height behave strangely?

Despite walking around campus, our implementation occasionally estimated heights ranging from approximately:

- **−349 m**
- **+545 m**

These variations are physically implausible for our recording environment.

*Visual: Estimated ellipsoidal height against GPS time.*

### Why is height particularly vulnerable?

- GNSS satellites are predominantly located above the receiver.
- Horizontal measurements generally benefit from better directional distribution.
- Vertical position and receiver clock bias can be difficult to distinguish.
- Pseudorange errors can therefore produce disproportionately large height changes.

### Investigation question

**Are these extreme heights caused by poor satellite geometry, unreliable measurements, or both?**

---

## Slide 7 — Investigation 1: Poor Satellite Geometry

### Case study: 12:02:43 GPS time

*Visual: Skyplot comparing the problematic epoch with a normal eight-satellite epoch.*

| Metric | Observation |
|---|---:|
| Available satellites | 4 |
| PDOP | **140.63** |
| VDOP | **109.79** |
| Estimated height | −209.14 m |
| Residual RMS | 0.00 m |
| Solver converged | Yes |

The four available satellites were distributed over a limited range of directions.

### What happened?

- Poor satellite distribution made the position extremely sensitive to measurement errors.
- The large VDOP indicated particularly weak vertical geometry.
- With exactly four satellites and four unknowns, there were no additional measurements available to verify consistency.

**The solver could perfectly fit the measurements while producing an unreliable position.**

---

## Slide 8 — Experiment: Sensitivity to a 1-Meter Error

### How much can poor geometry amplify measurement errors?

We artificially increased one satellite's pseudorange by just **1 meter** and recalculated the receiver position.

| Satellite modified | Resulting height change |
|---|---:|
| G06 | +61.60 m |
| G11 | −30.33 m |
| G14 | +42.89 m |
| G22 | −74.16 m |

All four experiments successfully converged, with residual RMS remaining near zero.

### Finding

A measurement change of only **1 meter** produced a height change of up to **74 meters**.

This experimentally demonstrates how poor satellite geometry can amplify small measurement errors into extreme positioning deviations.

---

## Slide 9 — Investigation 2: Outlier Satellite Measurements

### Does good satellite geometry guarantee reliable positioning?

We discovered other epochs with reasonable PDOP values but extremely large height deviations.

| GPS time | Satellites | PDOP | Estimated height |
|---|---:|---:|---:|
| 11:43:39 | 8 | 2.02 | 232.04 m |
| 12:05:11 | 8 | 1.85 | −337.90 m |
| 12:12:40 | 6 | 2.42 | −348.79 m |
| 12:12:58 | 7 | 2.05 | −258.89 m |
| 12:16:04 | 7 | 2.29 | 544.82 m |

### What does this suggest?

Satellite geometry alone cannot explain every abnormal position.

Even with well-distributed satellites, an unreliable pseudorange measurement can significantly distort the least-squares solution.

This motivated us to investigate individual satellite measurements.

---

## Slide 10 — Identifying the Outlier: Satellite G30

### Leave-one-out investigation

We removed one satellite at a time and recalculated the receiver position to identify which measurement caused the greatest inconsistency.

| GPS time | Original height | Without G30 | G30 elevation |
|---|---:|---:|---:|
| 11:43:39 | 232.04 m | 31.93 m | 14.78° |
| 12:05:11 | −337.90 m | 31.59 m | 8.82° |
| 12:12:40 | −348.79 m | −3.05 m | 6.95° |
| 12:12:58 | −258.89 m | 60.59 m | 6.88° |
| 12:16:04 | 544.82 m | 10.39 m | 6.14° |

### Findings

- Removing G30 improved measurement consistency in all five investigated cases.
- G30 was consistently located at a low elevation.
- Its recorded signal strength ranged from only 10 to 23 dB-Hz.

At 12:05:11, removing G30 reduced the residual RMS of the remaining measurements from **84.56 m to 2.12 m**.

**G30 was the strongest outlier candidate in these five cases.**

---

## Slide 11 — Why Might G30 Produce Unreliable Measurements?

### Potential environmental and measurement effects

**Low satellite elevation**
- Signals travel through a longer atmospheric path.
- Signals are more vulnerable to nearby obstructions.

**Multipath propagation**
- Buildings and surrounding structures can reflect satellite signals.
- Reflected signals travel additional distances, potentially distorting pseudorange measurements.

**Weak signal strength**
- Weak signals can increase tracking noise and measurement uncertainty.

**Signal obstruction**
- Buildings, trees and other obstacles may prevent direct signal reception.

### Important distinction

Our investigation identified inconsistent G30 measurements. The available evidence cannot establish their exact physical cause.

We also found that automated exclusion flagged G11 more frequently across the complete recording, so permanently excluding G30 would be unjustified.

---

## Slide 12 — Potential Improvements Investigated

### Can we reduce the influence of unreliable measurements?

We evaluated seven different positioning configurations.

| Method | Purpose |
|---|---|
| Standard SPP | Establish baseline performance |
| 5° elevation mask | Remove very low satellites |
| 10° elevation mask | Reduce low-elevation measurements |
| 15° elevation mask | Apply stricter satellite selection |
| Elevation weighting | Reduce the influence of low satellites |
| Signal-strength weighting | Reduce the influence of weak signals |
| Single satellite exclusion | Remove suspected inconsistent measurements |

All methods were evaluated using the same recording and common observation epochs.

---

## Slide 13 — Improvement Results

### Did filtering and weighting improve our results?

| Method | 95th-percentile retained residual RMS |
|---|---:|
| Standard SPP | 9.39 m |
| 5° elevation mask | 9.39 m |
| 10° elevation mask | 9.29 m |
| 15° elevation mask | **6.83 m** |
| Elevation weighting | 12.36 m |
| Signal-strength weighting | 12.02 m |
| Single exclusion | 8.00 m |

### Key observations

- The 15° elevation mask improved the consistency of retained measurements.
- Elevation weighting reduced the 95th-percentile consecutive height change from approximately **24 m to 17 m**.
- Single exclusion successfully identified several suspicious measurements.
- All seven methods successfully converged at the same 3,258 epochs.

However, the 15° mask also produced a more extreme minimum height of approximately **−463 m**, compared with **−349 m** for baseline SPP.

### Why?

Removing unreliable satellites can improve measurement quality while simultaneously weakening satellite geometry.

**Satellite selection requires a balance between measurement quality and geometric distribution.**

---

## Slide 14 — Why Does Our SPP Differ from MRTKLIB?

### Possible sources of positioning discrepancies

| Source | Potential effect |
|---|---|
| Missing Earth rotation correction during signal travel | Systematic horizontal displacement |
| Uncorrected ionospheric delay | Pseudorange bias |
| Uncorrected tropospheric delay | Elevation-dependent range errors |
| Poor satellite geometry | Amplification of measurement errors |
| Multipath and signal obstruction | Sudden positioning deviations |
| Equal measurement weighting | Excessive influence of unreliable measurements |
| GPS L1-only processing | Limited measurement diversity |
| Independent epoch-by-epoch estimation | Greater short-term position fluctuations |

### Particularly important finding

Our mean eastward difference of **32.18 m** warrants further investigation.

The baseline solver directly compares satellite transmission-time coordinates with receiver coordinates without explicitly correcting for Earth's rotation during signal propagation.

This missing correction is a strong candidate for the systematic eastward displacement and should be tested separately to quantify its contribution.

---

## Slide 15 — Final Conclusion

### What did we learn from our SPP implementation?

Our independently implemented GPS Single Point Positioning algorithm successfully reconstructed receiver positions for **99.91% of observation epochs**.

However, our investigation revealed three major positioning challenges:

### 1. Satellite geometry determines positioning sensitivity

Poorly distributed satellites can amplify small measurement errors into extremely large position and height deviations.

### 2. Measurement quality determines solution reliability

Individual unreliable satellite measurements can significantly distort the estimated receiver position, even when satellite geometry is favorable.

### 3. Incomplete correction models can introduce systematic biases

Missing physical corrections and simplified measurement assumptions may explain part of the persistent differences between our implementation and the receiver-generated trajectory.

---

> **Overall conclusion**
>
> Reliable GNSS positioning requires more than a successfully converged least-squares solution. It depends on satellite geometry, measurement quality, appropriate physical corrections and effective outlier detection.
>
> Our experiments demonstrated that both poor satellite geometry and inconsistent pseudorange measurements contribute to abnormal positioning results. The remaining systematic differences highlight the importance of implementing and validating additional correction models.

---

## Slide 16 — Future Improvements

- Implement and evaluate Earth rotation correction during signal propagation.
- Apply ionospheric and tropospheric delay corrections.
- Investigate dual-frequency GPS L1/L2 measurements.
- Develop geometry-aware satellite exclusion strategies.
- Evaluate adaptive measurement weighting.
- Compare each improved trajectory against MRTKLIB using identical timestamps.
- Validate positioning accuracy using an independently surveyed reference point.

**Priority:** Investigate the systematic eastward displacement before introducing more complex filtering methods. This will help distinguish measurement-model errors from random positioning noise.
