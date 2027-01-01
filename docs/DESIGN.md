# MetabolicGames redesign: design note

Status: **draft for Jill's approval**, December 31, 2026. No implementation should start until the math and data rules below are approved. Items marked **Decided** were decided by Jill on December 31, 2026. Items marked **Proposed** need approval. **Open (Qn)** refers to the list of open questions in section 12.

## 1. Goal and architecture

**Decided.** The software is meant to be used by many people, possibly as a phone app later. A platform-neutral .NET 10 core library parses, validates, pairs and buckets readings and computes regressions and metrics. A console app uses the core now. All readings enter through one input-source interface, so that Keto-Mojo's live download can be added later; that download has not been researched.

Flow: input source → parse → convert units → validate and exclude → pair glucose with ketones → bucket each separate series and the paired metrics → compute coarser scales by merging → write reports.

All regressions and statistics come from **LinearRegression.Pvalues** (currently 2.4.1). The core defines derived quantities such as GKI and M for individual pairs, but does not implement its own regression, variance or interval formulas. Formulas below are specifications and are checked against the library.

## 2. Input, units and time

**Decided.** The first input is the Keto-Mojo CSV export, version 1.0 (`# version: 1.0`, followed by a `# created_at:` line and the header). Fields are delimited by `;` and quoted. A note can contain line breaks, so the file must be parsed as quoted records, not as physical lines. The 2022 parser format is dropped. Tags and notes are not used in any math.

Each reading has:
- `reading_id`, a stable identifier;
- `reading_timestamp`, ISO 8601 with a UTC offset;
- `reading_type` (glucose or ketone), `reading_value` and `reading_unit`;
- source and device information.

Time differences use absolute instants (UTC), so a change of UTC offset, including daylight saving, does not change the difference between two readings. Time $t$ is measured in days from one fixed origin shared by all regressions. How to define a calendar day is **Open (Q1)**.

**Decided: units.** All math uses mmol/L. Glucose in mg/dL is converted once, at input:

$$
G_{\text{mmol/L}} = \frac{G_{\text{mg/dL}}}{18.016}
$$

where 180.16 g/mol is the molar mass of glucose: mg/dL multiplied by 10 gives mg/L, and mg/L divided by 180.16 gives mmol/L, hence the divisor 18.016. A glucose value already in mmol/L is unchanged. Ketones are in mmol/L. There is one conversion constant, and every source passes through the same conversion.

Effect of the old divisor 18: let $c = 18.016/18 \approx 1.000889$. Then $G_{18} = c\,G_{18.016}$.
- The slope of glucose against time, and any other slope with glucose as the response, is multiplied by $c$.
- The slope of another variable regressed on glucose is divided by $c$.
- In both cases $r$, $R^2$, $t$ and the p-value are unchanged, because a positive constant rescaling of either axis rescales the corresponding standard error by the same factor as the slope.
- GKI using 18 is multiplied by $c$, and M changes by the same additive amount for every pair, $-10\log_{10} c \approx -0.00386$.

The real risk is mixing the two factors or converting different sources differently.

## 3. Validity and exclusions

**Decided.**
- Glucose equal to 0 is invalid (treated as NaN).
- Glucose at or above 1,000 mg/dL is invalid. For a reading already in mmol/L, the equivalent limit is $G \ge 1000/18.016 \approx 55.506$ mmol/L. Check mg/dL input against 1,000 mg/dL before conversion.
- Ketone exactly 0 is excluded.
- `data/exclusions.txt` lists individual exclusions keyed on `reading_id`. The parser skips lines starting with `#`. The file format and its revision history are described in the file header.

**Proposed:**
- An invalid or excluded reading is never added to a regression, because one NaN makes the whole library regression NaN. It is counted under a stated reason.
- Exclusions and validity checks happen before pairing, so an invalid glucose cannot take the place of a valid one.
- The 2022 filters (CGM below 35 mg/dL; blood glucose below 35 or at or above 220 mg/dL) are removed (**Q13**).
- Unparseable values, unknown units, negative values and unsupported reading types are reported and not silently dropped (**Q2**).

## 4. Sources

**Decided.** Meter blood glucose and future CGM glucose are separate series. They are never merged automatically. Jill currently has no CGM data.

A future optional calibration check regresses CGM on meter glucose for each sensor, using matched readings: $\widehat{\text{CGM}} = a + b\,\text{BG}$. The ideal result is $b = 1$ and $a = 0$. Matching rules and how to judge departures from the ideal will be specified when CGM support is added.

The export also distinguishes device readings from user-entered readings (**Q3**).

## 5. Pairing

**Decided.** Each ketone is paired with the nearest glucose within a time window $W$. Pairing is exclusive: each glucose and each ketone belongs to at most one pair. Pairing uses only meter blood glucose.

Data from Jill's export:
- 4,208 ketones; 4,052 have a glucose within 60 s; 3,982 exclusive pairs at 60 s.
- 1,470 of those pairs are exactly 60 s apart, and 27 ketones are 61 s from a glucose.

**Open (Q4):** $W$, 60 s or about 120 s. **Proposed:** the window is symmetric and inclusive, $|t_K - t_G| \le W$.

**Proposed algorithm**, based on the earlier 60 s analysis, with a tie-break that makes it deterministic:
1. List all candidate pairs with distance at most $W$.
2. Order them by distance, smallest first. Break ties by earlier ketone time, then earlier glucose time, then `reading_id`, so the result does not depend on file order (**Q5**).
3. Take each candidate whose ketone and glucose are both still unused.

This greedy rule does not always give the largest possible number of pairs. A maximum matching could pair more readings in rare conflict cases (**Q5**).

An unpaired ketone or glucose still counts in its own time series. It does not produce a GKI or M value.

**Pair time (proposed):** $t_K$, the ketone's timestamp, places the pair in a bucket and in time regressions (**Q6**).

**Duplicates.** Jill's export contains 93 exact repeat pairs within 10 s, 92 of them in 2025. Whether to de-duplicate them is **Open (Q7)**. De-duplication, if chosen, happens before pairing. Until then, the import reports how many such repeats it found.

## 6. Time buckets, no interpolation

**Decided.** There is no interpolation. The old neighbour-merge interpolation is removed ([issue #4](https://github.com/NinerXrayBravoTwoTwo/MetabolicGames/issues/4)). An empty bucket is reported as missing.

**Proposed.** Buckets are half-open intervals $[t_0 + k\,h,\; t_0 + (k+1)\,h)$, so each reading falls into exactly one bucket. Time is counted in elapsed days. Every series gets every bucket between the first and last reading, including empty ones.

| Readings in a bucket | Report |
|---|---|
| 0 | missing; no mean, no regression |
| 1 | N = 1, the value and its mean; sample variance and regression undefined |
| 2 | mean and sample variance defined; if the two times differ, the line passes through both points, but slope tests and intervals are undefined |
| 3 or more | all values, if the times and values allow it |

The library returns NaN for p-values, standard errors and intervals when $n < 3$, when any value is non-finite, or when all $x$ are equal ([MATH.md, Invalid results](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/MATH.md)). Reports print those as undefined, not as zero.

**Proposed axis convention:** $x = t$ in days and $y$ = the measured quantity, so the slope is change per day. The 2022 code used the opposite axes. Bucket lengths and alignment are **Open (Q8)**. Coarser scales merge exactly only if the coarser buckets are unions of finer ones.

Series kept separately: meter glucose, ketones, and, for paired readings, GKI and M; CGM later.

## 7. Regressions and the additive property

For $N$ points $(x_i, y_i)$, keep the six sums $N$, $\Sigma x$, $\Sigma y$, $\Sigma x^2$, $\Sigma y^2$, $\Sigma xy$. If a data set is split into disjoint subsets $A$ and $B$, every one of these sums over the whole set equals the sum over $A$ plus the sum over $B$, because each point contributes its term once. The library's `rC = rA.Merge(rB)` is an instance method that returns a new object and leaves both inputs unchanged. Minimum and maximum combine by taking the smaller minimum and larger maximum. The subsets must be disjoint, and they must have the same axes, units, time origin and transform.

The fit $y = a + b x$ follows from these sums:

$$
S_{xx} = \sum x^2 - \frac{(\sum x)^2}{N},\qquad
S_{yy} = \sum y^2 - \frac{(\sum y)^2}{N},\qquad
S_{xy} = \sum xy - \frac{(\sum x)(\sum y)}{N}
$$

$$
b = \frac{S_{xy}}{S_{xx}},\qquad
a = \bar y - b\,\bar x,\qquad
r = \frac{S_{xy}}{\sqrt{S_{xx} S_{yy}}},\qquad
R^2 = r^2
$$

and $\bar x = \Sigma x/N$, $\bar y = \Sigma y/N$. $b$ is undefined when $S_{xx}=0$; $r$ is undefined when $S_{xx}=0$ or $S_{yy}=0$. The slopes, intercepts and correlations of individual buckets are not sufficient to recover the combined fit. Only the six sums add, and the fit is recomputed from the combined sums.

The library stores centred moments with Welford's update and combines them with the pairwise method of Chan, Golub and LeVeque (1979), as cited by the library, which is algebraically equivalent and more accurate:

$$
S_{xy}(A\cup B) = S_{xy}(A) + S_{xy}(B) + \frac{N_A N_B}{N_A+N_B}(\bar x_B-\bar x_A)(\bar y_B-\bar y_A)
$$

and likewise for $S_{xx}$ and $S_{yy}$. Source: [library MATH.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/MATH.md). For the general method, see [Kutner, Nachtsheim and Neter 2004](#references), section TBD (Jill to confirm).

**Numeric check.** Take $(x, y)$ = (1, 90), (2, 100), (3, 95), (4, 110), (5, 105), (7, 120). Split into A = first 2, B = next 1 (a single point), C = last 3.

| | $N$ | $\Sigma x$ | $\Sigma y$ | $\Sigma x^2$ | $\Sigma y^2$ | $\Sigma xy$ |
|---|---:|---:|---:|---:|---:|---:|
| A | 2 | 3 | 190 | 5 | 18100 | 290 |
| B | 1 | 3 | 95 | 9 | 9025 | 285 |
| C | 3 | 16 | 335 | 90 | 37525 | 1805 |
| Whole | 6 | 22 | 620 | 104 | 64650 | 2380 |

Whole: $S_{xx} = 104 - 484/6 = 70/3$, $S_{yy} = 64650 - 620^2/6 = 1750/3$, $S_{xy} = 2380 - 22\cdot620/6 = 320/3$. So $b = 32/7 \approx 4.571429$, $a = 620/6 - (32/7)(22/6) \approx 86.571429$, and $r = 320/\sqrt{70\cdot1750} = 320/350 \approx 0.914286$. A small program outside this repository, using LinearRegression.Pvalues 2.4.1, gave the same six sums, slope, intercept and $r$ for `A.Merge(B).Merge(C)` and for one regression over all six points. Direct evaluation of the sums confirmed them. Merging with an empty regression also left the result unchanged.

### Variance definition (open)

**Open (Q9).** Candidates:
- sample variance $S_{yy}/(N-1)$, the library's default `VarianceY` and `StdDevY`;
- population variance $S_{yy}/N$, the 2022 `Qx2`, available as the library's `...Population` members;
- the 2022 `Qx` code, which computed $\sqrt{S_{xx}}/(N-1)$, although its documentation described a standard deviation.

**Recommendation: sample variance and sample standard deviation ($N-1$)**, labelled with that definition. Readings are samples of a person's glucose and ketones, the library and spreadsheet functions default to it, and the rest of the library's inference uses sample-based divisors. The 2022 `Qx` should not be retained.

Duplicate data shows the difference. Doubling a data set leaves the population variance unchanged. The sample variance changes by $2(N-1)/(2N-1)$, because the numerator doubles and the denominator goes from $N-1$ to $2N-1$.

## 8. Estimating ketones from glucose

**Decided model.** Fit ketone against glucose over valid measured pairs:

$$
\hat K = a + b\,G
$$

Jill's ketones tend to fall when glucose rises ($b < 0$). A constant-GKI model is rejected: keeping $G/K$ constant would give $K = G/\text{GKI}$, which makes ketones rise with glucose. A linear fit does not force $b < 0$; the report gives the fitted sign, slope confidence interval and p-value.

**Intervals, checked in LinearRegression.Pvalues 2.4.1.** Both required intervals exist.

| Quantity | Member |
|---|---|
| Estimate $\hat K$ | `Regression.PredictY(x)` |
| Confidence interval for the mean ketone at a given glucose | `RegressionPvalue.MeanResponseInterval(x, level)` |
| Prediction interval for one individual ketone reading | `RegressionPvalue.PredictionInterval(x, level)` |
| Slope confidence interval, slope p-value | `ConfidenceInterval(level)`, `PValue` |

The mean-response interval is $\hat y \pm t_{1-\alpha/2,\,N-2}\,s\sqrt{1/N + (x-\bar x)^2/S_{xx}}$. The prediction interval adds 1 under the square root. Here $s^2 = \text{RSS}/(N-2)$. These are stated in [MATH.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/MATH.md); textbook section TBD (Jill to confirm). **Proposed:** use 95% for both. The individual prediction interval is the relevant one when estimating a single ketone.

**Decided:** every estimated value is flagged as estimated and never mixed with measured values in a regression, mean or count. Any GKI or M derived from an estimated ketone is also flagged.

**Proposed handling** (**Q10**): flag estimates for glucose outside the range of glucose values used in the fit. If a fitted $\hat K \le 0$, report the estimate as unavailable rather than clipping it silently. Report interval bounds as the library returns them, and mark any bound at or below zero.

**Validation (decided):** examine residuals when predicting later ketone readings on the same day. Residual $e_j = K_j - \hat K_j$. **Proposed:** fit only on data earlier than the reading being predicted, so the predicted reading does not influence its own fit, and summarize the residuals with the library. The exact split is **Open (Q11)**.

**Drift (optional):** keep a separate ketone-on-glucose regression per time window. If a single relationship holds over several windows, merge them with `Merge`. If the relationship changes over time, use the fit for the relevant window. `SlopeComparisons` can compare slopes between windows.

**Log-log variant (optional):** `CurveFit.Power` fits $\ln K = a' + b\,\ln G$, that is $K = e^{a'} G^{b}$, with the library's `CurveMeanResponseInterval` and `CurvePredictionInterval`. Valid glucose and ketones are positive, so the logarithms exist. $R^2$ on the log scale is not comparable with $R^2$ on the original scale; the library's `FitLikelihood` compares fits on the original-units likelihood. The constant-GKI model is the special case $b = 1$.

## 9. GKI and the experimental metric M

For each valid pair, in mmol/L, $\text{GKI} = G/K$ (Meidenbauer et al. 2015).

**Jill's leading candidate, still experimental** ("not decided mathematically yet"):

$$
M = -10\,\log_{10}\!\left(\frac{\text{GKI}}{4}\right)
= 10\left(\log_{10} 4 + \log_{10} K - \log_{10} G\right)
$$

The sign is inverted deliberately so that higher is better. $M = 0$ at GKI 4, and for positive values GKI ≤ 4 if and only if M ≥ 0. Halving GKI adds $10\log_{10} 2 \approx 3.0103$. M needs $G > 0$ and $K > 0$, which the validity rules provide.

| GKI | 8 | 4 | 2 | 1 | 0.4 | 0.3 |
|---|---:|---:|---:|---:|---:|---:|
| M | −3.0103 | 0 | 3.0103 | 6.0206 | 10.0000 | 11.2494 |

These agree with Jill's anchors. On the raw scale, 4 → 3 and 0.4 → 0.3 are differences of 1 and 0.1, although both change GKI by the same factor 4/3. Both change M by 1.2494.

**Aggregation.** M is linear in $\log G$ and $\log K$. If each pair contributes its own $M_i$, the bucket mean is $\Sigma M_i/N$, and regressions of $M_i$ against time merge additively like any other regression. Equivalently, $10(\log_{10}4 + \overline{\log_{10}K} - \overline{\log_{10}G})$. An M computed from the average GKI of a bucket, or from the ratio of average glucose to average ketones, is generally different. For example, $(G,K) = (5,1)$ and $(5,2)$ give M = −0.9691 and 2.0412, mean 0.5360; the averages (5, 1.5) give M = 0.7918.

**Open (Q12):** which bucket summary to report. **Recommendation:** compute M for each pair and report the mean of those values, because it merges additively and counts every pair consistently.

Reference values from Jill's data, for 3,979 pairs (60 s, exclusive, zeros dropped): M minimum −14.459, median 0.748, mean 0.504, maximum 10.644; 57.55% of pairs have M ≥ 0. These can be checked locally; the data itself stays out of the repository.

**Spurious correlation.** GKI, M and any ratio share terms with the values they are built from. Correlating GKI or M with glucose, or with ketones, can show a relationship even if glucose and ketones were unrelated. Do not present such a correlation as independent evidence. Correlating either with time does not have this particular problem. See Pearson (1897).

## 10. Library gaps

Checked against the published 2.4.1 package. **No required statistic is missing**: both confidence and prediction intervals exist for linear and curve fits.

Convenience gaps, none of which blocks this design:
1. `Merge` always returns a base `Regression`. To get p-values or intervals from a merged `Regression`, the caller must rebuild a `RegressionPvalue`, for example with `FromSums`, which loses the precision of the centred moments, or retain the original points. A conversion from an existing `Regression` to `RegressionPvalue` that keeps the centred state would avoid this.
2. `Merge` does not reject different curve transforms. Its documentation says the result would be meaningless; a test merge of a linear and a power fit succeeded without an error. The core must only merge matching series.
3. Future: merging two-predictor regressions (section 13).

Any library request goes to the library maintainer only with Jill's approval.

## 11. Verification

Automated tests use synthetic data only. Real meter data stays out of the repository.

1. **Characterization tests** pin down any 2022 behaviour that is deliberately kept, and record which outputs intentionally change: units (mmol/L), no interpolation, separate sources, axis convention and variance definition.
2. **Parser round trip** on a synthetic Keto-Mojo v1.0 file: the two `#` lines, header, quoted fields, a note containing `;`, doubled quotes and line breaks, different UTC offsets, and both glucose units. Parsing, writing back in the same format and parsing again gives identical readings. The same file taken out of order gives the same analysis.
3. **Units:** 90.08 mg/dL → 5 mmol/L; 5 mmol/L stays 5; rescaling all glucose values by one constant changes slopes as in section 2 and leaves $r$, $R^2$ and p-values unchanged.
4. **Validity:** boundary tests for glucose 0, a small positive glucose, 999.9 and 1000 mg/dL (and the mmol/L equivalent), ketone 0 and a small positive ketone. Exclusion file with comments, header and listed ids. Excluded readings never enter pairing or regressions.
5. **Pairing:** exact window boundaries, conflicts over one glucose, ties, independence from input order, timestamps across a daylight-saving change, and each reading used at most once. Once Q7 is decided, a duplicate test covers that rule.
6. **Buckets:** readings exactly on a boundary go to the later bucket; a gap produces a missing bucket with N = 0; buckets with 1 and 2 readings report undefined values as specified. Meter and CGM series remain separate.
7. **Split-and-merge**, replacing `StatAddStat`: use the six-point example and a larger synthetic set. Split into disjoint parts, including a one-point part and an empty part, merge, and compare all six sums, min/max, means, slope, intercept, $r$ and $R^2$ with the whole data set, within floating-point tolerance. Merging must not change the input objects.
8. **Ketone estimation:** a synthetic data set where ketones fall as glucose rises gives $b < 0$; the estimate and both intervals match a fixed reference calculation; the prediction interval contains the mean-response interval; estimates are flagged and do not change any measured regression. Validation tests show that a held-out later reading does not affect the fit that predicts it. The same split-and-merge test covers the power fit.
9. **M:** each anchor in section 9, the halving property, agreement between the two formulas for M, and the two-pair example showing that the mean of M differs from M of the means.
10. **Optional local check:** run the completed console app on Jill's own export, outside the repository, and compare pair counts and M summaries with the figures in this note, using the same window and rules.

## 12. Open questions for Jill

- **Q1.** Which clock defines a calendar day and, if used, calendar-aligned buckets: the offset recorded with each reading, `reading_timezone` (often empty), or one chosen time zone?
- **Q2.** What should happen to malformed records, unknown units or reading types, and negative values? Proposed: stop on a malformed file structure; report and skip individual bad readings. Also, should an exclusion id that is not found in the input produce a warning?
- **Q3.** Should manually entered readings be treated like device readings?
- **Q4.** Pairing window: 60 s or about 120 s? Is the window symmetric and inclusive?
- **Q5.** Approve the nearest-first greedy pairing and its tie-break, or prefer maximum matching?
- **Q6.** Which time places a pair: ketone time (proposed), glucose time, or between them?
- **Q7.** De-duplicate repeated records? If yes, by what rule, and which record is kept?
- **Q8.** Which bucket lengths and alignment? Keep the 2022 fractions of a year, or use calendar days, weeks and months?
- **Q9.** Variance for reports: sample $N-1$ (recommended) or population $N$?
- **Q10.** Approve 95% intervals, and decide how to handle extrapolated estimates and estimates or interval bounds ≤ 0.
- **Q11.** Validation split: which earlier data fit the model, and which earlier glucose predicts each later same-day ketone?
- **Q12.** Report mean of per-pair M (recommended) or M of averaged values?
- **Q13.** Does the new validity rule completely replace the 2022 glucose filters, as proposed in section 3?

## 13. Out of scope for now

- Graph viewer, to be specified after the core and console app run.
- Phone app.
- Multiple regression. For two predictors, the sums $N$, $\Sigma x_1$, $\Sigma x_2$, $\Sigma y$, $\Sigma x_1^2$, $\Sigma x_2^2$, $\Sigma x_1 x_2$, $\Sigma x_1 y$, $\Sigma x_2 y$ and $\Sigma y^2$ also add across disjoint data sets. This is a possible future library item. Kutner, Nachtsheim and Neter (2004), §6.9, gives a two-predictor example.

## References

- Kutner, M. H., Nachtsheim, C. J., and Neter, J. (2004). *Applied Linear Regression Models*, 4th ed. McGraw-Hill/Irwin. ISBN 0-07-301344-7. Library of Congress: [lccn.loc.gov/2003044224](https://lccn.loc.gov/2003044224).
- Pearson, K. (1897). Mathematical contributions to the theory of evolution.—On a form of spurious correlation which may arise when indices are used in the measurement of organs. *Proceedings of the Royal Society of London*, 60, 489–498. [doi:10.1098/rspl.1896.0076](https://doi.org/10.1098/rspl.1896.0076).
- Meidenbauer, J. J., Mukherjee, P., and Seyfried, T. N. (2015). The glucose ketone index calculator: a simple tool to monitor therapeutic efficacy for metabolic management of brain cancer. *Nutrition & Metabolism*, 12. [doi:10.1186/s12986-015-0009-2](https://doi.org/10.1186/s12986-015-0009-2).
- Texas Instruments (1977). *Personal Programming* and *Applied Statistics*, TI-58/59 documentation, cited by [linear-regression-pvalues MATH.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/MATH.md).
- LinearRegression.Pvalues: [docs/MATH.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/MATH.md), [docs/API-MAP.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/API-MAP.md), [docs/academic-references.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/academic-references.md).
- Data rule source for this project: [data/exclusions.txt](../data/exclusions.txt).
