# Specification: Keto-Mojo data of the Keto-CTA participants, ketone reports and estimated glucose, GKI and M

Author: Jillian England. Status: **draft proposal for review**, January 1, 2027. Nothing in this document has been implemented in the MetabolicGames software yet. The two example reports were produced by separate scripts, described in section 14.

## 1. Summary

**Purpose.** This proposal describes how the Keto-Mojo meter records of the 99 Keto-CTA study participants would be checked and cleaned, how a ketone report would be produced for each participant, and how each participant's glucose, glucose ketone index (GKI) and the proposed metric M could be estimated statistically where glucose was measured only at the ends of the one-year study period.

**Inputs.**
- One Keto-Mojo data export per participant, covering the participant's study period within 2021–2024.
- At least two fasting morning glucose values per participant, from the ends of the one-year sample period.
- A list of individual exclusions per participant, if any readings are excluded on review.

**Outputs.**
- For each participant, a cleaned data set and a record of every removed reading with its reason.
- For each participant, a ketone report: data coverage, screening summary, ketone statistics and trend, and estimated glucose, GKI and M with intervals.
- A small table per participant that can be joined to the Keto-CTA analysis (section 12).

**Study design.** Every participant's study year is exactly one year. Data collection continued into early 2024. Only one participant started on any given day, so a participant's start date identifies that participant. The study readings were always taken fasting in the morning. The study never needs or collects participant location.

**What is asked of the study team.** Section 15 lists the questions that only the study team can answer, such as the format of the participant files, the glucose values available at the ends of the year, and the participant identifiers. Section 16 lists decisions for the author.

## 2. Terms

| Term | Meaning |
|---|---|
| Reading | One row of a Keto-Mojo export: a glucose or a ketone measurement with its timestamp. |
| `reading_id` | The stable identifier of a reading in the Keto-Mojo export. |
| BG, G | Blood glucose. All calculations use mmol/L. |
| BK, K | Blood ketone (β-hydroxybutyrate), in mmol/L. |
| Pair | A ketone reading and a glucose reading taken close together in time (section 6). |
| GKI | Glucose ketone index, the molar ratio G / K, both in mmol/L (Meidenbauer et al. 2015). |
| M | The proposed exploratory metric M = −10·log10(GKI / 4) (section 7). |
| Geometric mean (GM) | For n positive values, the n-th root of their product, equal to exp(mean(ln x)). |
| Anchor | One of the (at least) two fasting morning glucose readings nearest the ends of a participant's one-year period, used to adjust estimates (section 9). |
| Morning | The local time from 00:00 up to, but not including, the configurable parameter `morning_end` (default 10:00). The morning reading of a day is the first retained glucose reading in this interval. |
| Reference data | Measured pairs from participants or periods with glucose readings throughout, used to fit the relationship between glucose and ketones. |
| Estimate | A value computed by a model rather than measured. Estimates are always labelled and never pooled with measurements. |
| Prediction interval | An interval expected to contain a single new measured value with a stated probability (here 95%), under the assumptions of the fitted model. |
| Study-relative day | The number of days from the first day of the participant's study (day 0). |

## 3. Scope and assumptions

**In scope.** Screening of the participants' Keto-Mojo data, pairing, per-participant ketone reports, and estimated glucose, GKI and M.

**Out of scope.** The Keto-CTA analysis itself, which is maintained in the separate project [Keto_Cta](https://github.com/NinerXrayBravoTwoTwo/Keto_Cta). Section 12 describes only what this work hands to that project.

**Study period.** Each participant's study covers exactly one year. The report uses that participant's study year; readings outside it are not part of the participant's study report. In the real-data example, both the start date and the anniversary date one year later are included (days 0 to 365), because the participant took a morning reading on both days.

**Assumptions, to be confirmed by the study team (section 15):**
1. The participant files are Keto-Mojo CSV exports, version 1.0, in the same format as the export used for the real-data example: two lines beginning with `#` (`# version: 1.0` and `# created_at:`), then a header whose fields are separated by `;`, with every field quoted. The columns include `reading_timestamp` (ISO 8601 with UTC offset), `reading_type` (glucose or ketone), `reading_sample_type`, `reading_value`, `reading_unit` (`mgdl` or `mmoll`), `source` (`device` or `user_entered`), `meter_type`, `serial_number`, `device_id`, `tags`, `notes` (which may contain line breaks), `reading_timezone`, `metadata_key` and `reading_id`. Because notes may span lines, files must be read as quoted records, not line by line.
2. Each participant has ketone readings through the study period, and at least two fasting morning glucose values from the ends of the one-year period. Whether those glucose values are in the Keto-Mojo export or come from another source is not known.
3. All participants' data need checking and screening for nonsensical data, including duplicate records.

## 4. Established rules reused

These rules come from the redesign design note [DESIGN.md](DESIGN.md) and from decisions recorded since.

- **Units.** All math uses mmol/L. Glucose in mg/dL is divided by 18.016 once, at input. The divisor follows from the molar mass of glucose, 180.16 g/mol, which Meidenbauer et al. (2015) also use. Glucose already in mmol/L is unchanged.
- **Validity.** Glucose equal to 0 is invalid. Glucose at or above 1,000 mg/dL is invalid (checked in mg/dL before conversion). Ketone exactly 0 is excluded. Individual exclusions are listed by `reading_id` with a reason.
- **No interpolation.** Missing values stay missing. Estimates are labelled as estimates.
- **Statistics.** All regressions, slope tests and intervals come from the LinearRegression.Pvalues library (version 2.4.1). This specification does not define its own regression formulas.

## 5. Screening

Screening is done separately for each participant. The cleaned data are the raw export minus the removals, and every removal is recorded with the `reading_id`, the rule and a reason, so the cleaning can be repeated and checked.

Proposed order:

1. **Validity rules** (section 4).
2. **Listed exclusions.** Each participant has an exclusion file in the form of [data/exclusions.txt](../data/exclusions.txt): a header with the source, the rules and a revision history, then one line per excluded reading with `reading_id` and reason.
3. **Same-time repeats.** Readings of the same type and value within 60 seconds of each other form a group; one is kept. If the group contains a device reading and user-entered readings, the user-entered copies are recorded as manual copies of the device reading. Otherwise the repeats are recorded as same-time repeats. The kept reading is the first device reading, or the earliest reading if there is none.
4. **Shifted copies.** Two readings of the same type and value whose recorded clock times differ by exactly N hours (N = 1 to 5, the differences between US time zones, within 1 second) are a candidate pair. A candidate is treated as a shifted copy only if it is corroborated: the other analyte, within the 10-minute pairing window, also has the same value at the same shift. Uncorroborated candidates are kept and flagged for review, because the same value can recur by chance.
5. **Review flags.** Two readings of the same type at the same recorded time with different values are kept and flagged for review.

**Which copy to keep.** For shifted copies, keep the copy consistent with the participant's known time zone at the time; when unknown, keep the earlier copy (a deterministic choice) and flag it. The duplicate copies carry identical values and differ only in clock time, so the choice of copy affects only the time of day and, near midnight, which day the reading belongs to. The study never needs or collects participant location.

**Why these rules.** In the real-data example (section 14), the screening of the study year found exact copies shifted by +3 hours and manual copies of a device reading. Same-time repeats and invalid or individually excluded readings did not occur in that study year; the synthetic example demonstrates those rules. Shifted copies are checked for any whole-hour shift from 1 to 5 hours, so that other time-zone differences would also be found.

Malformed records, unknown units and unknown reading types are reported, not silently dropped.

## 6. Pairing

- Each ketone is paired with the nearest glucose in time that is not already paired, within 10 minutes. The window is symmetric and inclusive.
- Candidates are ordered by time distance, then ketone time, glucose time and `reading_id`, so the result does not depend on file order.
- A pair takes the **ketone time**, which matches the Keto-Mojo app. Both original timestamps and the gap are kept.
- An unpaired ketone still counts in the ketone statistics. It does not produce a GKI or M.
- Time differences use absolute instants (UTC), so changes of UTC offset do not affect them.
- A calendar day is the date of the recorded clock time. For shared reports, days are study-relative (section 11).

## 7. GKI, the proposed metric M, and summaries

For a pair, with G and K in mmol/L:

$$
\text{GKI} = \frac{G}{K}, \qquad
M = -10\,\log_{10}\!\left(\frac{\text{GKI}}{A}\right), \qquad A = 4
$$

M is proposed as an **exploratory** metric. It is 0 at GKI = A, and it increases by 10·log10(2) ≈ 3.0103 each time GKI halves, so higher M means deeper ketosis. The anchor A = 4 is a convention, not a measured threshold, and is a parameter. Because ketones are recorded in steps of 0.1 mmol/L, M values at low ketones are coarse: at K = 0.1, the next step, 0.2, changes M by about 3.0.

| GKI | 8 | 4 | 2 | 1 | 0.4 |
|---|---:|---:|---:|---:|---:|
| M (A = 4) | −3.0103 | 0 | 3.0103 | 6.0206 | 10.0000 |

**Summaries over a day or a period.** Compute M for each pair and report the mean of those values, with n. The mean of per-pair M equals M computed from the geometric mean of GKI. Report glucose and ketones as geometric means, because

$$
\frac{\mathrm{GM}(G)}{\mathrm{GM}(K)} = \mathrm{GM}\!\left(\frac{G}{K}\right) = \mathrm{GM}(\text{GKI}),
$$

so the reported glucose and ketone summaries give exactly the reported GKI summary. This identity was checked numerically (section 14).

**Ratios.** GKI and M are ratios that share terms with glucose and ketones. A correlation of GKI or M with glucose or with ketones can arise from the shared terms even if glucose and ketones were unrelated (Pearson 1897), and is not presented as independent evidence.

## 8. Per-participant ketone report

Proposed contents, kept lean:

1. **Data coverage.** First and last reading, number of ketone and glucose readings, days with readings out of days in the period, by year.
2. **Screening summary.** Counts removed by each rule, the list of removed readings with reasons, and readings flagged for review.
3. **Ketone statistics.** Geometric mean, arithmetic mean, sample standard deviation, minimum, quartiles and maximum; daily geometric means; a regression of ketone on time over the period, with slope, 95% confidence interval and p-value, and optionally the same on ln(ketone); numbered weekly regressions, with a check that merging them reproduces the regression over the whole period; and quarter regressions (section 8.1).
4. **Measured pairs**, only where the participant has glucose readings throughout.
5. **Estimated glucose, GKI and M** (section 9), with intervals, clearly labelled as estimates.


### 8.1 Bins: numbered weeks and quarters

The base unit is the numbered week. Week w covers the half-open interval of absolute study days [7(w − 1), 7w), counted from day 0 at 00:00. Weeks are numbered from 1. A study year that includes both the start date and the anniversary date spans days 0 through 365, so the last week is week 53 and is shorter than seven days; it ends at the end of the study span.

A quarter is one quarter of the participant's total study span, so the quarter length is the span divided by 4 and the edges are fractional days, not midnights. This matches the current app. For a study year that includes both end dates, the span used here is 366 days, from the start of day 0 to the end of day 365. Each quarter is then 91.5 days, and the edges are 0, 91.5, 183, 274.5 and 366. Intervals are half-open, except that the last quarter includes its end. If a participant's span is defined differently, the edges move with it; the definition of the span is listed as a decision for the author (section 16).

The x value of every weekly, quarter and whole-period regression is the absolute study day, including the recorded clock time. Because x is not reset at the start of a bin, the regression sums are additive: merging the weekly regressions with `Regression.Merge` reproduces the regression fitted directly to all readings. A quarter edge can fall inside a week, so a quarter regression is fitted from the readings that fall in that quarter, not by merging whole weeks. The quarter regressions are themselves additive and can be merged to the same direct fit.

The earlier example used 30-day study periods. Those are replaced by the numbered weeks and the quarters above.

An optional cohort summary would give, for each participant, the coverage, counts removed, ketone geometric mean, ketone trend and estimated summaries, plus cohort medians. It is not specified further here.


### 8.2 Time of day

Soto-Mota, Boëthius, Deloudi, Fante, Spritzler and Greenow (2026) analysed 11,858,248 capillary blood β-hydroxybutyrate (BHB) readings from 140,024 users of Keto-Mojo meters. They fitted a single-component cosinor,

Y = M + β1 cos(2πt/24) + β2 sin(2πt/24) + ε,

where t is local clock time in hours, M is the mesor, the amplitude is √(β1² + β2²), and the acrophase is the clock time of the fitted maximum, arctan(−β2/β1). The population fit gave a mesor of 1.15 mmol/L, an amplitude of 0.085 mmol/L (7.42% of the mesor) and an acrophase at 19:15 local time (p < 0.001). Hour by hour, the mean was lowest at 09:00 (1.06 mmol/L) and highest at 17:00 (1.23 mmol/L). A linear mixed-effects model with a random intercept for user, comparing morning (06:00 to 09:00) with evening (18:00 to 21:00) within users, found evening BHB 15.14% higher than morning (1.23 vs 1.06 mmol/L, p < 2e-16; 4,191,472 readings, 131,345 users). On concurrent BHB and glucose readings, the fitted BHB acrophase was 18:24 and the fitted glucose acrophase was 04:25, so the two analytes had opposing 24-hour profiles; the glucose amplitude was 2.8 mg/dL, and evening glucose was 3.5 mg/dL (3.5%) lower than morning glucose. Each reading was expressed in the user's own local clock time. The authors conclude that morning-only measurement samples the lowest point of the cycle and underestimates the daily average by approximately 15%, and that clock time should be recorded and standardized. They note that the pattern combines endogenous timing and daily behaviour, and that it should not be extrapolated to the general population or to insulin-deficient diabetes. The circadian analysis restricted BHB to 0.3–8.0 mmol/L.

**Why this matters here.** The study's glucose anchors are fasting morning readings (section 9). Those readings fall near the low point of the ketone cycle and, on the paper's concurrent analysis, near the high point of the glucose cycle. A ketone summary, or a glucose, GKI or M estimate, that mixes morning anchors with readings taken later in the day therefore mixes different points of the daily cycle. The bias is in the comparison of times of day, not only in the level.

**Design consequences.**

1. **Record clock time.** Every retained reading keeps its recorded local clock time. The report already keeps times of day (section 11). Clock time is the recorded local time on the reading, not a converted UTC time. The study does not collect participant location, and a UTC offset is omitted from shared reports, so the recorded clock is the time used.
2. **Compare like with like.** Where a comparison depends on level, compare readings taken at like times of day. The anchors are morning readings, so an estimate anchored on them is most directly comparable with other morning readings. The validation plan already scores hidden morning readings separately (section 10). The paper's windows, morning 06:00 to 09:00 and evening 18:00 to 21:00, are the proposed windows for a descriptive morning-versus-evening comparison. The paper does not state whether the ends of those windows are included; the example includes both ends, and that choice is listed for the author.
3. **Adjusting for time of day.** An adjustment would model the daily cycle, for example by the cosinor above, which is a regression of the reading on the cosine and sine of clock time, or by including clock time in a comparison. LinearRegression.Pvalues 2.4.1 does not provide multiple regression or a cosinor (section 14). No such adjustment is computed in this specification or in the examples. On 2027-01-01, at the author's request, the LinearRegression.Pvalues maintainer was asked for multiple regression and a cosinor fit. The maintainer's design note is on the library's main branch, but the capability is not implemented yet (section 14). Until it is released, time-of-day comparisons stay descriptive.

**Descriptive example.** On the real participant's study year, using kept readings and the paper's windows with both ends included, the morning and evening readings were:

| Analyte | Window | n | Arithmetic mean | Geometric mean | Sample SD |
|---|---|---:|---:|---:|---:|
| Ketone (mmol/L) | morning 06:00–09:00 | 236 | 1.221 | 1.020 | 0.714 |
| Ketone (mmol/L) | evening 18:00–21:00 | 95 | 1.852 | 1.493 | 1.150 |
| Glucose (mmol/L) | morning 06:00–09:00 | 242 | 4.934 | 4.874 | 0.825 |
| Glucose (mmol/L) | evening 18:00–21:00 | 93 | 4.601 | 4.553 | 0.662 |

The evening ketone arithmetic mean was 0.630 mmol/L higher than the morning mean, a ratio of 1.516 (+51.6%). The evening glucose arithmetic mean was 0.333 mmol/L lower than the morning mean, a ratio of 0.933 (−6.7%). These are descriptive summaries of one participant. They are not a mixed-effects contrast, and no test of the difference is reported. The arithmetic means and sample standard deviations are from LinearRegression.Pvalues. The same table is in the real-data example.

## 9. Estimating glucose, GKI and M

**The problem.** A participant may have ketone readings throughout the year but glucose only at the ends. GKI and M need both. Any glucose assigned to the other ketone readings is an estimate.

**Selecting the anchors.** The study readings were always taken fasting in the morning. Those anchors are morning readings, near the low point of the daily ketone cycle described in section 8.2, so an estimate anchored on them is tied to morning clock time. The anchors are therefore the fasting morning glucose readings nearest each end of the participant's study year, after screening. Morning is defined by the parameter `morning_end`, with a proposed default of 10:00 local time: the morning reading of a day is the day's first retained glucose reading from 00:00 up to, but not including, `morning_end`. Fasting status follows from the study protocol. The first day of the study with such a reading gives the start anchor, and the last day gives the end anchor. If the day's morning glucose reading cannot be paired with a ketone and the estimator requires a pair, the next eligible day toward the middle of the year is used.

**Candidates.**

| Approach | Assumption | What it can justify | Uncertainty |
|---|---|---|---|
| (a) Pooled reference fit of glucose on ketone, linear (G = a + b·K) or log-log (ln G = a + b·ln K) | The relationship between glucose and ketones in the reference data also holds for this participant | A glucose estimate for each ketone, if the reference relationship transfers | Library prediction interval for a new glucose at that ketone |
| (b) Anchored fit: (a), shifted so that it agrees on average with the participant's anchor glucose values | As (a), plus the anchors represent the participant's glucose level | As (a), adjusted to the participant's own glucose level | As (a), shifted; the uncertainty of the shift itself is not included |
| (d) Constant: the geometric mean of the anchor glucose values for every ketone | Glucose does not vary with ketones or time within the year | A single glucose level for the participant | None from the model; the spread between anchors can be shown |
| (c) Baseline only: a straight line in time between the anchors | Glucose changes linearly in time | Nothing beyond interpolation, which the design rejects; shown only for comparison | None |

**Details of (b).** On the log scale, the shift is δ = mean over the anchors of [ln(measured G) − ln(fitted G)], and the fitted glucose is multiplied by exp(δ). On the linear scale, the shift is an additive offset. With two anchors, at most an offset can be estimated for the participant; an offset and a slope together would fit the two anchors exactly and leave nothing to check. Two anchors cannot validate the reference slope for that participant. If the anchors' residuals differ greatly, the offset is poorly determined, and the difference is reported.

**Anchors and ketones.** An anchor can be used for (b) only if it can be paired with a ketone. If an anchor glucose has no ketone within the pairing window, it can still be used for (d).

**Derived estimates.** For each ketone with an estimated glucose Ĝ: estimated GKI = Ĝ / K, and estimated M = −10·log10((Ĝ / K) / A). The prediction interval for Ĝ is transformed in the same way; because M decreases as G increases, the interval bounds are reversed for M. Period summaries of estimates use the rules of section 7 and are labelled as estimates.

**Choice of approach (the author's decision).** An earlier draft recommended (b) with the log-log reference fit, with (a) and (d) reported alongside it and (c) shown only as a labelled baseline. The reasons were that (b) uses the participant's own glucose values, which (a) ignores; the log scale respects that glucose is positive and matches the logarithmic form of M; and the library provides the log-log fit and its intervals (`CurveFit.Power`, `CurvePredictionInterval`). The validation on the real participant's study year weakens that recommendation. No approach is selected here; the author decides.

**What the examples show.** In the real-data example (section 14), the previous validation on another year and the current validation on the participant's study year both gave the anchored linear fit the smallest mean absolute error. On the study year, the two anchors were 56 and 102 mg/dL, and the anchored log-log fit had a larger mean absolute error than the pooled log-log fit. For the 718 hidden paired glucose readings:

| Estimator | Mean absolute error (mmol/L) | 95% interval coverage | Mean interval width (mmol/L) |
|---|---:|---:|---:|
| (b) Anchored log-log | 0.554 | 91.5% | 2.235 |
| (b) Anchored linear | 0.505 | 95.5% | 2.629 |
| (a) Pooled log-log | 0.519 | 93.7% | 2.513 |
| (a) Pooled linear | 0.557 | 97.2% | 2.629 |
| (d) Constant | 0.720 | no interval | — |
| (c) Straight line in time | 0.695 | no interval | — |

The linear fits covered more of the hidden readings, with wider intervals. One participant's record cannot settle the choice; the validation plan below is meant to.

**Labelling.** Every estimated glucose, GKI or M is labelled "estimated" and given with its interval. Estimates are never mixed with measured values in a regression, mean or count.

## 10. Validation plan

1. **Hide and compare.** For records with glucose throughout, hide all glucose readings except the two fasting morning anchors nearest the ends of the study year (section 9), estimate, and compare with the hidden measured glucose: bias, mean absolute error, RMSE, and the coverage and width of the 95% prediction intervals. Score all hidden paired readings, and also the hidden morning readings separately, because the study readings were taken in the morning. Where clock time is available, also compare hidden readings in the paper's morning window with hidden readings at other times, so that a time-of-day difference is not counted as an estimation error (section 8.2). The real-data example is one such check.
2. **Reference data kept apart.** Fit the reference relationship without the year or participant being predicted.
3. **Leave-one-participant-out**, once several participants with glucose throughout are available: fit the reference on the others and repeat check 1.
4. **Report coverage honestly.** If intervals cover far more or far less than 95% of hidden measurements, the intervals are not calibrated for this use.

## 11. Privacy, identifiers and de-identification

- The study never needs or collects participant location.
- Raw participant files stay outside the repository. Only specifications, scripts and reports approved for sharing are committed.
- Each participant is identified by the study's participant identifier, held in a mapping kept outside shared reports.
- **Default for participant reports meant for sharing.** Following the approach of the HIPAA Safe Harbor method, 45 CFR 164.514(b)(2), which removes identifiers including all elements of dates except year for dates directly related to an individual, and device identifiers and serial numbers:
  - calendar dates are replaced by study-relative days (day 0 = the first day of the participant's study). Only one participant started on any given day, so a start date identifies a participant; this is a further reason to use study-relative days. Calendar years are omitted from the real-data example, and its periods are counted from day 0, because calendar-month boundaries together with years would help reveal the start date;
  - times of day are kept, because pairing and the duplicate checks need them;
  - UTC offsets are omitted, because the dates of daylight-saving changes of offset, together with the year, would reveal calendar dates;
  - `reading_id`s are replaced by labels assigned within the report;
  - names, locations, notes, tags, meter serial numbers, device identifiers and time-zone names are omitted.
- Whether these rules are sufficient for a given release is for the study team to decide.

## 12. Interface to Keto-CTA

The Keto_Cta project notes that a separate project for ketone and glucose analysis will be customized for the Keto-CTA dataset when it becomes available. This specification covers that ketone and glucose processing. It proposes to hand to Keto_Cta, for each participant:

| Field | Content |
|---|---|
| Participant identifier | The study identifier used by Keto_Cta |
| Coverage | First and last study-relative day, ketone and glucose counts, days with readings |
| Screening | Counts removed by rule |
| Ketones | Geometric mean, trend slope and p-value, n |
| Estimated glucose, GKI, M | Period summaries with intervals, labelled as estimates, with the method used |
| Measured GKI, M | Only where measured pairs exist throughout |

Keto_Cta identifies subjects by the 1-based data-row number of its source dataset, which has no unique key. How the Keto-Mojo files are linked to those subjects is a question for the study team. How Keto_Cta uses these fields is not specified here.

## 13. Reproducibility

- The cleaned data are the raw export minus the recorded removals.
- The pipeline is deterministic: the same inputs, exclusion files and software versions give the same outputs.
- Each report records the software versions (including LinearRegression.Pvalues), the parameters (pairing window, `morning_end`, anchor A, interval level) and the input file's `created_at` value.
- Scripts used for the examples are in [study-examples/scripts](study-examples/scripts/).

## 14. Example reports and verification

- [Synthetic participant report](study-examples/synthetic-participant-report.md): generated data, seed 20270101, labelled "SYNTHETIC EXAMPLE DATA". It includes injected invalid readings and duplicates.
- [Real meter data report](study-examples/real-meter-report.md): "Real meter data from one Keto-CTA participant; identity withheld for a blinded comparison, and disclosed by the author on request." The study team can compare this report with their own analysis of this participant's record, as a blinded check on the method. The author will disclose whose record it is on request.

Verification done for the examples:
- `scripts/verify_examples.py` reparses the inputs, applies the screening rules independently, recomputes descriptive statistics from their definitions and regressions by ordinary least squares, and checks 357 values against the reports. All agreed.
- The numbered weekly ketone regressions, and separately the four quarter regressions, merged with `Regression.Merge` through the library helper, reproduced the regression fitted directly to all ketone readings. The verifier repeats that split-and-merge check.
- The morning and evening descriptive table was recomputed from the kept readings.
- The geometric-mean identity and the M anchors were checked numerically.

Not yet done: the software implementation, automated tests in the repository, and validation on more than one participant. Proposed tests: each screening rule on synthetic data, split-and-merge checks of regressions, pairing cases, and a golden-file test of a report.

**Library.** LinearRegression.Pvalues 2.4.1 (source tag v2.4.1) fits ordinary least squares on one predictor, y = a + b·x, including the curve transforms (linear, exponential, power/log-log and logarithmic), prediction and mean-response intervals, `Regression.Merge`, slope comparisons, and stacked regressions. `StackedRegression` fits a separate simple regression at each level; it is not a regression on several predictors. The source at that tag has no multiple-regression type and no cosinor, and no method that fits y on the cosine and sine of clock time. The regressions, slope tests, prediction intervals and merges used in this specification are available. The library has no mixed-effects model, so the uncertainty of a participant offset estimated from two anchors is not available from it; whether that uncertainty should be included in the intervals is open.

On 2027-01-01, at the author's request, the LinearRegression.Pvalues maintainer was asked for multiple regression and a cosinor fit, so that time of day could be adjusted for as in section 8.2. Its design note, [docs/design-multiple-regression-cosinor.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/design-multiple-regression-cosinor.md), is merged on the library's main branch. It proposes a general `MultipleRegression` with mergeable sums (n, XᵀX, Xᵀy, yᵀy) and a `Cosinor` built on it, reporting the mesor, amplitude and acrophase with delta-method standard errors for the amplitude and acrophase, and a zero-amplitude F test. Merging participants gives a pooled fixed-effects fit, not a mixed model. It is not implemented yet. Until it is released, time-of-day comparisons in this specification stay descriptive.

## 15. Questions for the study team

1. Are the participant files Keto-Mojo CSV exports, version 1.0, as assumed in section 3? If not, what is the format?
2. Are the glucose values at the ends of the year in the Keto-Mojo exports, or from another source such as laboratory measurements? What times do they carry?
3. Do any participants have glucose readings throughout their period? They would be valuable reference and validation data.
4. How are the Keto-Mojo files linked to the participant identifiers used by Keto_Cta?
5. How should participants with too little data be handled, for example very few ketone readings or only one usable anchor?
6. Which report format is preferred: Markdown, CSV, PDF, or a combination?
7. Are the de-identification rules in section 11 sufficient for reports that will be shared?
8. Do the participant exports carry the recorded local clock time of each reading, so that morning and evening windows can be applied as in section 8.2?
9. Were ketone readings, as well as the glucose anchors, taken only fasting in the morning, or also at other times of day?

## 16. Decisions for the author

1. Choice of estimation approach (sections 9 and 14 leave the choice open).
2. Whether the proposed default for `morning_end`, 10:00 local time, is suitable.
3. Whether uncorroborated whole-hour candidates are flagged only, as in the examples.
4. Whether the anchor offset uncertainty should be included in the intervals of (b).
5. The span used to form quarters. The example divides 366 days, from the start of day 0 to the end of day 365, into four quarters of 91.5 days. Another definition, such as the 365 elapsed days from the start date to the anniversary, would move the fractional edges.
6. Whether the morning (06:00 to 09:00) and evening (18:00 to 21:00) windows include both ends. The example includes both ends; the paper does not state the boundary rule.
7. Once implemented, whether the pooled fixed-effects cosinor proposed in the LinearRegression.Pvalues design note (section 14) is acceptable in place of the paper's mixed-effects model, or whether participants should be fitted separately.

## References

- Meidenbauer, J. J., Mukherjee, P., and Seyfried, T. N. (2015). The glucose ketone index calculator: a simple tool to monitor therapeutic efficacy for metabolic management of brain cancer. *Nutrition & Metabolism*, 12, 12. [doi:10.1186/s12986-015-0009-2](https://doi.org/10.1186/s12986-015-0009-2).
- Pearson, K. (1897). Mathematical contributions to the theory of evolution.—On a form of spurious correlation which may arise when indices are used in the measurement of organs. *Proceedings of the Royal Society of London*, 60, 489–498. [doi:10.1098/rspl.1896.0076](https://doi.org/10.1098/rspl.1896.0076).
- Kutner, M. H., Nachtsheim, C. J., and Neter, J. (2004). *Applied Linear Regression Models*, 4th ed. McGraw-Hill/Irwin. ISBN 0-07-301344-7.
- U.S. Department of Health and Human Services. 45 CFR 164.514, Other requirements relating to uses and disclosures of protected health information. [eCFR](https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-C/part-164/subpart-E/section-164.514).
- Soto-Mota, A., Boëthius, S., Deloudi, S., Fante, C., Spritzler, F., and Greenow, D. (2026). Morning trough, evening peak: 11.8 million measurements reveal a circadian rhythm of blood β-hydroxybutyrate and its inverse coupling with glucose. *Nutrition & Metabolism*. Article in Press. Received 13 April 2026; accepted 4 November 2026. [doi:10.1186/s12986-026-01245-7](https://doi.org/10.1186/s12986-026-01245-7).
- LinearRegression.Pvalues: [docs/MATH.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/MATH.md), [docs/API-MAP.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/API-MAP.md).
- MetabolicGames redesign design note: [DESIGN.md](DESIGN.md). Exclusion list format: [data/exclusions.txt](../data/exclusions.txt).
