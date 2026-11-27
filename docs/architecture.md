# Architecture

## Layering

```
                 ┌─────────────────────────────────────────┐
  browser  ───►  │ frontend (Next.js, server components)   │
                 └────────────────────┬────────────────────┘
                                      │ HTTP, read-only
                 ┌────────────────────▼────────────────────┐
                 │ api/routers         FastAPI             │
                 ├─────────────────────────────────────────┤
                 │ prediction/   learning/   ml/           │  orchestration
                 ├─────────────────────────────────────────┤
                 │ scoring/                                │  factor model
                 ├─────────────────────────────────────────┤
                 │ analysis/     pure functions over a     │  calculations
                 │               single as-of context      │
                 ├─────────────────────────────────────────┤
                 │ sources/      adapters + the one        │  ingestion
                 │               provenance-writing path   │
                 ├─────────────────────────────────────────┤
                 │ models/       SQLAlchemy, 18 tables     │
                 └─────────────────────────────────────────┘
```

Dependencies point downward only. `analysis/` imports nothing from `sources/`, `ml/` or
`prediction/`, which is what keeps the calculations testable as pure functions and
independent of where a number came from.

## The two chokepoints

Most of the platform's guarantees come from having exactly one path for reading and one for
writing.

**`analysis/context.py::build_context`** is the only database read in the analysis layer.
It returns an `IpoContext` of frozen dataclasses, filtered to the as-of timestamp. An
individual analysis module physically cannot reach a later reading.

**`sources/ingest.py`** is the only write path for IPO data. Every adapter funnels through
`upsert_ipo`, `add_financials`, `add_subscriptions`, `add_peers`, `add_market_data`,
`add_gmp_observations` and `add_risk_factors`. Each writes an `ipo_sources` row through
`sources/base.py::persist_source`. A value cannot enter without provenance because there is
no other door.

Because adapters only produce payloads for this path, swapping a provider is a change in
`sources/registry.py`. The calculation engine is unaware of providers entirely.

---

## Module responsibilities

### `core/`

| File | Responsibility |
|---|---|
| `config.py` | pydantic-settings; all gates and credentials, nothing hardcoded |
| `enums.py` | the shared vocabulary, plus trust tiers; `StrEnum` backport pinned to `str` hash so members and plain strings are interchangeable as keys |
| `errors.py` | typed domain errors with HTTP status and structured detail; holds the insufficient-evidence message |
| `logging.py` | one handler, configured once |

### `models/`

18 tables. The sixteen the specification requires, plus `ipo_gmp_observations` (so GMP
cannot be confused with exchange data at the schema level) and `ipo_peer_companies`.

| Group | Tables |
|---|---|
| Issue | `ipos`, `ipo_financials`, `ipo_subscriptions`, `ipo_valuations`, `ipo_market_data`, `ipo_risk_factors`, `ipo_gmp_observations`, `ipo_peer_companies` |
| Provenance | `ipo_sources` |
| Prediction | `ipo_prediction_snapshots`, `ipo_predictions`, `ipo_actual_results`, `ipo_prediction_errors` |
| Registry | `model_versions`, `model_training_runs`, `model_performance`, `factor_weights` |
| Operations | `data_collection_logs` |

Shape decisions that carry meaning:

- Money is `Numeric`, never float, and always absolute rupees. `reported_unit` is retained
  on each financial row for audit.
- `ipo_predictions.snapshot_id` and `model_version_id` are `RESTRICT`, so a prediction's
  inputs and model can never be deleted out from under it.
- `superseded_by_id` is a self-reference, so a correction creates a new row and links the
  old one instead of mutating it.
- `IpoGmpObservation.is_unofficial` defaults true and is never set otherwise.
- `ipo_valuations` and `model_performance` are append-only by convention, one row per
  computation, so history stays inspectable.
- Unique constraints do the de-duplication: `(company_name, open_date)` through the slug,
  `(ipo_id, category, observed_at)` for subscriptions, `(ipo_id, input_hash)` for
  snapshots, `(prediction_id, actual_result_id)` for errors.

### `sources/`

| File | Responsibility |
|---|---|
| `base.py` | the adapter contract, `FieldValue`, `persist_source`, the collection-log context manager |
| `ingest.py` | the single write path: coercion, unit conversion, de-duplication, provenance |
| `manual.py` | operator payloads; always available |
| `csv_import.py` | bulk historical load; per-row error reporting |
| `rhp_pdf.py` | PDF candidate extraction and the separate confirm step |
| `http_provider.py` | the generic HTTP adapter plus exchange, market-data and GMP subclasses, all disabled by default |
| `derived.py` | the recent-IPO regime, computed from this platform's own verified outcomes |
| `registry.py` | adapter lookup, capability coverage, trust-tier ordering |

An unimplemented capability keeps raising `SourceNotConfigured`, so a caller can never
mistake a silent no-op for a successful fetch.

### `analysis/`

`common.py` holds `Metric`, `Finding`, `AnalysisBlock` and the arithmetic helpers whose
contract is to return `None` rather than substitute a default. `context.py` builds the
as-of context. `financials.py`, `subscription.py`, `valuation.py`, `structure.py`,
`market.py`, `gmp.py` and `risk.py` are pure functions from context to block.
`evidence.py` runs them all and does the evidence accounting.

### `scoring/`

`factors.py` is declarative: factors, signals, mappings, rationales. `engine.py` applies
them and handles renormalisation. Adding a factor means editing a tuple.

### `prediction/`

| File | Responsibility |
|---|---|
| `calibration.py` | the score-to-gain mapping, residual quantiles, the GMP variant, the ML wrapper |
| `charges.py` | Decimal transaction costs and tax, with a dated schedule and a step trace |
| `engine.py` | pure gain arithmetic, scenarios, assembly of the computation |
| `service.py` | the database orchestration, model resolution, snapshot and persistence, refusal |

`engine.py` is pure; `service.py` is the only part that touches the session. `Calibration`
is the single interface through which both the transparent model and a promoted ML model
supply a point estimate, so there is one prediction code path rather than two.

### `ml/`

`dataset.py` builds feature rows with the leakage guard. `pipeline.py` trains, checks and
gates. `backtest.py` re-predicts history walk-forward. `registry.py` manages versions,
artifacts, hashes, promotion and rollback.

### `learning/`

`verify.py` records outcomes and enforces the verified-source rule. `error_analysis.py`
scores and attributes. `metrics.py` aggregates and appends performance. `loop.py` runs the
cycle and decides whether to retrain.

### `jobs/`

`tasks.py` wraps each job in its own session and returns a structured result that reports
skips and failures honestly. `scheduler.py` holds the cron table with `coalesce` and
`max_instances=1`, so a missed run does not pile up duplicates.

---

## Request flows

### Analysis page

```
GET /ipos/{slug}/analysis
  → build_context(session, ipo, as_of)      as-of filtered
  → run_full_analysis(ctx)                  7 blocks + evidence accounting
  → score_ipo(bundle)                       factors, renormalised
  → JSON: metrics with formulas, findings, evidence detail, scoring
```

Read-only. No database writes, so the page can be refreshed freely.

### Prediction

```
POST /predictions/{slug}
  → build_feature_row()                     raises on leakage
  → build_context() → run_full_analysis() → score_ipo()
  → _get_or_create_snapshot()               hashed, de-duplicated
  → _resolve_calibration()                  promoted ML model if usable, else transparent
  → _refusal_reason()                       critical inputs, completeness, calibration
  → compute_prediction()  or  refusal row
  → persist, commit
```

### Learning cycle

```
POST /learning/cycle
  → evaluate_all_outstanding()              idempotent on (prediction, actual)
  → evaluate_prediction() per pair          error row + attribution
  → recompute_performance() per model       appended, overall + segments
  → _rollback_check()                       flags sustained regression
  → train_target() if ≥10 new outcomes      chronological, gated
```

---

## Frontend

Next.js App Router, all pages server-rendered with `dynamic = "force-dynamic"`. The server
calls the API through `lib/api.ts`; `attempt()` wraps each call so a page renders a stated
failure rather than crashing or showing a blank panel.

Client components are only the charts, because they need hover. Filters are plain form
`GET` submissions against the URL, so the list page needs no client-side fetching and every
filtered view is linkable.

Charts follow one palette with light and dark steps both validated for colour-vision
deficiency separation and contrast. Categorical series are capped at three; everything else
uses a single hue, since most of these charts show one measure across categories rather
than several variables. Every chart ships with direct labels, a hover tooltip and a table
view, so identity is never carried by colour alone.

---

## Testing strategy

231 tests, organised by the guarantee each one protects rather than by file:

| Guarantee | Where it is tested |
|---|---|
| The arithmetic is right and deterministic | `test_calculations.py` |
| A missing input is never a zero | `test_analysis.py`, `test_scoring.py` |
| Every metric shows its formula | `test_analysis.py` |
| A thin-evidence case is refused | `test_prediction.py`, `test_api.py` |
| Predictions are append-only | `test_prediction.py` |
| No future information is used | `test_leakage.py` |
| Splits are chronological and disjoint | `test_leakage.py`, `test_ml.py` |
| Only verified outcomes train | `test_leakage.py`, `test_learning.py` |
| A model must earn promotion | `test_ml.py` |
| GMP stays unofficial and gated | `test_analysis.py`, `test_sources.py`, `test_prediction.py` |
| Provenance is always written | `test_sources.py` |
| Failures are logged, not swallowed | `test_sources.py` |
| Models and migrations do not drift | `test_migrations.py` |

Each test gets a fresh schema. `seed/synthetic_history.py` generates fixtures from a known
generating process, so the calibration and backtest have a real relationship to find and a
regression in the learning pipeline shows up as a measurable accuracy drop.
