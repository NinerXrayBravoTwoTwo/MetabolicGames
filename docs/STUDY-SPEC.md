# Specification: Keto-Mojo data of the Keto-CTA participants, ketone reports and estimated glucose, GKI and M

Author: Jillian England. Status: **draft proposal for review**, January 1, 2027. Nothing in this document has been implemented in the MetabolicGames software yet. The two example reports were produced by separate scripts, described in section 14.

## 1. Summary

**Purpose.** This proposal describes how the Keto-Mojo meter records of the 99 Keto-CTA study participants would be checked and cleaned, how a ketone report would be produced for each participant, and how each participant's glucose, glucose ketone index (GKI) and the proposed metric M could be estimated statistically where glucose was measured only at the ends of the one-year study period.

**Inputs.**
- One Keto-Mojo data export per participant, covering the participant's study period within 2021–2024.
- At least two glucose values per participant, from the ends of the one-year sample period.
- A list of individual exclusions per participant, if any readings are excluded on review.

**Outputs.**
- For each participant, a cleaned data set and a record of every removed reading with its reason.
- For each participant, a ketone report: data coverage, screening summary, ketone statistics and trend, and estimated glucose, GKI and M with intervals.
- A small table per participant that can be joined to the Keto-CTA analysis (section 12).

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
| Anchor | One of the (at least) two glucose readings at the ends of a participant's one-year period, used to adjust estimates. |
| Reference data | Measured pairs from participants or periods with glucose readings throughout, used to fit the relationship between glucose and ketones. |
| Estimate | A value computed by a model rather than measured. Estimates are always labelled and never pooled with measurements. |
| Prediction interval | An interval expected to contain a single new measured value with a stated probability (here 95%), under the assumptions of the fitted model. |
| Study-relative day | The number of days from a participant's first reading in the window (day 0). |

## 3. Scope and assumptions

**In scope.** Screening of the participants' Keto-Mojo data, pairing, per-participant ketone reports, and estimated glucose, GKI and M.

**Out of scope.** The Keto-CTA analysis itself, which is maintained in the separate project [Keto_Cta](https://github.com/NinerXrayBravoTwoTwo/Keto_Cta). Section 12 describes only what this work hands to that project.

**Assumptions, to be confirmed by the study team (section 15):**
1. The participant files are Keto-Mojo CSV exports, version 1.0, in the same format as the export used for the real-data example: two lines beginning with `#` (`# version: 1.0` and `# created_at:`), then a header whose fields are separated by `;`, with every field quoted. The columns include `reading_timestamp` (ISO 8601 with UTC offset), `reading_type` (glucose or ketone), `reading_sample_type`, `reading_value`, `reading_unit` (`mgdl` or `mmoll`), `source` (`device` or `user_entered`), `meter_type`, `serial_number`, `device_id`, `tags`, `notes` (which may contain line breaks), `reading_timezone`, `metadata_key` and `reading_id`. Because notes may span lines, files must be read as quoted records, not line by line.
2. Each participant has ketone readings through the study period, and at least two glucose values from the ends of the one-year period. Whether those glucose values are in the Keto-Mojo export or come from another source is not known.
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

**Which copy to keep.** For shifted copies, the copy with the correct local time depends on the participant's time zone at that time. If the time zone is not known, the choice is an open question (section 15). In the examples, the earlier copy is kept; this is an assumption for the examples, not a decided rule.

**Why these rules.** In the real-data example (section 14), the screening found exact copies shifted by +3 hours in 2022, same-time repeats, manual copies of a device reading, a glucose above 1,000 mg/dL, a ketone of 0, and one listed exclusion. Shifted copies are checked for any whole-hour shift from 1 to 5 hours, so that other time-zone differences would also be found.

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
3. **Ketone statistics.** Geometric mean, arithmetic mean, sample standard deviation, minimum, quartiles and maximum; daily geometric means; a regression of ketone on time over the period, with slope, 95% confidence interval and p-value, and optionally the same on ln(ketone); monthly regressions, with a check that merging them reproduces the regression over the whole period.
4. **Measured pairs**, only where the participant has glucose readings throughout.
5. **Estimated glucose, GKI and M** (section 9), with intervals, clearly labelled as estimates.

An optional cohort summary would give, for each participant, the coverage, counts removed, ketone geometric mean, ketone trend and estimated summaries, plus cohort medians. It is not specified further here.

## 9. Estimating glucose, GKI and M

**The problem.** A participant may have ketone readings throughout the year but glucose only at the ends. GKI and M need both. Any glucose assigned to the other ketone readings is an estimate.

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

**Recommendation (the author's decision).** Use (b) with the log-log reference fit, report (a) and (d) alongside it, and show (c) only as a labelled baseline. Reasons: (b) uses the participant's own glucose values, which (a) ignores; the log scale respects that glucose is positive and matches the logarithmic form of M; and the library provides the log-log fit and its intervals (`CurveFit.Power`, `CurvePredictionInterval`).

**What the examples show.** In both worked examples (section 14), the differences between (a), (b) and (d) are modest, and the 95% prediction intervals are wide, about 2.5 mmol/L (about 45 mg/dL). In the real-data example, the anchored linear fit had a smaller mean absolute error than the anchored log-log fit. One participant's record cannot settle the choice; the validation plan below is meant to.

**Labelling.** Every estimated glucose, GKI or M is labelled "estimated" and given with its interval. Estimates are never mixed with measured values in a regression, mean or count.

## 10. Validation plan

1. **Hide and compare.** For records with glucose throughout, hide all glucose readings except the two nearest the ends of a chosen year, estimate, and compare with the hidden measured glucose: bias, mean absolute error, RMSE, and the coverage and width of the 95% prediction intervals. The real-data example is one such check.
2. **Reference data kept apart.** Fit the reference relationship without the year or participant being predicted.
3. **Leave-one-participant-out**, once several participants with glucose throughout are available: fit the reference on the others and repeat check 1.
4. **Report coverage honestly.** If intervals cover far more or far less than 95% of hidden measurements, the intervals are not calibrated for this use.

## 11. Privacy, identifiers and de-identification

- Raw participant files stay outside the repository. Only specifications, scripts and reports approved for sharing are committed.
- Each participant is identified by the study's participant identifier, held in a mapping kept outside shared reports.
- **Default for participant reports meant for sharing.** Following the approach of the HIPAA Safe Harbor method, 45 CFR 164.514(b)(2), which removes identifiers including all elements of dates except year for dates directly related to an individual, and device identifiers and serial numbers:
  - calendar dates are replaced by study-relative days (day 0 = the participant's first reading in the window); years may be kept;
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
- Each report records the software versions (including LinearRegression.Pvalues), the parameters (pairing window, anchor A, interval level) and the input file's `created_at` value.
- Scripts used for the examples are in [study-examples/scripts](study-examples/scripts/).

## 14. Example reports and verification

- [Synthetic participant report](study-examples/synthetic-participant-report.md): generated data, seed 20270101, labelled "SYNTHETIC EXAMPLE DATA". It includes injected invalid readings and duplicates.
- [Real meter data report](study-examples/real-meter-report.md): "Real meter data from one Keto-CTA participant; identity withheld for a blinded comparison, and disclosed by the author on request." The study team can compare this report with their own analysis of this participant's record, as a blinded check on the method. The author will disclose whose record it is on request.

Verification done for the examples:
- `scripts/verify_examples.py` reparses the inputs, applies the screening rules independently, recomputes descriptive statistics from their definitions and regressions by ordinary least squares, and checks 114 values against the reports. All agreed.
- The monthly ketone regressions, merged with `Regression.Merge`, reproduced the regression over all readings.
- The geometric-mean identity and the M anchors were checked numerically.

Not yet done: the software implementation, automated tests in the repository, and validation on more than one participant. Proposed tests: each screening rule on synthetic data, split-and-merge checks of regressions, pairing cases, and a golden-file test of a report.

**Library.** No statistic needed here is missing from LinearRegression.Pvalues 2.4.1 for the regressions, slope tests and prediction intervals. The library has no mixed-effects model, so the uncertainty of a participant offset estimated from two anchors is not available from it; whether that uncertainty should be included in the intervals is open.

## 15. Questions for the study team

1. Are the participant files Keto-Mojo CSV exports, version 1.0, as assumed in section 3? If not, what is the format?
2. Are the glucose values at the ends of the year in the Keto-Mojo exports, or from another source such as laboratory measurements? What times do they carry?
3. Which glucose readings count as "the ends" of the one-year period: the first and last in the period, or readings taken at study visits?
4. Do any participants have glucose readings throughout their period? They would be valuable reference and validation data.
5. Is each participant's time zone known over the study period, including travel? This decides which copy of a shifted duplicate is kept.
6. How are the Keto-Mojo files linked to the participant identifiers used by Keto_Cta?
7. How should participants with too little data be handled, for example very few ketone readings or only one usable anchor?
8. Which report format is preferred: Markdown, CSV, PDF, or a combination?
9. Are the de-identification rules in section 11 sufficient for reports that will be shared?

## 16. Decisions for the author

1. Choice of estimation approach (section 9 recommends (b), anchored log-log).
2. Rule for keeping one copy of a shifted duplicate when the time zone is known.
3. Whether uncorroborated whole-hour candidates are flagged only, as in the examples.
4. Whether the anchor offset uncertainty should be included in the intervals of (b).

## References

- Meidenbauer, J. J., Mukherjee, P., and Seyfried, T. N. (2015). The glucose ketone index calculator: a simple tool to monitor therapeutic efficacy for metabolic management of brain cancer. *Nutrition & Metabolism*, 12, 12. [doi:10.1186/s12986-015-0009-2](https://doi.org/10.1186/s12986-015-0009-2).
- Pearson, K. (1897). Mathematical contributions to the theory of evolution.—On a form of spurious correlation which may arise when indices are used in the measurement of organs. *Proceedings of the Royal Society of London*, 60, 489–498. [doi:10.1098/rspl.1896.0076](https://doi.org/10.1098/rspl.1896.0076).
- Kutner, M. H., Nachtsheim, C. J., and Neter, J. (2004). *Applied Linear Regression Models*, 4th ed. McGraw-Hill/Irwin. ISBN 0-07-301344-7.
- U.S. Department of Health and Human Services. 45 CFR 164.514, Other requirements relating to uses and disclosures of protected health information. [eCFR](https://www.ecfr.gov/current/title-45/subtitle-A/subchapter-C/part-164/subpart-E/section-164.514).
- LinearRegression.Pvalues: [docs/MATH.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/MATH.md), [docs/API-MAP.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/API-MAP.md).
- MetabolicGames redesign design note: [DESIGN.md](DESIGN.md). Exclusion list format: [data/exclusions.txt](../data/exclusions.txt).
