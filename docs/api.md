# API reference

Base path `/api/v1`. Interactive documentation is served at `/docs`, and the machine-readable
schema at `/openapi.json`.

All timestamps are ISO 8601 with a UTC offset. Money fields are **absolute rupees** as JSON
strings, to avoid float rounding. Percentages are JSON numbers in percentage points, so
`18.5` means 18.5%.

## Error shape

Domain errors return a structured body rather than a bare message:

```json
{
  "error": "insufficient_evidence",
  "message": "Insufficient verified evidence to generate a reliable listing gain estimate.",
  "detail": { "missing": ["QIB subscription"], "evidence_completeness": 0.41 }
}
```

| `error` | HTTP | Meaning |
|---|---|---|
| `not_found` | 404 | No such IPO, prediction, adapter or model version |
| `validation_failed` | 400 | The payload is malformed, or a value contradicts a rule |
| `duplicate_record` | 409 | The record exists and the caller forbade an update |
| `insufficient_evidence` | 422 | Raised where a caller demanded a number the evidence cannot support |
| `source_not_configured` | 503 | The adapter exists but has no credentials or is disabled |
| `source_unavailable` | 503 | The adapter ran and failed; no value was substituted |
| `leakage_detected` | 500 | An input was dated after the prediction timestamp |

Note that `POST /predictions/{slug}` does **not** use `insufficient_evidence`. A refusal is a
normal outcome there, so it returns **200** with `produced: false`. See below.

---

## Dashboard

### `GET /dashboard`

Headline counts plus the platform's own measured accuracy.

Query: `target` — `listing_open_gain_pct` (default) or `listing_close_gain_pct`.

```json
{
  "as_of": "2026-11-25",
  "target": "listing_open_gain_pct",
  "ipos": { "tracked_mainboard": 60, "upcoming": 0, "open": 0, "awaiting_listing": 0,
            "listed": 60, "recently_listed_90d": 4, "by_status": { "...": 0 } },
  "predictions": { "total": 1, "numeric": 1, "refused_for_insufficient_evidence": 0 },
  "learning": { "verified_listing_outcomes": 60, "training_rows": 60,
                "evaluated_predictions": 1, "mae": 20.29, "rmse": 20.29,
                "mean_error": -20.29, "directional_accuracy": 1.0,
                "interval_coverage": 0.0, "interval_nominal_coverage": 0.8,
                "note": null },
  "model": { "production": "transparent_scoring:v1", "calibration_available": true,
             "calibration_observations": 60, "calibration_required": 30,
             "calibration_blocker": null, "min_training_observations_for_ml": 100 },
  "data": { "provenance_rows": 2960, "min_evidence_completeness_for_prediction": 0.55 }
}
```

`learning.note` is non-null exactly when nothing has been scored yet, and says so in words
rather than reporting a zero.

### `GET /dashboard/upcoming`

Query: `limit` (default 10). Open and upcoming issues ordered by opening date.

---

## IPOs

### `GET /ipos`

Filters: `status`, `sector`, `listing_from`, `listing_to`, `min_issue_size_inr`,
`max_issue_size_inr`, `min_expected_gain_pct`, `max_expected_gain_pct`, `search`, `limit`
(≤200), `offset`.

The gain filters match the latest non-superseded numeric prediction. An issue with no
prediction is excluded from a gain-filtered result rather than treated as zero.

```json
{ "total": 60, "limit": 50, "offset": 0, "items": [ { "...": "IpoSummary" } ],
  "status_counts": { "listed": 60 } }
```

### `GET /ipos/sectors`

Distinct sectors present in the data.

### `GET /ipos/{slug_or_id}`

One issue with its prediction teasers, listing outcomes and provenance count. Accepts
either the slug (`example-issuer-limited-2026-07-01`) or the numeric id.

### `GET /ipos/{slug_or_id}/analysis`

The full analysis at a timestamp. Query: `as_of` (defaults to now).

```json
{
  "ipo": { "id": 1, "slug": "...", "company_name": "..." },
  "as_of": "2026-11-25T12:00:00+00:00",
  "effective_price": 480.0,
  "analysis": {
    "blocks": {
      "valuation": {
        "metrics": {
          "post_issue_pe": {
            "key": "post_issue_pe", "label": "Post-issue P/E",
            "value": 28.4, "unit": "x",
            "formula": "issue_price / eps_post_issue",
            "inputs": { "issue_price": 480.0, "eps_post_issue": 16.9 },
            "available": true, "note": null, "source_refs": []
          }
        },
        "findings": [ { "key": "priced_above_peers", "direction": "opposing", "...": "" } ],
        "missing": [], "completeness": 0.94,
        "extras": { "verdict": "overvalued", "verdict_reason": "...",
                    "formula_trace": [], "assumptions": {},
                    "peers_used": [], "peers_excluded": [] }
      }
    },
    "evidence_completeness": 0.96,
    "evidence_detail": [ { "key": "qib_subscription", "weight": 3.0,
                           "available": true, "critical": true } ],
    "missing_critical": [], "missing_all": [],
    "supporting_factors": [], "opposing_factors": []
  },
  "scoring": { "overall_score": 0.61, "confidence_multiplier": 0.96, "factors": [] }
}
```

Every metric carries its `formula` and `inputs`. When `available` is false the value is
`null` and the inputs show which term was missing.

### `GET /ipos/{slug_or_id}/sources`

Every provenance row, newest first: field path, source type and URL, document page,
retrieval time, verification status, quality score, and whether the source is official.

### `GET /ipos/{slug_or_id}/gmp`

Grey market premium analysis. `extras.is_unofficial` is always `true` and
`extras.disclaimer` carries the caveat text.

---

## Predictions

### `POST /predictions/{slug_or_id}`

Generates a prediction, or records and returns a refusal.

Query: `include_analysis` (default false) attaches the full analysis bundle.

Body (all optional):

```json
{
  "target": "listing_open_gain_pct",
  "as_of": "2026-07-03T18:00:00Z",
  "charge_overrides": { "brokerage_per_order_inr": 20, "apply_capital_gains_tax": false }
}
```

Produced:

```json
{
  "produced": true, "message": null, "refusal_reason": null,
  "prediction": {
    "id": 12, "target": "listing_open_gain_pct", "is_numeric": true,
    "issue_price_used": "480.0000", "lot_size_used": 31,
    "base_gain_pct": 14.2, "base_listing_price": "548.16",
    "bearish_gain_pct": 0.9, "bullish_gain_pct": 26.4,
    "interval_lower_gain_pct": -0.1, "interval_upper_gain_pct": 29.1,
    "interval_nominal_coverage": 0.8,
    "interval_method": "leave-one-out residual quantiles on verified outcomes",
    "interval_calibration_n": 60,
    "gain_per_share_inr": "68.16", "gross_profit_per_lot_inr": "2112.96",
    "net_profit_per_lot_inr": "1663.21",
    "overall_score": 0.61, "evidence_completeness": 0.96,
    "gmp_used": false, "model_version": "transparent_scoring:v1",
    "factor_breakdown": [], "formula_trace": [], "assumptions": {}
  },
  "computation": { "scenarios": { "bearish": {}, "base": {}, "bullish": {} } },
  "evidence_completeness": 0.96, "missing_critical": [],
  "calibration": { "available": true, "mode": "score_regression", "n_observations": 60 }
}
```

Refused — **HTTP 200**, because refusing is the correct outcome:

```json
{
  "produced": false,
  "message": "Insufficient verified evidence to generate a reliable listing gain estimate.",
  "refusal_reason": "Missing critical inputs: QIB subscription, Peer median P/E. Evidence completeness is 41%, below the 55% minimum.",
  "prediction": { "id": 13, "is_numeric": false, "base_gain_pct": null,
                  "bearish_gain_pct": null, "bullish_gain_pct": null,
                  "missing_information": ["financials.revenue_latest"] },
  "computation": null,
  "evidence_completeness": 0.41,
  "missing_critical": ["QIB subscription", "Peer median P/E"]
}
```

Every numeric field is `null` on a refusal. The row is still persisted, so a refusal is
auditable.

Re-running with identical inputs returns the same row; the snapshot hash makes the call
idempotent. New evidence produces a new row and leaves the old one untouched.

### `GET /predictions/{slug_or_id}`

Every prediction ever made. Query: `target`, `include_superseded` (default true).

### `GET /predictions/{slug_or_id}/latest`

The current non-superseded prediction. Query: `target`. 404 when none exists.

### `GET /predictions/by-id/{prediction_id}/explain`

Everything behind one prediction: the basic formula, the step-by-step trace, the factor
breakdown, the charge assumptions, the model and its residual calibration, and the full
input snapshot including the feature vector and source references.

### `GET /predictions/pending/awaiting-listing`

Numeric predictions whose issue has no verified outcome yet.

---

## Ingestion

### `POST /ingest/ipo`

Create or update one issue. `source` is **required**; without it the request is rejected.

`verification_status: "verified"` is accepted only with an official `source_type`
(`exchange_nse`, `exchange_bse`, `sebi_filing`, `rhp`, `company_filing`, `registrar`).

`reported_unit` (`absolute`, `thousand`, `lakh`, `million`, `crore`) converts money fields
to absolute rupees on write, and the unit is retained for audit.

Child collections may be included: `financials`, `subscriptions`, `peers`, `market_data`,
`gmp_observations`, `risk_factors`.

### `POST /ingest/csv`

Query: `kind` (required), `source_name`, `source_url`. Multipart field `file`, UTF-8.

Kinds: `ipos`, `financials`, `subscriptions`, `peers`, `market_data`, `gmp`,
`risk_factors`. Child kinds need `ipo_slug`, or `company_name` with `open_date`.

Malformed rows are skipped and named in `messages` rather than failing the whole upload.

### `POST /ingest/document/extract`

Multipart `file` — a PDF. Query: `is_drhp`.

Returns extraction candidates, each with its page, the raw line, the detected unit and a
heuristic confidence. **Nothing is written.**

### `POST /ingest/document/confirm`

```json
{ "ipo_id": 1, "document_checksum": "…",
  "accepted": [ { "field": "revenue", "fiscal_year": "FY2026",
                  "value": "1250.40", "reported_unit": "crore", "page": 284 } ],
  "source_url": "https://…", "is_drhp": false }
```

Only accepted candidates are persisted, with their page numbers in the provenance note.

### `POST /ingest/{slug_or_id}/actual-result`

```json
{ "exchange": "NSE", "listing_date": "2026-07-09",
  "open_price": 612, "day_high": 640, "day_low": 601, "close_price": 598,
  "verified": true,
  "source": { "source_type": "exchange_nse", "source_name": "NSE bhavcopy",
              "source_url": "https://…", "retrieved_at": "2026-07-09T16:00:00Z" } }
```

`verified: true` requires `exchange_nse` or `exchange_bse`, enforced in both the schema
and the service. An unverified row is stored, shown for reference, and excluded from
training and accuracy — the response says so. A verified row is never overwritten by an
unverified one.

### `POST /ingest/{slug_or_id}/refresh-trailing-regime`

Recomputes the recent-IPO listing-gain regime from this platform's own verified outcomes,
strictly before the as-of date. Needs no external feed.

---

## Sources

### `GET /sources`

Every adapter with its capabilities, whether it is configured, its trust tier and the
terms that govern it.

### `GET /sources/coverage`

Per capability: which configured adapters provide it, and what to do when none does.

### `POST /sources/{adapter_name}/probe`

Reports honestly whether a network adapter's configured endpoint answers. Returns
`reachable: null` for an adapter that uses no network.

### `GET /sources/logs`

Query: `limit` (default 100), `job_name`. Recent collection attempts including failures,
with error type and message.

---

## Models

### `GET /models`

Every registered version with its stage, promotion reason and the version it replaced.
Nothing is deleted.

### `GET /models/factors`

The factor definitions: weights, signals, score mappings and rationales, plus the caveat
that the weights are a starting configuration rather than a validated result.

### `GET /models/features`

The core feature list, the separately gated GMP features, and why they are separate.

### `GET /models/calibration`

The current score-to-gain mapping, or why it is unavailable. Query: `target`.

### `GET /models/dataset`

How much verified training data exists and what it covers.

### `POST /models/train`

Query: `target`, `promote_if_better` (default true).

Trains ridge, random forest and gradient boosting on chronological splits. Promotes at most
one, and only if it beats both the constant baseline and the transparent scoring model by
the configured margin **and** its held-out block is large enough to calibrate an interval.
Below the minimum observation count it trains nothing and says why.

### `GET /models/runs`

Training runs with their split boundaries, leakage checks, dataset fingerprint and
benchmark comparison.

### `GET /models/performance`

Query: `target`, `segment_key` (`overall`, `subscription_band`, `issue_size_band`,
`sector`, `market_regime`).

### `POST /models/{model_version_id}/promote`

Query: `reason` (required, ≥5 characters). Archives the version it replaces.

### `POST /models/rollback`

Query: `target`, `reason`. Returns production to the version the current one replaced.

### `GET /models/backtest`

Walk-forward backtest. Query: `target`, `use_gmp`, `include_points`.

### `GET /models/gmp-contribution`

Whether the unofficial GMP signal measurably lowers out-of-sample error.

---

## Learning

### `POST /learning/cycle`

Query: `allow_retrain` (default true). Scores outcomes, refreshes performance, retrains
when warranted. Idempotent: a second run creates no duplicate error rows.

### `GET /learning/errors`

Query: `target`, `model_version_id`, `limit`. Signed errors with their attribution.

### `GET /learning/predicted-vs-actual`

Points for the predicted-against-actual chart.

### `GET /learning/summary`

Overall and per-segment accuracy, plus attribution counts.

### `GET /learning/trend`

Accuracy over time across model versions.

### `GET /learning/pending-verification`

Issues past their listing date with no verified exchange outcome.

---

## Admin

### `GET /admin/health`

Database reachability, environment, whether the scheduler and network adapters are on.

### `GET /admin/jobs` · `POST /admin/jobs/{job_name}/run`

List the scheduled jobs with their cron entries and next run, or run one now. A job that
cannot run reports `skipped` with the reason; it never fabricates a result.

Jobs: `discover_ipos`, `refresh_subscriptions`, `refresh_market_data`, `refresh_gmp`,
`fetch_listing_results`, `generate_predictions`, `learning_cycle`.

### `GET /admin/factor-weights`

Stored weight sets with their `empirically_validated` flag and rationale.

### `GET /admin/config`

Non-secret configuration affecting behaviour. API keys appear only as
`*_api_key_configured: true|false`; no key value is ever returned.
