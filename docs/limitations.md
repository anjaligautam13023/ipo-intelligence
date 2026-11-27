# Limitations

What this platform cannot tell you, and why. Read this before using any number it
produces.

It is an analysis tool. It is not investment advice, it is not a recommendation to apply
for or avoid an issue, and no figure in it is a forecast you should size a position
against.

## Contents

- [1. Data the platform cannot get](#1-data-the-platform-cannot-get)
- [2. When it will not predict at all](#2-when-it-will-not-predict-at-all)
- [3. What the gain estimate is, and is not](#3-what-the-gain-estimate-is-and-is-not)
- [4. What the interval does not mean](#4-what-the-interval-does-not-mean)
- [5. The factor weights are not validated](#5-the-factor-weights-are-not-validated)
- [6. Charges and taxes are dated assumptions](#6-charges-and-taxes-are-dated-assumptions)
- [7. What is not modelled at all](#7-what-is-not-modelled-at-all)
- [8. Grey market premium](#8-grey-market-premium)
- [9. Accuracy figures have their own limits](#9-accuracy-figures-have-their-own-limits)
- [10. Document extraction is a draft, not a feed](#10-document-extraction-is-a-draft-not-a-feed)
- [11. Scope](#11-scope)

---

## 1. Data the platform cannot get

**There is no exchange API.** NSE and BSE publish issue calendars, subscription figures
and listing prices for human readers. Neither offers a free public API for that data, and
their terms do not permit automated retrieval. So every network adapter ships disabled —
`allow_network_adapters` defaults to `false`, and `exchange_provider`,
`market_data_provider` and `gmp_provider` all default to `"none"` with no base URL. A
fresh checkout cannot fetch anything.

That leaves four ways data arrives, and all of them are manual or operator-configured:

| Path | Effort | What it gets you |
|---|---|---|
| `POST /ingest/ipo` | one issue at a time | complete control, full provenance |
| CSV import | one file per kind | the historical dataset the learning loop needs |
| RHP/DRHP extraction | upload, then confirm each candidate | financial-statement figures only |
| A licensed provider you configure | a contract and a key | automated refresh |

The practical consequence: **the platform is only as current as its last manual update.**
Subscription figures move hourly during a live issue; if nobody enters them, the analysis
is computed off whatever reading was last recorded, timestamped as such. A prediction is
always stamped with its as-of moment for this reason — read it before reading the number.

Provenance is recorded, not audited. `ipo_sources` stores the source type, URL, page,
retrieval time and a quality score for every field that matters, but the platform cannot
tell whether the figure you typed matches the document you cited.

---

## 2. When it will not predict at all

Three gates each independently suppress the numeric estimate, in
`prediction/service.py::_refusal_reason`. Any one of them returns

> Insufficient verified evidence to generate a reliable listing gain estimate.

together with the full analysis, the evidence it does hold, and a list of what is missing.
Every reason that fired is stated, not just the first.

| Gate | Threshold | Set by |
|---|---|---|
| A critical input absent | any of the nine below | `analysis/evidence.py` |
| Evidence completeness | below 0.55 | `min_evidence_completeness` |
| No calibration available for the target | most often fewer than 30 verified outcomes | `prediction/calibration.py` |

The nine critical inputs are the issue price or band, total issue size, latest-year
revenue, latest-year PAT, post-issue P/E, peer median P/E, QIB subscription, overall
subscription, and a market-conditions snapshot. Each is critical because the factor model
has no honest substitute for it.

**This is the normal state of a new installation.** With no verified listing history there
is no calibration, so there is no gain estimate — for any issue, however complete its
financials. That is the intended behaviour, not a setup error. A missing input is never
scored as zero: `scoring/engine.py` renormalises the weights over what is present, which
is why the composite score stays meaningful while the prediction is withheld.

---

## 3. What the gain estimate is, and is not

When the gates do pass, the estimate is a **linear map from one composite score to a
percentage, fitted on verified outcomes.** That is all it is. It is not a model of a
company, a sector or an auction.

Three things follow from that.

**Below 40 verified outcomes the slope is not trusted.** `MIN_SLOPE_OBSERVATIONS` is 40;
beneath it the mapping is the historical mean of past gains, so every issue gets
approximately the same number regardless of its score. The response says so, and the
calibration mode reads `historical_mean`.

**The slope is also discarded when it explains nothing.** If the fit's R² falls below 0.02
the mapping reverts to the historical mean rather than extrapolating a slope through
noise. So a prediction can be live, honest, and almost entirely insensitive to the
analysis above it. Check `r_squared` and the mode on the calibration before reading the
score as causal.

**It is fitted on the regime it was fitted on.** Indian primary-market listing gains are
strongly regime-dependent — the same fundamentals priced into a bull tape and a flat tape
list very differently. A calibration fitted mostly on one regime will mis-state the other,
and the platform has no mechanism that detects a regime break and widens the interval in
response. The market module scores the backdrop as a factor; it does not re-weight the
calibration.

Two targets are predicted separately: `listing_open_gain_pct` and
`listing_close_gain_pct`. Neither says anything about the price a week or a month later.

---

## 4. What the interval does not mean

Scenarios are the 0.15 and 0.85 residual quantiles; the interval is a residual quantile
band at a stated nominal level of 0.80 by default. Both come from **leave-one-out
residuals on verified history**, so their width is measured past error, not model
confidence.

What the interval is not:

- **Not a probability of profit.** It is the historical spread of this calibration's own
  misses. An 80% interval sitting entirely above zero does not mean an 80% chance of gain.
- **Not reliable on a small sample.** Quantiles estimated from 30-50 residuals are
  themselves noisy, and observed coverage can sit well below the stated level. The
  learning dashboard shows observed against nominal coverage side by side and flags a gap
  wider than ten percentage points — that flag is the honest reading of the interval, not
  the stated level.
- **Not conditioned on the issue.** The band width is the same for a thin-evidence issue
  and a complete one at the same score. Evidence completeness gates the prediction; it
  does not widen the interval.

---

## 5. The factor weights are not validated

The seven-factor weights in `seed/factor_weights.py` are a **starting configuration chosen
by judgement**, stored with `empirically_validated = false`, and they stay false until a
backtest justifies them. Nothing in the platform fits them to data — the calibration fits
the score-to-gain map, not the weights that build the score.

So the composite score's internal structure — how much subscription demand matters against
valuation, against market backdrop — is an assumption. Two consequences: the per-factor
contributions shown in the UI are explanations of the configured model, not evidence about
the market; and a factor can look important in the breakdown while contributing nothing to
out-of-sample accuracy.

---

## 6. Charges and taxes are dated assumptions

`prediction/charges.py` carries `rates_as_of = "2026-04-01"` for the Indian equity
delivery segment. Nothing in that file is fetched or validated automatically. Rates change
with budgets and exchange circulars — **verify every one against current regulation before
relying on a net-profit figure.**

The defaults: STT 0.1% on the sell side, exchange transaction 0.00297%, SEBI turnover
0.0001%, stamp duty 0.015% buy side, GST 18% on brokerage and the exchange and SEBI
charges, DP charge ₹13.5 per scrip per sell day, STCG 20%, brokerage zero with a ₹20 per
order cap when set.

Three modelling assumptions sit on top of the rates:

- Acquisition cost is the issue price, which assumes **full allotment at cut-off with no
  partial allotment.**
- The flat STCG rate ignores the investor's total income, carried-forward losses and
  surcharge. It is an approximation of a figure that is personal.
- Brokerage defaults to zero, matching discount brokers that do not charge for delivery.
  Override it per request where that does not hold.

---

## 7. What is not modelled at all

| Not modelled | What that means for you |
|---|---|
| Allotment probability | per-lot profit is the profit *given* a full allotment. An oversubscribed retail book makes that unlikely, and the platform does not estimate the odds |
| Partial allotment | no pro-rata or lottery outcome is computed |
| Anchor lock-in expiry | the anchor share is scored as structure; the supply event when its lock-in ends is not |
| Post-listing price path | both targets are listing-day only. Nothing addresses day 2 onward |
| Execution | no slippage, no impact, no pre-open discovery mechanics, no circuit limits |
| Withdrawal, deferral or repricing | an issue that does not proceed as filed is not anticipated |
| Correlation between concurrent issues | two issues open in the same week are scored independently |
| Qualitative judgement | management quality, governance history, the texture of a risk factor. Risk disclosures are counted and tagged, not read |

---

## 8. Grey market premium

GMP is **unofficial, unregulated and unverifiable.** It is stored with
`IpoGmpObservation.is_unofficial`, carries **zero evidence weight** so it can never raise
completeness or unblock a prediction, and is labelled unofficial everywhere it is shown.

It enters a prediction only through a separate calibration that must **beat the score-only
baseline on out-of-sample leave-one-out MAE**; when it does not, the variant is recorded
with the comparison and not used. Run `python manage.py gmp-contribution` to see which
side of that test it currently falls on.

Even when it does help, the signal is a quoted price from an informal market with no
settlement guarantee, no audit trail and thin volumes that are easy to move. Treat its
contribution as correlation, not information.

---

## 9. Accuracy figures have their own limits

**No accuracy is reported until predictions have been scored against verified outcomes.**
The dashboard shows nothing rather than a placeholder.

`verified: true` is accepted only for `exchange_nse` or `exchange_bse` sources. A
provider-sourced result is stored unverified, shown for reference, and excluded from both
training and accuracy — so a populated results table and an empty accuracy panel are
consistent.

Where figures do exist, read them with three caveats:

- **Segment accuracy is thin by construction.** Per-segment rows split an already small
  verified set by size, sector and regime. A segment MAE computed on a handful of issues
  is a data point, not a rate.
- **Error attribution is rule-based.** Each material miss gets named causes —
  `overestimated_institutional_demand`, `overvalued_company`,
  `poor_financial_fundamentals`, `unexpected_market_correction`,
  `market_rallied_after_prediction`, `unreliable_gmp_signal`, `thin_evidence_base`,
  `possible_model_overfitting`, `high_volatility_regime`, or `unexplained` when none
  of the thresholds fire — each assigned by a threshold on one recorded metric, which it
  carries. They are consistent hypotheses, not diagnoses.
- **The walk-forward backtest shares its history with the calibration.** Chronological
  splits and the leakage guard stop future inputs reaching a past prediction, but a
  backtest over the same small set of outcomes that shaped the design is optimistic by
  nature.

Retraining waits for 10 new verified outcomes (`RETRAIN_EVERY_N_NEW_OUTCOMES`); an ML
model needs 100 verified observations before it may be trained at all
(`min_training_observations`), must beat both the constant baseline and the transparent
scoring model on a held-out chronological block, and must improve MAE by at least 0.5
points to be promoted (`ml_promotion_min_mae_gain`). A rollback is recommended when
current MAE degrades by more than 5.0 against the best recorded version
(`ROLLBACK_MAE_DEGRADATION`). Those are gates against self-deception, not guarantees of
skill.

---

## 10. Document extraction is a draft, not a feed

RHP and DRHP extraction reads page text through PyMuPDF, falling back to pdfplumber on an
empty page, and proposes candidate figures each tagged with its page number and a
heuristic confidence. **No candidate is ever written without explicit confirmation**, and
the confidence score never admits a value on its own.

It extracts financial-statement figures. It does not read the offer structure, the use of
proceeds, the litigation schedule or the related-party detail, and it has no understanding
of restated versus audited columns, consolidated versus standalone statements, or a
footnote that changes what a line means. A scanned or image-only prospectus yields
nothing. Treat every candidate as a transcription to check against the page it cites.

---

## 11. Scope

**Indian mainboard issues only.** SME platform issues (NSE Emerge, BSE SME) have different
lot economics, allotment mechanics, liquidity and listing-day behaviour; nothing here is
calibrated for them. Non-Indian listings are out of scope entirely.

One prediction is live per issue per target at a time. Predictions are append-only and
superseded through `superseded_by_id` rather than overwritten, so the history of what was
believed when is recoverable — which is a transparency property, not an accuracy one.
