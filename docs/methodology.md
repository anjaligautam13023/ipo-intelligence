# Methodology

How a listing-gain estimate is produced, why it is sometimes refused, and how the platform
measures its own error.

## 1. The as-of boundary

Everything starts with a timestamp. `analysis/context.py::build_context` is the only place
analysis reads the database, and it filters every collection to the as-of moment:

| Input | Boundary used | Why |
|---|---|---|
| Subscription readings | `observed_at <= as_of` | a reading is known when published |
| Market snapshots | latest `as_of_date <= as_of` | daily granularity |
| GMP observations | `observed_at <= as_of` | |
| Peer multiples | `as_of_date <= as_of` or undated | |
| Financial periods | `period_end <= as_of` | FY2024 results are known once FY2024 ends |

Because no module reads the database directly, none can reach past this boundary.

A second, independent guard backs it up. `IpoContext.max_input_observed_at()` returns the
newest timestamp among the inputs that survived the filter, and `build_feature_row` raises
`LeakageDetected` if that exceeds the as-of moment, or if the as-of moment is on or after
the listing date. This catches the date-granularity edge: a fiscal period ending on the
as-of date passes the filter, but at 09:00 that morning the results were not yet out.

For historical rows the as-of defaults to the end of the subscription close date — the last
moment a pre-listing prediction could honestly have been made.

---

## 2. Analysis

Seven modules, each returning `Metric` objects carrying the arithmetic that produced them:
the value, the unit, the formula as text, the named inputs, and whether it is available.

A missing input yields `value: null` and `available: false`. It never becomes a zero, a
sector average or a carried-forward figure. The metric table in the UI shows which input
was missing.

Some deliberate choices in the arithmetic:

**Growth off a non-positive base is undefined.** `pct_change` returns `null` when the base
is zero or negative, because a signed percentage off a loss is not interpretable. The
metric's note says so.

**The effective price is the upper band.** Where the issue price is not yet fixed, the
upper end of the band is used. The lower end would inflate every computed gain.

**ROE uses closing equity, not average.** Offer documents do not give interim balances. The
metric says which it used.

**Derived values announce themselves.** Where the post-issue share count is absent, it is
derived from the reported market capitalisation divided by the issue price, and both the
assumption text and the trace step record that.

**Overstatement is flagged in the direction it cuts.** Where cash is unavailable, gross
debt is used for enterprise value, and the assumption says this overstates EV and therefore
EV/EBITDA. Where issue expenses are unknown, book value is slightly overstated and P/B
slightly understated, and that is stated too.

### The peer gate

A comparable counts towards a median only if it has a **recorded business and financial
rationale** and a comparability score of at least 0.5. A peer ingested without a rationale
is stored but marked excluded, with the reason. Fewer than three usable P/E values means no
peer median at all, and the valuation verdict is `undetermined` rather than guessed.

The verdict thresholds are explicit: below −15% against the peer median is undervalued,
above +20% overvalued, between them fairly valued. Each verdict carries the sentence that
justifies it.

### Subscription multiples are not returns

A multiple measures demand for shares. The `demand_quality_index` maps the categories
present onto 0–1 with diminishing credit above roughly 40x, renormalised over whichever
categories exist, so a book carried by one category scores lower than a broad one. It is
labelled as an index, not a forecast.

---

## 3. The transparent factor score

Seven factors, each built from signals that map a raw metric onto 0–1:

| Factor | Weight | Signals |
|---|---|---|
| Subscription strength | 0.20 | overall subscription, retail subscription, demand quality |
| Institutional demand | 0.15 | QIB subscription, QIB share of bid value, institutional vs retail |
| IPO valuation | 0.20 | premium to peer P/E, upside to peer median, EV/EBITDA |
| Financial performance | 0.15 | revenue growth, PAT growth, EBITDA margin, PAT margin |
| Company fundamentals | 0.10 | ROE, ROCE, leverage, cash conversion |
| Market conditions | 0.15 | index momentum, India VIX, drawdown, recent-IPO regime |
| Structure and risks | 0.05 | OFS share, promoter retention, risk load, high-severity risks |

Mappings are either linear between two breakpoints or piecewise through explicit points,
and every signal exposes its mapping and its rationale through `GET /models/factors` and in
the prediction UI.

**Missing data is renormalised, not zeroed.** A factor with no available signal is dropped
and the remaining weights are rescaled over the available ones, so `effective_weight` sums
to 1 across what was actually measurable. The `confidence_multiplier` then records what
share of the configured weight was covered, so a score built on half the evidence is not
presented as equal to a complete one. The dropped factors are named in `notes`.

A factor scored on a subset of its own signals renormalises within itself and reports
`coverage`.

**The weights are a starting configuration.** They are seeded with
`empirically_validated = false` and that flag is exposed in the API and the UI. They were
chosen for plausibility, and only a backtest can justify changing them.

---

## 4. Calibration: the gate on every number

A 0–1 score is not a percentage. Turning one into the other needs a measured relationship,
and the only honest source of that is verified history.

`prediction/calibration.py::fit_calibration` fits on verified outcomes only:

- **Fewer than 30** usable outcomes: unavailable. No numeric prediction is published, and
  the refusal says how many exist and how many are needed.
- **30 to 39**: the historical mean. The score does not move the point estimate yet, and a
  note says why.
- **40 or more**: least squares of gain on score. If R² is below 0.02 it falls back to the
  mean and says that the score explains too little variance to be informative.

The point estimate is clipped to the range history supports — the observed minimum and
maximum, widened by one standard deviation — so an extreme score cannot extrapolate past
anything ever observed.

### Scenarios and the interval

Residuals are collected **leave-one-out**: for each observation the model is refitted
without it and the error on the held-out point recorded. Those residual quantiles drive:

- **Bearish** = base + 15th percentile residual
- **Bullish** = base + 85th percentile residual
- **Interval** = base + 10th to 90th percentile residual, an 80% nominal band

So the width is measured out-of-sample error, not model confidence. Every prediction
carries the sentence that this is where the listing gain has historically fallen for
comparable evidence, and **not** the probability of making a profit.

If residual quantiles are unavailable, scenarios fall back to one historical standard
deviation and the assumption records the fallback.

### The GMP overlay

A second calibration adds GMP as a regressor:
`gain = a + b·score + c·gmp_pct`, fitted only on outcomes that also carry a GMP reading,
with its own leave-one-out residuals **and** the score-only baseline's residuals on the
same rows.

The overlay is applied **only if it beats that baseline on out-of-sample MAE**. When it
does not, the prediction says a reading existed but was not used. This is why GMP is
structurally separate rather than mixed into the core features: its contribution has to be
measurable to be defensible.

---

## 5. Refusal

`prediction/service.py` refuses when any of these holds:

1. A critical input is missing — issue price, issue size, latest revenue, latest PAT,
   post-issue P/E, peer median P/E, QIB subscription, overall subscription, or the market
   snapshot.
2. Weighted evidence completeness is below `MIN_EVIDENCE_COMPLETENESS` (default 0.55).
3. No calibration is available.
4. No issue price or price band exists.

A refusal is **persisted** as a row with `is_numeric = false`, every numeric column `null`,
the reason in words, and the full analysis and factor breakdown attached. The API returns
HTTP 200 with `produced: false` and the standard message, because refusing is the correct
outcome, not an error.

---

## 6. Per-lot profit

Gross profit per lot is `(predicted_price − issue_price) × lot_size`, in Decimal
arithmetic throughout so the same inputs always give the same paise-level result.

Net profit deducts, in order: brokerage, STT on the sell value, exchange transaction
charges and the SEBI turnover fee on turnover, stamp duty on the buy value, GST on the
fee components, the depository charge, and short-term capital gains tax on what remains.
No tax is applied to a loss.

Every step appears in the breakdown with its expression and result. The rate schedule
carries its own `rates_as_of` date and these notes:

- Using the issue price as the acquisition cost assumes full allotment at the cut-off
  price with no partial allotment.
- The capital gains rate depends on the investor's total income, carried-forward losses
  and surcharge; a flat rate is an approximation.
- Brokerage defaults to zero, matching discount brokers that do not charge for delivery,
  and is overridable per request.

**These rates change with budgets and exchange circulars. Verify them before relying on a
net figure.** They are configurable through `charge_overrides` on the prediction request.

---

## 7. Machine learning

The ML pipeline exists, is tested, and is deliberately hard to deploy.

**Chronological splits only.** `chronological_split` divides the time-ordered dataset
60/20/20. A random split is not an option anywhere in the code, and
`assert_no_leakage` raises if the dataset is not in chronological order or if any row's
inputs postdate its own listing.

**Verified outcomes only.** `build_training_rows` reads only
`ipo_actual_results.is_verified`, so an estimated or redistributor-sourced result can never
become a training target.

**Three candidates, one gate.** Ridge, random forest and gradient boosting are each
trained on the training block, selected on validation, refitted on train plus validation,
and evaluated on the untouched test block. Promotion requires:

1. Beating the constant baseline (predicting the training mean) by at least
   `ML_PROMOTION_MIN_MAE_GAIN` percentage points of MAE, **and**
2. beating the transparent scoring model on the same held-out block by the same margin,
   where that model's calibration was fitted only on listings before the test block
   starts, **and**
3. a held-out block large enough to calibrate a prediction interval.

A candidate failing any of these is recorded as `rejected` with the reason. Nothing is
promoted silently, and the rejected version stays in the registry.

**Below `MIN_TRAINING_OBSERVATIONS` (default 100) nothing is trained at all.** The
transparent model stays in use and ML is reported as unavailable with the count.

A promoted model supplies the point estimate but **not** the interval. That still comes
from residual quantiles measured on its own chronological backtest, and a model with no
such calibration cannot be used for prediction at all. The artifact's SHA-256 is recorded
and checked on every load; a mismatch refuses rather than scoring with unknown weights.

---

## 8. The learning loop

**Before listing**, each prediction stores an immutable snapshot: the full analysis, the
scoring result, the feature vector, every source reference, the evidence completeness, the
missing fields, the newest input timestamp, and a SHA-256 of the canonical payload. The
hash makes runs reproducible and de-duplicable.

**After listing**, the official result is recorded, realised gains derived from the issue
price, and each numeric prediction scored:

```
error_pct_points = actual_gain_pct − predicted_gain_pct
```

Positive means the platform under-predicted. Each error row also records whether the
direction was right, whether the actual fell inside the interval, whether it fell between
the bearish and bullish scenarios, and which scenario was closest.

### Error attribution

A miss of at least 8 percentage points is attributed to named causes, each carrying the
metric that triggered it:

| Code | Trigger |
|---|---|
| `overestimated_institutional_demand` | over-predicted on a QIB book of 10x or more |
| `overvalued_company` | over-predicted while priced more than 20% above the peer median |
| `poor_financial_fundamentals` | over-predicted while cash conversion was below 0.6x |
| `unexpected_market_correction` | Nifty fell 3% or more between prediction and listing |
| `market_rallied_after_prediction` | the mirror case on an under-prediction |
| `unreliable_gmp_signal` | the GMP overlay had been applied |
| `thin_evidence_base` | evidence completeness below 70% at prediction time |
| `possible_model_overfitting` | an ML model missed badly despite near-complete evidence |
| `high_volatility_regime` | India VIX at 20 or above at prediction time |
| `unexplained` | material miss that no rule matched — flagged for manual review |

Market movement after the prediction is read here deliberately. This is post-hoc
attribution, not a feature, and it is never written back into a snapshot.

### Performance

`model_performance` rows are **appended**, never updated, overall and segmented by
subscription band, issue size band, sector and market regime. Each row records MAE, RMSE,
mean error, median absolute error, directional accuracy, scenario classification accuracy,
interval coverage against its own nominal level, R², and the attribution counts. Appending
is what makes the accuracy trend inspectable.

### Retraining

Retraining waits for **ten new verified outcomes** since the last successful run. Weights
and models are never adjusted off a single IPO. A sustained MAE regression — more than 5
percentage points above that model's own best recorded reading, over at least 30
observations — surfaces a rollback recommendation naming the version to roll back to.
`POST /models/rollback` performs it; the replaced version is archived, never deleted.

---

## 9. Known weaknesses

**Interval coverage is sample-size dependent.** Leave-one-out quantiles on 60 observations
under-cover: measured on the synthetic fixture, observed coverage was 67% against a stated
80%, improving to 82% at 180 observations. The learning dashboard shows observed against
nominal side by side and flags a gap above ten percentage points. Treat interval width as
indicative until coverage converges.

**The factor weights are unvalidated.** They carry `empirically_validated = false`.

**Attribution rules are heuristics.** They name candidate causes with the metric that
triggered them; they do not establish causation. `unexplained` exists so that a miss no
rule matched is surfaced rather than absorbed.

**Segment metrics on small samples are noisy.** Every segment row shows its observation
count so a figure cannot be over-read.

**The analysis is only as good as the ingestion.** A transcription error in a manually
entered figure propagates. That is why every value carries its source, its page and its
retrieval time: so a wrong number can be traced back to where it came from.
