# MetabolicGames redesign: design note

Status: **draft for Jill's approval**, December 31, 2026, updated January 1, 2027. No implementation should start until the math and data rules below are approved. Items marked **Decided** were decided by Jill on December 31, 2026, unless another date is given. Items marked **Proposed** need approval. **Open (Qn)** refers to the list of open questions in section 12.

## 1. Goal and architecture

**Decided.** The software is meant to be used by many people, possibly as a phone app later. A platform-neutral .NET 10 core library parses, validates, pairs and buckets readings and computes regressions and metrics. A console app uses the core now. All readings enter through one input-source interface, so that Keto-Mojo's live download can be added later; that download has not been researched.

Flow: input source → parse → convert units → validate and exclude → pair glucose with ketones → bucket each separate series and the paired metrics → compute coarser scales by merging → write reports.

**Decided (Jill, January 1, 2027): precision.** Keep full precision throughout parsing, conversion, calculation and storage. Round only when displaying a value. Do not truncate displayed values in the way the Keto-Mojo app truncates GKI (section 9).

All regressions and statistics come from **LinearRegression.Pvalues** (currently 2.4.1). The core defines derived quantities such as GKI and M for individual pairs, but does not implement its own regression, variance or interval formulas. Formulas below are specifications and are checked against the library.

## 2. Input, units and time

**Decided.** The first input is the Keto-Mojo CSV export, version 1.0 (`# version: 1.0`, followed by a `# created_at:` line and the header). Fields are delimited by `;` and quoted. A note can contain line breaks, so the file must be parsed as quoted records, not as physical lines. The 2022 parser format is dropped. Tags and notes are not used in any math.

Each reading has:
- `reading_id`, a stable identifier;
- `reading_timestamp`, ISO 8601 with a UTC offset;
- `reading_type` (glucose or ketone), `reading_value` and `reading_unit`;
- source and device information.

**Decided (Jill, January 1, 2027): time and calendar days (Q1).** Ordering and pairing use the absolute instant (UTC), so a change of UTC offset, including daylight saving, does not change the difference between two readings. For time regressions, $t$ is elapsed time in days from one fixed origin shared by all regressions.

Calendar days and day buckets use the meter's local wall clock: the local date and time written in `reading_timestamp`, without converting it to another time zone. This matched `raw_date_time` in all 2,275 rows that have one. The attached UTC offset comes from where Jill's phone was; the September 2024 Phoenix readings are real. **Caveat:** the meter has no concept of time zones. If the meter's clock is wrong, the offset cannot correct it (section 3a).

**Decided: units.** All math uses mmol/L. Glucose in mg/dL is converted once, at input:

$$
G_{\text{mmol/L}} = \frac{G_{\text{mg/dL}}}{18.016}
$$

where 180.16 g/mol is the molar mass of glucose: mg/dL multiplied by 10 gives mg/L, and mg/L divided by 180.16 gives mmol/L, hence the divisor 18.016. A glucose value already in mmol/L is unchanged. Ketones are in mmol/L. There is one conversion constant, and every source passes through the same conversion.

Effect of the old divisor 18: let $c = 18.016/18 \approx 1.000889$. Then $G_{18} = c\,G_{18.016}$.
- The slope of glucose against time, and any other slope with glucose as the response, is multiplied by $c$.
- The slope of another variable regressed on glucose is divided by $c$.
- In both cases $r$, $R^2$, $t$ and the p-value are unchanged, because a positive constant rescaling of either axis rescales the corresponding standard error by the same factor as the slope.
- GKI using 18 is multiplied by $c$, and M changes by the same additive amount for every pair, $-10\log_{10} c \approx -0.00386$, independent of the anchor $A$.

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

### 3a. Data-quality findings and rules

**Shifted copies. Decided (Jill, December 31, 2026).** In Jill's export, 621 readings are duplicated exactly 3 hours later, with the same type, value and meter, between January 8, 2021 and August 1, 2022. Every reading from March 10 to August 1, 2022 is affected. Keto-Mojo's app also shows both copies, so the corruption is on the server side. Jill's rule is to delete the out-of-zone copy:
- from 2022-07-09 through 2022-08-01, inclusive, when she was in Eastern time, keep the earlier copy (**Q14**, decided by Jill on January 1, 2027);
- elsewhere, keep the later copy.

Jill's readings on 2022-07-08 were taken in Seattle (Pacific time), and those on 2022-08-01 in Charlotte, NC (Eastern time).

**General rule for shifted copies. Decided (Jill, January 1, 2027).** Location is never needed as data. The duplicate copies have identical values and differ only in clock time, so choosing which copy to keep only fixes the clock time (section 6a). When the time zone is known, keep the copy consistent with it; when it is unknown, keep the earlier copy and flag it. This is the same rule as in [STUDY-SPEC.md](STUDY-SPEC.md), section 5.

Deletion here means recording the removed copy's `reading_id` and the reason in `data/exclusions.txt`, leaving the raw export unchanged (proposed in the cleanup section below).

**Daylight-saving spring-forward glitch.** On spring-forward mornings, the phone resets the meter clock and then refuses uploads that it considers to be from the future. Observed signatures:
- March 14, 2021: a missing morning reading.
- March 13, 2022: three manual copies of a device reading.
- Jill now waits an hour before uploading, which leaves those readings stamped an hour off.

These readings are flagged for review; no automatic time correction is applied.

**Automatic detection. Decided (Jill, January 1, 2027).** Automatically flag the following for review. A flag alone does not remove a reading.
1. Manual entries that duplicate a device reading.
2. Exact copies shifted by a whole number of hours $N$, with the same type, value and meter.
3. Near-identical repeats, such as the 93 repeats described in section 5 (92 of them in 2025), which remain **Open (Q7)**.

**Cleanup approach. Open (Q2).** Jill leans toward a one-time cleanup of her history, followed by merging new downloads by `reading_id`. New rows would then receive only the validity checks and the review flags. She likes two outcomes: freeze the cleaned history and ship, and provide a cleaning tool that other Keto-Mojo users can run. **Proposed:** cleaned dataset = raw export minus `data/exclusions.txt`. This is a recorded, reproducible step that can later become that tool. The method is still open.

## 4. Sources

**Decided.** Meter blood glucose and future CGM glucose are separate series. They are never merged automatically. Jill currently has no CGM data.

A future optional calibration check regresses CGM on meter glucose for each sensor, using matched readings: $\widehat{\text{CGM}} = a + b\,\text{BG}$. The ideal result is $b = 1$ and $a = 0$. Matching rules and how to judge departures from the ideal will be specified when CGM support is added.

The export also distinguishes device readings from user-entered readings (**Q3**).

## 5. Pairing

**Decided.** Each ketone is paired with the nearest glucose within a time window $W$. Pairing is exclusive: each glucose and each ketone belongs to at most one pair. Pairing uses only meter blood glucose.

Data from Jill's export:
- 4,208 ketones; 4,052 have a glucose within 60 s; 3,982 exclusive pairs at 60 s.
- 1,470 of those pairs are exactly 60 s apart, and 27 ketones are 61 s from a glucose.

**Decided (Jill, January 1, 2027): pairing window and rule (Q4).** Each ketone pairs with the nearest-in-time glucose that is not already paired, within $W = 10$ minutes (600 s). Jill chose this wider window because a test can need repeating: failed strips, blood applied to the strip too early, water drops, dropped strips, or too little blood.

In Jill's raw export, 4,121 of 4,208 ketones have a glucose within 10 minutes, counting without exclusivity. Recomputed from the same export at 10 minutes:
- exclusive, nearest pairs first across all candidates: **4,056** pairs;
- exclusive, taking ketones in chronological order and giving each the nearest unused glucose: **4,056** pairs, of which 3,981 are the same ketone–glucose combinations as in the first method.

Both exclusive counts use the raw export before exclusions, as the earlier 60 s counts did. After applying the validity rules and `data/exclusions.txt`, both give 4,053 pairs.

**Proposed:** the window is symmetric and inclusive, $|t_K - t_G| \le 600$ s (**Q4**).

**Proposed algorithm** (**Q5**). Jill's rule does not yet say what happens when two ketones compete for one glucose. Two deterministic options:
1. **Nearest pairs first:** list all candidate pairs within the window, order them by increasing distance, and take each pair whose ketone and glucose are both unused. This is the method used for the earlier 60 s counts.
2. **Ketones in time order:** take ketones in chronological order and give each one the nearest glucose that is still unused.

For either option, break equal-distance ties by earlier ketone time, then earlier glucose time, then `reading_id`, so the result does not depend on file order. Neither greedy option always gives the largest possible number of pairs.

**Pair time. Decided (Jill, January 1, 2027) (Q6).** A pair takes the ketone reading's time, $t_K$, emulating the Keto-Mojo app. This places the pair in a day or bucket and in time regressions. Verified with Jill's tests:
- January 1, 2027, glucose first: BG 01:53 and BK 01:54; the app showed GKI at 01:54.
- January 1, 2027, glucose first: BG 12:42 and BK 12:43; the app showed GKI at 12:43.
- December 31, 2026, ketone first: BK 11:53 and BG 11:54; the app showed GKI at 11:53. This rules out using the later of the two times.

Keep both original timestamps and the gap $t_K - t_G$ with each pair.

**Duplicates.** Jill's export contains 93 exact repeat pairs within 10 s, 92 of them in 2025. These are flagged for review (section 3a). Whether to de-duplicate them is **Open (Q7)**. De-duplication, if chosen, happens before pairing.

Unpaired ketones and glucose readings: an unpaired reading still counts in its own time series, but does not produce a GKI or M value.

## 6. Time buckets, no interpolation

**Decided.** There is no interpolation. The old neighbour-merge interpolation is removed ([issue #4](https://github.com/NinerXrayBravoTwoTwo/MetabolicGames/issues/4)). An empty bucket is reported as missing.

**Decided (Jill, January 1, 2027):** a daily bucket is the local calendar day of the meter's wall clock (section 2). For a pair, use the ketone's time (section 5).

**Proposed.** Other buckets of elapsed time are half-open intervals $[t_0 + k\,h,\; t_0 + (k+1)\,h)$, so each reading falls into exactly one bucket. Daily buckets are local calendar days and therefore last 23 or 25 elapsed hours on daylight-saving transition days. Every series gets every bucket between the first and last reading, including empty ones.

| Readings in a bucket | Report |
|---|---|
| 0 | missing; no mean, no regression |
| 1 | N = 1, the value and its mean; sample variance and regression undefined |
| 2 | mean and sample variance defined; if the two times differ, the line passes through both points, but slope tests and intervals are undefined |
| 3 or more | all values, if the times and values allow it |

The library returns NaN for p-values, standard errors and intervals when $n < 3$, when any value is non-finite, or when all $x$ are equal ([MATH.md, Invalid results](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/MATH.md)). Reports print those as undefined, not as zero.

**Decided (Jill, January 1, 2027): numbered weekly bins, 28-day periods and quarters (Q8).**
- The base unit is the numbered week, seven days counted from a fixed origin. Weeks are numbered 1, 2, 3, and so on.
- Coarser regressions are merged from the bin sums with `Regression.Merge` (section 7). A 28-day period is formed by merging four weekly bins.
- The $x$ value of every bin is always the absolute day counted from the same fixed origin, never the day within the bin. Therefore merging the bins gives the same regression as fitting all of their readings directly.
- Quarters divide the total span into four equal parts. A quarter lasts one quarter of the span, and its edges can fall at fractional days rather than at midnight. This matches Jill's original app.
- Any leftover days that do not fill a week or a 28-day period form a small final bucket.

**Consequence of unequal edges.** A quarter edge can fall inside a week. Quarters therefore use their own sums, formed from the readings that fall in each quarter, or combine whole weeks with the parts of the weeks that a quarter edge cuts. Those parts must be disjoint, and all of them use the same $x$. Coarser scales merge exactly only if the coarser buckets are unions of the finer ones. The bins used for the study are in [STUDY-SPEC.md](STUDY-SPEC.md), section 8.1.

**Axis convention.** **Decided (Jill, January 1, 2027):** $x = t$, the absolute day (above). **Proposed:** $y$ = the measured quantity, so the slope is change per day. The 2022 code used the opposite axes. Remaining details of the buckets are **Open (Q8)**.

Merging a whole day from finer elapsed-time buckets is exact only if those finer buckets do not cross local midnight.

Series kept separately: meter glucose, ketones, and, for paired readings, GKI and M; CGM later.

## 6a. Time of day

**Decided (Jill, January 1, 2027).** Time of day matters, because blood β-hydroxybutyrate (BHB, the ketone measured by the meter) has a circadian rhythm. Soto-Mota et al. (2026) analysed 11,858,248 capillary blood BHB readings from 140,024 Keto-Mojo users. Hourly mean BHB was lowest at about 09:00, and their fitted 24-hour curve peaked at about 19:15 local time. Within the same users, evening readings (18:00–21:00) were about 15% higher than morning readings (06:00–09:00). Glucose moved in the opposite direction.

- Every retained reading records its local clock time, the meter's wall-clock time (section 2).
- Comparisons that depend on the level of ketone or glucose compare readings taken at like times of day.
- An adjustment for time of day, for example the cosinor fit used by Soto-Mota et al., waits on the library's proposed `MultipleRegression` and `Cosinor`. These are described in the [library design note for multiple regression and cosinor](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/design-multiple-regression-cosinor.md), which Jill merged on January 1, 2027. That note is a design only; the current library, version 2.4.1, fits one predictor. No adjustment is applied until the library provides it (**Q16**).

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

and likewise for $S_{xx}$ and $S_{yy}$. Source: [library MATH.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/MATH.md). For the general method, see [Kutner, Nachtsheim and Neter 2004](#references), Chapter 1, "Least Squares Estimators," p. 17, and "Properties of Least Squares Estimators," p. 18. The Gauss–Markov theorem states that, under the conditions of regression model (1.1), the least squares estimators $b_0$ and $b_1$ are unbiased and have minimum variance among all unbiased linear estimators. Merging sums yields exactly the same estimators as a direct fit over the same readings, so the Gauss–Markov theorem carries over to merged fits.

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

The mean-response interval is $\hat y \pm t_{1-\alpha/2,\,N-2}\,s\sqrt{1/N + (x-\bar x)^2/S_{xx}}$. The prediction interval adds 1 under the square root. Here $s^2 = \text{RSS}/(N-2)$. These are stated in [MATH.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/MATH.md); see also [Kutner, Nachtsheim and Neter 2004](#references), §2.4, "Interval Estimation of E\{Yh\}," p. 52, for the mean-response interval, and §2.5, "Prediction of New Observation," p. 55, for the prediction interval. **Proposed:** use 95% for both. The individual prediction interval is the relevant one when estimating a single ketone.

**Decided:** every estimated value is flagged as estimated and never mixed with measured values in a regression, mean or count. Any GKI or M derived from an estimated ketone is also flagged.

**Proposed handling** (**Q10**): flag estimates for glucose outside the range of glucose values used in the fit. If a fitted $\hat K \le 0$, report the estimate as unavailable rather than clipping it silently. Report interval bounds as the library returns them, and mark any bound at or below zero.

**Validation (decided):** examine residuals when predicting later ketone readings on the same day. Residual $e_j = K_j - \hat K_j$. **Proposed:** fit only on data earlier than the reading being predicted, so the predicted reading does not influence its own fit, and summarize the residuals with the library. The exact split is **Open (Q11)**.

**Drift (optional):** keep a separate ketone-on-glucose regression per time window. If a single relationship holds over several windows, merge them with `Merge`. If the relationship changes over time, use the fit for the relevant window. `SlopeComparisons` can compare slopes between windows.

**Log-log variant (optional):** `CurveFit.Power` fits $\ln K = a' + b\,\ln G$, that is $K = e^{a'} G^{b}$, with the library's `CurveMeanResponseInterval` and `CurvePredictionInterval`. Valid glucose and ketones are positive, so the logarithms exist. $R^2$ on the log scale is not comparable with $R^2$ on the original scale; the library's `FitLikelihood` compares fits on the original-units likelihood. The constant-GKI model is the special case $b = 1$.

## 9. GKI and the metric M

For each valid pair, in mmol/L, $\text{GKI} = G/K$ (Meidenbauer et al. 2015).

**Decided (Jill, January 1, 2027) (Q17).** For now, the metric is:

$$
M = -10\,\log_{10}\!\left(\frac{\text{GKI}}{A}\right)
= 10\left(\log_{10} A + \log_{10} K - \log_{10} G\right)
$$

Jill chose this definition for four reasons:
- The logarithmic scale better approximates the relative strength of therapeutic ketosis.
- The scale is zero at GKI 4.
- Higher is better, which suits human psychology.
- The factor of 10 puts the result on a human scale, so a person can say, for example, "index was 5 today".

**Zero point. Decided (Jill, January 1, 2027):** the anchor $A$ is a named parameter, with default $A = 4$ ($A > 0$). Jill deliberately chose GKI 4 as a practical, sustainable target, because tighter ranges are hard to reach and sustain. It is not an edge of any Keto-Mojo band (it falls inside their 3–6 band). It is a convention used here as a reference point, not an established clinical cut-off. Reports state which anchor was used. Changing from $A$ to $A'$ adds the same constant $10\log_{10}(A'/A)$ to every M value. All values below use $A = 4$.

The sign is inverted deliberately so that higher is better. $M = 0$ at GKI $= A$; with the default, $M = 0$ at GKI 4, and for positive values GKI ≤ 4 if and only if M ≥ 0. Halving GKI adds $10\log_{10} 2 \approx 3.0103$. M needs $G > 0$ and $K > 0$, which the validity rules provide.

| GKI | 8 | 4 | 2 | 1 | 0.4 | 0.3 |
|---|---:|---:|---:|---:|---:|---:|
| M | −3.0103 | 0 | 3.0103 | 6.0206 | 10.0000 | 11.2494 |

These agree with Jill's anchors. On the raw scale, 4 → 3 and 0.4 → 0.3 are differences of 1 and 0.1, although both change GKI by the same factor 4/3. Both change M by 1.2494.

### Reference: Keto-Mojo's GKI bands expressed as M

Keto-Mojo publishes five GKI bands on its card ["The GKI Formula & How to Interpret the Results"](https://keto-mojo.com/uploads/2020/05/Keto-Mojo-GKI-Levels-Infographic.pdf) ([copy supplied by Jill](references/keto-mojo-gki-card.jpg)). The table converts the card's edges with $A = 4$. Because lower GKI gives higher M, the order of each range is reversed. The bands below are reference information; they do not define M or its zero point.

| Keto-Mojo GKI | Keto-Mojo description | M ($A = 4$) |
|---|---|---|
| ≤ 1 | Highest therapeutic level of ketosis | ≥ +6.02 |
| 1–3 | High therapeutic level of ketosis | +6.02 to +1.25 |
| 3–6 | Moderate level of ketosis | +1.25 to −1.76 |
| 6–9 | Low level of ketosis | −1.76 to −3.52 |
| ≥ 9 | Not in ketosis | ≤ −3.52 |

| GKI edge | 1 | 3 | 6 | 9 |
|---|---:|---:|---:|---:|
| M | +6.0206 | +1.2494 | −1.7609 | −3.5218 |

The card prints adjacent bands with shared edge values (1, 3, 6 and 9), so this table preserves those edges as printed rather than assigning each edge to one band.

The card calculates GKI as [glucose (mg/dL) ÷ 18] ÷ ketone (mmol/L). This project uses 18.016 (section 2). For the same readings, the card's GKI is higher by a factor of $18.016/18 \approx 1.000889$, or 0.09%, and the corresponding M is lower by $10\log_{10}(18.016/18) \approx 0.0039$. Near a band edge, the difference can put the same readings on different sides of that edge.

#### Worked example (January 1, 2027, 22:53/22:54)

BG 71 mg/dL and BK 4.3 mmol/L.

- $G = 71/18.016 \approx 3.940941$ mmol/L.
- $\text{GKI} = (71/18.016)/4.3 \approx 0.916498$, displayed as **0.916**. The Keto-Mojo app shows **0.9**, truncated to one decimal.
- $M = -10\log_{10}(\text{GKI}/4) \approx 6.399285$, displayed as **+6.40**, computed from the full-precision GKI.
- With the card's divisor, GKI would be $71/18/4.3 \approx 0.917313$. Both values are at or below 1, Keto-Mojo's highest therapeutic band.

**Meter resolution.** The meter reports ketones in steps of 0.1 mmol/L and glucose in steps of 1 mg/dL. At a fixed glucose, changing ketones from 0.1 to 0.2 mmol/L changes M by $10\log_{10} 2 \approx 3.0103$; from 0.2 to 0.3 changes it by $10\log_{10}(3/2) \approx 1.7609$. By comparison, glucose from 86 to 87 mg/dL changes M by $-10\log_{10}(87/86) \approx -0.0502$. M values based on low ketone readings therefore need caution. Exactly zero ketones remain excluded (section 3).

**Aggregation.** M is linear in $\log G$ and $\log K$. If each pair contributes its own $M_i$, the bucket mean is $\Sigma M_i/N$, and regressions of $M_i$ against time merge additively like any other regression. Equivalently, $10(\log_{10}A + \overline{\log_{10}K} - \overline{\log_{10}G})$. An M computed from the average GKI of a bucket, or from the ratio of average glucose to average ketones, is generally different. For example, $(G,K) = (5,1)$ and $(5,2)$ give M = −0.9691 and 2.0412, mean 0.5360; the averages (5, 1.5) give M = 0.7918.

### Daily and bucket summaries

**Decided (Jill, January 1, 2027) (Q12).** For the $n$ valid pairs in a day or bucket:
- report the mean of the per-pair values, $\bar M = \frac1n\sum_i M_i$;
- report daily BG, BK and GKI as geometric means over the **same pairs**, $\text{GM}(z) = \left(\prod_{i=1}^{n} z_i\right)^{1/n} = \exp\left(\frac1n\sum_i \ln z_i\right)$;
- report $n$ and the spread of M;
- label a daily result **"mean of the day's readings"**. It is not a 24-hour average.

These agree exactly:

$$
\bar M = -10\log_{10}\!\left(\frac{\text{GM}(\text{GKI})}{A}\right),\qquad
\frac{\text{GM}(G)}{\text{GM}(K)} = \text{GM}\!\left(\frac{G}{K}\right) = \text{GM}(\text{GKI}),\qquad
\text{GM}(\text{GKI}) = A\,10^{-\bar M/10}.
$$

The identity requires the same set of pairs for BG and BK. **Proposed:** the consistent summary uses only valid pairs; unpaired BG and BK readings remain available in their separate time series, which can also report geometric means over all of their own valid readings, labelled separately (**Q15**). The spread of M is the standard deviation from the library; sample or population follows **Q9**. An empty day reports missing.

Sums of logarithms are additive across disjoint days, so longer periods are formed by merging those sums and then converting back, not by averaging daily geometric means. **Proposed:** accumulate M with the library, and accumulate $G$ and $K$ with `CurveFit.Exponential`, which stores $\ln y$, then convert $\exp(\bar y)$ back to a geometric mean.

**Worked example (January 1, 2027).** Glucose in mg/dL as reported by the meter; all calculations convert to mmol/L with 18.016.

| Pair | BG (mg/dL) | BK (mmol/L) | GKI | M |
|---|---:|---:|---:|---:|
| 1 | 86 | 2.6 | $86/18.016/2.6 = 1.835975$ | $+3.381933$ |
| 2 | 92 | 1.5 | $92/18.016/1.5 = 3.404381$ | $+0.700218$ |

Displayed: first pair GKI 1.836, M +3.38; second pair GKI 3.404, M +0.70.
- $n = 2$. Mean M $= 2.041075$, displayed **+2.04**.
- GM GKI $= \sqrt{1.835975 \times 3.404381} = 2.500072$, displayed **2.50**.
- GM BG $= \sqrt{86 \times 92} = 88.9494$ mg/dL, displayed **88.95 mg/dL**.
- GM BK $= \sqrt{2.6 \times 1.5} = 1.97484$, displayed **1.975**.
- Check: GM BG divided by 18.016 and by GM BK equals 2.500072 at full precision. With the displayed numbers, $88.95/18.016/1.975 = 2.4999$, also 2.50.
- Spread of M: sample standard deviation 1.8963; population standard deviation 1.3409.

**Contrast with the Keto-Mojo app.** The app showed BG 89, BK 2.0 and GKI 2.6. Its GKI 2.6 is the arithmetic mean of the per-pair GKIs, $(1.835975 + 3.404381)/2 = 2.620178$, truncated to one decimal. Its own BG and BK give $89/18.016/2.0 = 2.4700$, so its three numbers disagree with each other. The app also truncates per-reading GKI; for example, it displays 2.483 as 2.4.

Reference values from Jill's data, for 3,979 pairs (60 s, exclusive, zeros dropped): M minimum −14.459, median 0.748, mean 0.504, maximum 10.644; 57.55% of pairs have M ≥ 0. These can be checked locally; the data itself stays out of the repository.

**Spurious correlation.** GKI, M and any ratio share terms with the values they are built from. Correlating GKI or M with glucose, or with ketones, can show a relationship even if glucose and ketones were unrelated. Do not present such a correlation as independent evidence. Correlating either with time does not have this particular problem. See Pearson (1897).

## 10. Library gaps

Checked against the published 2.4.1 package. **No required statistic is missing**: both confidence and prediction intervals exist for linear and curve fits. Geometric means can use the library's log-transformed regressions (`CurveFit.Exponential`), as checked with the worked example in section 9; the library has no separate geometric-mean function.

Convenience gaps, none of which blocks this design:
1. `Merge` always returns a base `Regression`. To get p-values or intervals from a merged `Regression`, the caller must rebuild a `RegressionPvalue`, for example with `FromSums`, which loses the precision of the centred moments, or retain the original points. A conversion from an existing `Regression` to `RegressionPvalue` that keeps the centred state would avoid this.
2. `Merge` does not reject different curve transforms. Its documentation says the result would be meaningless; a test merge of a linear and a power fit succeeded without an error. The core must only merge matching series.
3. Future: multiple regression and cosinor fits for time-of-day adjustment (section 6a). Jill asked the library maintainer about these on January 1, 2027; they are designed but not implemented ([library design note for multiple regression and cosinor](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/design-multiple-regression-cosinor.md)).

Any library request goes to the library maintainer only with Jill's approval.

## 11. Verification

Automated tests use synthetic data only. Real meter data stays out of the repository.

1. **Characterization tests** pin down any 2022 behaviour that is deliberately kept, and record which outputs intentionally change: units (mmol/L), no interpolation, separate sources, axis convention and variance definition.
2. **Parser round trip** on a synthetic Keto-Mojo v1.0 file: the two `#` lines, header, quoted fields, a note containing `;`, doubled quotes and line breaks, different UTC offsets, and both glucose units. Parsing, writing back in the same format and parsing again gives identical readings. The same file taken out of order gives the same analysis.
3. **Units:** 90.08 mg/dL → 5 mmol/L; 5 mmol/L stays 5; rescaling all glucose values by one constant changes slopes as in section 2 and leaves $r$, $R^2$ and p-values unchanged.
4. **Validity:** boundary tests for glucose 0, a small positive glucose, 999.9 and 1000 mg/dL (and the mmol/L equivalent), ketone 0 and a small positive ketone. Exclusion file with comments, header and listed ids. Excluded readings never enter pairing or regressions.
5. **Pairing:** exact window boundaries at 600 s and just beyond; conflicts over one glucose; ties; independence from input order; timestamps across a daylight-saving change; and each reading used at most once. A pair uses the ketone's time both when glucose came first and when ketone came first, including a pair that crosses local midnight, and retains both original times and the gap. Once Q7 is decided, a duplicate test covers that rule.
6. **Buckets:** readings exactly on a boundary go to the later bucket; a gap produces a missing bucket with N = 0; buckets with 1 and 2 readings report undefined values as specified. Meter and CGM series remain separate. Daily buckets follow the local wall clock for readings in different UTC offsets, including travel and both daylight-saving transitions, while ordering and pairing still use absolute instants. A daily summary is labelled "mean of the day's readings".
7. **Split-and-merge**, replacing `StatAddStat`: use the six-point example and a larger synthetic set. Split into disjoint parts, including a one-point part and an empty part, merge, and compare all six sums, min/max, means, slope, intercept, $r$ and $R^2$ with the whole data set, within floating-point tolerance. Merging must not change the input objects. Merge numbered weekly bins into 28-day periods and into the whole span, including a shorter final bucket, and compare with a direct fit; do the same for four quarters whose edges fall at fractional days and cut across weeks.
8. **Ketone estimation:** a synthetic data set where ketones fall as glucose rises gives $b < 0$; the estimate and both intervals match a fixed reference calculation; the prediction interval contains the mean-response interval; estimates are flagged and do not change any measured regression. Validation tests show that a held-out later reading does not affect the fit that predicts it. The same split-and-merge test covers the power fit.
9. **M:** each anchor in section 9, the halving property, agreement between the two formulas for M, the two-pair example showing that the mean of M differs from M of the means, and the constant shift caused by changing the anchor. Check the quantization steps in section 9. Reproduce the January 1, 2027 worked example and check $\text{GM}(G)/\text{GM}(K) = \text{GM}(\text{GKI})$ and $\bar M = -10\log_{10}(\text{GM}(\text{GKI})/A)$ at full precision, also after merging two days. Check that rounding happens only for display.
10. **Data quality:** synthetic copies shifted by exactly 3 hours and by other whole hours; manual copies of device readings; near-identical repeats. Flags do not remove readings automatically. Applying the exclusion file to the same raw input twice gives the same cleaned dataset.
11. **Optional local check:** run the completed console app on Jill's own export, outside the repository, and compare pair counts and M summaries with the figures in this note, using the same window and rules.

## 12. Open questions for Jill

Question numbers are unchanged from earlier drafts so that references to them remain valid. Q1 (section 2), Q6 (section 5), Q12 (section 9), Q14 (section 3a), Q17 (section 9) and Q18 (sections 7 and 8) are closed. The main parts of Q4 (the 10-minute pairing window) and Q8 (the bin sizes) are closed; only the details below remain.

- **Q2.** What should happen to malformed records, unknown units or reading types, and negative values? Proposed: stop on a malformed file structure; report and skip individual bad readings. Also, should an exclusion id that is not found in the input produce a warning? **Cleanup:** approve the method for the one-time historical cleanup and subsequent merging of new downloads by `reading_id` (section 3a).
- **Q3.** Should manually entered readings be treated like device readings?
- **Q4.** Is the decided 10-minute pairing window symmetric and inclusive, as proposed?
- **Q5.** When two ketones compete for one glucose, use nearest pairs first across all candidates, or take ketones in time order? Approve the tie-break, or prefer maximum matching?
- **Q7.** De-duplicate the near-identical repeated records? If yes, by what rule, and which record is kept?
- **Q8.** What total span is divided into quarters, and where does week 1 start for data with no fixed study start? Approve the half-open bucket boundaries and the $y$ axis convention proposed in section 6.
- **Q9.** Variance and spread for reports: sample $N-1$ (recommended) or population $N$?
- **Q10.** Approve 95% intervals, and decide how to handle extrapolated estimates and estimates or interval bounds ≤ 0.
- **Q11.** Validation split: which earlier data fit the model, and which earlier glucose predicts each later same-day ketone?
- **Q13.** Does the new validity rule completely replace the 2022 glucose filters, as proposed in section 3?
- **Q15.** Confirm that the daily BG and BK geometric means that accompany GKI and M use only the same valid pairs, with unpaired readings reported in separate series.
- **Q16.** How should readings be adjusted for time of day, once the library provides multiple regression or a cosinor fit (section 6a)?

Deferred: the graph viewer is to be specified after the core and console app run (section 13).

## 13. Out of scope for now

- Graph viewer, to be specified after the core and console app run. Recorded idea (Jill, December 31, 2026): BG in mmol/L and BK share the left axis. M goes on the right axis, with an adjustable offset and scale; Jill's starting point is M = 0 aligned with BK 2.0 mmol/L. The page must state that this alignment is a display choice, not a fitted relationship.
- Phone app.
- Multiple regression. For two predictors, the sums $N$, $\Sigma x_1$, $\Sigma x_2$, $\Sigma y$, $\Sigma x_1^2$, $\Sigma x_2^2$, $\Sigma x_1 x_2$, $\Sigma x_1 y$, $\Sigma x_2 y$ and $\Sigma y^2$ also add across disjoint data sets. This is designed in the [library design note for multiple regression and cosinor](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/design-multiple-regression-cosinor.md) but not yet implemented (section 6a). Kutner, Nachtsheim and Neter (2004), §6.9, gives a two-predictor example.

## References

- Kutner, M. H., Nachtsheim, C. J., and Neter, J. (2004). *Applied Linear Regression Models*, 4th ed. McGraw-Hill/Irwin. ISBN 0-07-301344-7. Library of Congress: [lccn.loc.gov/2003044224](https://lccn.loc.gov/2003044224).
- Pearson, K. (1897). Mathematical contributions to the theory of evolution.—On a form of spurious correlation which may arise when indices are used in the measurement of organs. *Proceedings of the Royal Society of London*, 60, 489–498. [doi:10.1098/rspl.1896.0076](https://doi.org/10.1098/rspl.1896.0076).
- Meidenbauer, J. J., Mukherjee, P., and Seyfried, T. N. (2015). The glucose ketone index calculator: a simple tool to monitor therapeutic efficacy for metabolic management of brain cancer. *Nutrition & Metabolism*, 12. [doi:10.1186/s12986-015-0009-2](https://doi.org/10.1186/s12986-015-0009-2).
- Texas Instruments (1977). *Personal Programming* and *Applied Statistics*, TI-58/59 documentation, cited by [linear-regression-pvalues MATH.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/MATH.md).
- LinearRegression.Pvalues: [docs/MATH.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/MATH.md), [docs/API-MAP.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/API-MAP.md), [docs/academic-references.md](https://github.com/NinerXrayBravoTwoTwo/linear-regression-pvalues/blob/main/docs/academic-references.md).
- Data rule source for this project: [data/exclusions.txt](../data/exclusions.txt).
- Soto-Mota, A., Boëthius, S., Deloudi, S., Fante, C., Spritzler, F., and Greenow, D. (2026). Morning trough, evening peak: 11.8 million measurements reveal a circadian rhythm of blood β-hydroxybutyrate and its inverse coupling with glucose. *Nutrition & Metabolism*. Article in Press. Received 13 April 2026; accepted 4 November 2026. [doi:10.1186/s12986-026-01245-7](https://doi.org/10.1186/s12986-026-01245-7).
- Keto-Mojo. "The GKI Formula & How to Interpret the Results." [Keto-Mojo PDF](https://keto-mojo.com/uploads/2020/05/Keto-Mojo-GKI-Levels-Infographic.pdf), accessed January 1, 2027. [Copy of the image supplied by Jill](references/keto-mojo-gki-card.jpg).
