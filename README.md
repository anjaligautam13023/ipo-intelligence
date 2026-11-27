# Indian Mainboard IPO Intelligence Platform

Evidence-driven analysis of Indian Mainboard IPOs. It tracks issues, analyses their
financials, pricing, demand and market backdrop, and produces listing-gain estimates
**only where verified historical outcomes support one**. Every prediction is stored with
the exact inputs that produced it, and is scored against the official exchange result
once that exists.

The design decision that shapes everything else: **the platform refuses to publish a
number it cannot justify.** With no verified listing history there is no basis for a
listing-gain percentage, so it returns

> Insufficient verified evidence to generate a reliable listing gain estimate.

and shows the full analysis, the evidence it does hold, and exactly what is missing.

---

## Contents

- [What it does](#what-it-does)
- [What it refuses to do](#what-it-refuses-to-do)
- [Architecture](#architecture)
- [Getting started](#getting-started)
- [Loading data](#loading-data)
- [The prediction pipeline](#the-prediction-pipeline)
- [The learning loop](#the-learning-loop)
- [CLI](#cli)
- [Testing](#testing)
- [Project layout](#project-layout)
- [Documentation](#documentation)
- [Limitations](#limitations)

---

## What it does

**Tracks** mainboard issues through upcoming, open, closed, allotment pending, listing
pending and listed, de-duplicated on company name and opening date.

**Analyses** each issue across seven modules, every one of which returns metrics with the
arithmetic that produced them:

| Module | What it computes |
|---|---|
| Financials | growth, CAGR, margins, EPS, ROE, ROCE, leverage, liquidity, cash conversion, concentration, contingent and related-party exposure |
| Subscription | per-category multiples, institutional versus retail composition, bid-value share, arrival profile, demand quality index |
| Valuation | post-issue P/E, P/B, EV/EBITDA, peer medians, premium or discount, implied fair-price band, verdict |
| Structure | fresh issue versus OFS, dilution, promoter retention, anchor share, use of proceeds |
| Market | index momentum, volatility, drawdown, sector index, recent-IPO regime, regime label |
| Grey market premium | level, trend, volatility, implied price — all labelled unofficial |
| Risk | document disclosures plus derived observations, each tagged by evidence kind |

**Scores** the evidence through a transparent seven-factor model. Each factor shows its
score, its weight, its weighted contribution, every underlying signal, the mapping that
turned a raw value into a 0-1 score, and the rationale for it.

**Predicts** a listing gain by mapping that score onto a percentage through a calibration
fitted on verified outcomes, with bearish, base and bullish scenarios and a prediction
interval taken from measured out-of-sample error.

**Learns** by fetching the official listing result, scoring the prediction against it,
attributing the error to named causes, recomputing per-segment accuracy, and retraining
only when enough new verified outcomes have accumulated.

---

## What it refuses to do

These are enforced in code and covered by tests, not just documented.

| Refusal | Where it lives |
|---|---|
| Publish a gain without a calibration on ≥30 verified outcomes | `prediction/calibration.py`, `prediction/service.py` |
| Publish a gain below the evidence-completeness floor, or with a critical input missing | `prediction/service.py` |
| Score a missing input as zero | `scoring/engine.py` renormalises the weights instead |
| Store a figure without provenance | `sources/base.py::persist_source` |
| Treat grey market premium as exchange data | `IpoGmpObservation.is_unofficial`, zero evidence weight |
| Use GMP in a prediction unless it beats the baseline out of sample | `prediction/calibration.py::fit_gmp_calibration` |
| Train on an unverified outcome | `ml/dataset.py::build_training_rows` |
| Use an input dated after the prediction timestamp | `analysis/context.py`, `ml/dataset.py`, `ml/pipeline.py::assert_no_leakage` |
| Split train/test at random | `ml/pipeline.py::chronological_split` |
| Promote a model that does not beat both benchmarks | `ml/pipeline.py::train_target` |
| Overwrite a prediction | append-only rows plus `superseded_by_id` |
| Mark an outcome verified from a non-exchange source | `learning/verify.py`, `schemas/ingest.py` |
| Count a comparable with no recorded rationale | `analysis/valuation.py::eligible_peers` |
| Return a value when an adapter fails | `sources/base.py` logs the failure and re-raises |

---

## Architecture

```
frontend/  Next.js app router, server-rendered, reads the API only
backend/
  app/
    core/        settings, enums, typed errors, logging
    models/      SQLAlchemy ORM: 18 tables
    sources/     adapters + the single ingestion path, all provenance-writing
    analysis/    pure analysis modules over an as-of-filtered context
    scoring/     declarative factors and the transparent scoring engine
    prediction/  calibration, charges, the gain engine, the service that persists
    ml/          dataset builder, chronological trainer, walk-forward backtest, registry
    learning/    verification, error attribution, metrics, the learning cycle
    jobs/        scheduled tasks and the APScheduler wiring
    api/         FastAPI routers
  alembic/       migrations
  seed/          factor weights, and clearly marked synthetic fixtures
  tests/         252 tests
```

Two boundaries do most of the work:

**`analysis/context.py::build_context`** is the only place analysis reads the database.
Everything it returns is filtered to the as-of timestamp, so no individual module can
reach past it to a later reading.

**`sources/ingest.py`** is the only place data is written. Every field that matters gets
an `ipo_sources` row with its source type, URL, page, retrieval time, verification status
and quality score. Swapping a provider is a registry change; the calculation engine never
knows where a number came from.

---

## Getting started

**[SETUP.md](SETUP.md) is the full install guide**: every requirement with its exact
version and why it is needed, scripted setup for Windows (`scripts/setup.ps1`) and for
Linux, macOS and WSL (`scripts/setup.sh`), what a correct first run looks like, and a
troubleshooting table. The short version follows.

One requirement is worth knowing before you start: **the backend needs Python 3.10, 3.11
or 3.12.** The pinned numpy, pandas, scikit-learn and PyMuPDF releases publish no wheels
for 3.13 or 3.14.

### With Docker

```bash
cp .env.example .env          # edit POSTGRES_PASSWORD at minimum
docker compose up --build
```

- API and interactive docs: <http://localhost:8000/docs>
- Dashboard: <http://localhost:3000>

Migrations run automatically in the `migrate` service before the API starts. The
`scheduler` service is separate so API replicas can scale without duplicating jobs.

### Locally

Backend (Python 3.10 or newer; 3.12 in the container):

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate            # Windows
# source .venv/bin/activate       # macOS, Linux
pip install -r requirements-dev.txt

export DATABASE_URL="sqlite+pysqlite:///../data/ipo.db"   # or a Postgres URL
export PYTHONPATH=.

alembic upgrade head
python manage.py seed-weights
uvicorn app.main:app --reload --port 8000
```

Frontend:

```bash
cd frontend
npm install
export NEXT_PUBLIC_API_BASE=http://localhost:8000/api/v1
npm run dev
```

### Seeing it work before you have real data

The platform needs verified history before it will predict anything. To exercise the
whole pipeline, generate synthetic fixtures. Every record is stamped with a marker
saying it is synthetic and describes no real company:

```bash
cd backend
python manage.py seed-synthetic --count 180
python manage.py calibration      # the score-to-gain mapping, now fitted
python manage.py backtest         # walk-forward accuracy
python manage.py train            # trains and promotes only if the gate is met
```

Use a throwaway database for this. Do not seed fixtures into a database that also holds
real issues.

---

## Loading data

Three paths always work and need no credentials.

**Manual entry** — one issue with its children, each carrying a source block:

```bash
curl -X POST http://localhost:8000/api/v1/ingest/ipo \
  -H 'Content-Type: application/json' \
  -d '{
    "company_name": "Example Issuer Limited",
    "open_date": "2026-07-01", "close_date": "2026-07-03", "listing_date": "2026-07-09",
    "status": "closed", "issue_price": 480, "lot_size": 31,
    "reported_unit": "crore", "total_issue_size_inr": 1200,
    "fresh_issue_inr": 800, "ofs_inr": 400,
    "shares_outstanding_post_issue": 120000000,
    "source": {
      "source_type": "rhp",
      "source_name": "Red herring prospectus",
      "source_url": "https://www.sebi.gov.in/filings/public-issues/...",
      "retrieved_at": "2026-06-28T10:00:00Z"
    }
  }'
```

**CSV import** — for building the historical dataset the learning loop needs:

```bash
curl -X POST "http://localhost:8000/api/v1/ingest/csv?kind=ipos" -F file=@ipos.csv
curl -X POST "http://localhost:8000/api/v1/ingest/csv?kind=financials" -F file=@financials.csv
```

Kinds: `ipos`, `financials`, `subscriptions`, `peers`, `market_data`, `gmp`,
`risk_factors`. Child kinds resolve their issue through `ipo_slug`, or `company_name`
plus `open_date`.

**Offer document extraction** — upload an RHP PDF, review the candidates, confirm what is
correct. Nothing is written until you confirm:

```bash
curl -X POST http://localhost:8000/api/v1/ingest/document/extract -F file=@rhp.pdf
# review candidates, each with its page number, then:
curl -X POST http://localhost:8000/api/v1/ingest/document/confirm \
  -H 'Content-Type: application/json' -d '{"ipo_id": 1, "document_checksum": "...", "accepted": [...]}'
```

**Network adapters** ship disabled. See [docs/data_sources.md](docs/data_sources.md) for
why, and for the response contract a configured provider must satisfy.

---

## The prediction pipeline

```
build_context(as_of)       only inputs dated at or before as_of
   ↓
run_full_analysis()        seven modules, each metric with its formula
   ↓
score_ipo()                seven factors, weights renormalised over available data
   ↓
fit_calibration()          score → gain, fitted on verified outcomes only
   ↓
compute_prediction()       base gain, scenarios, interval, per-lot profit after charges
   ↓
persist                    immutable snapshot + append-only prediction row
```

The calibration is the gate. It needs at least 30 verified outcomes with a composite
score; below 40 it uses the historical mean rather than trusting a slope, and if the score
explains less than 2% of outcome variance it falls back to the mean and says so.

Scenarios and the interval come from **leave-one-out residual quantiles** on verified
history, so their width is measured error rather than model confidence. Every prediction
carries the sentence that the interval is not a probability of profit.

Net profit per lot deducts STT, exchange and SEBI fees, stamp duty, GST, depository
charges and short-term capital gains tax. Those rates are dated, configurable assumptions
shown with every prediction; verify them against current regulation before relying on the
figure.

---

## The learning loop

```bash
curl -X POST http://localhost:8000/api/v1/ingest/example-issuer-limited-2026-07-01/actual-result \
  -H 'Content-Type: application/json' \
  -d '{"exchange":"NSE","listing_date":"2026-07-09","open_price":612,"close_price":598,
       "verified":true,
       "source":{"source_type":"exchange_nse","source_name":"NSE bhavcopy",
                 "source_url":"https://...","retrieved_at":"2026-07-09T16:00:00Z"}}'

curl -X POST http://localhost:8000/api/v1/learning/cycle
```

The cycle scores every numeric prediction against its verified outcome, attributes each
material miss to named causes (overestimated institutional demand, issue priced above
peers, market corrected after the prediction, unreliable GMP signal, thin evidence,
possible overfitting, …), appends fresh `model_performance` rows overall and per segment,
and retrains only once ten new verified outcomes have arrived. Promotion requires beating
both the constant baseline and the transparent scoring model on a held-out chronological
block. A sustained accuracy regression surfaces a rollback recommendation naming the
version to roll back to.

`verified: true` is only accepted for `exchange_nse` or `exchange_bse` sources. A
provider-sourced result is stored unverified, shown for reference, and excluded from both
training and accuracy.

---

## CLI

```bash
cd backend && export PYTHONPATH=.

python manage.py create-tables                   # dev shortcut; prefer alembic
python manage.py seed-weights                    # record the starting factor weights
python manage.py seed-synthetic --count 180      # marked synthetic fixtures
python manage.py sources                         # adapters and capability coverage
python manage.py calibration                     # the current score-to-gain mapping
python manage.py predict <slug>                  # one prediction, or a stated refusal
python manage.py backtest --include-points       # walk-forward accuracy
python manage.py gmp-contribution                # does the unofficial signal help
python manage.py train                           # train and conditionally promote
python manage.py learn                           # the full learning cycle
python manage.py run-job generate_predictions    # run a scheduled job now
```

---

## Testing

```bash
cd backend && export PYTHONPATH=.
python -m pytest                 # 252 tests
python -m pytest tests/test_calculations.py tests/test_analysis.py   # fast subset
```

| File | Covers |
|---|---|
| `test_calculations.py` | the gain formula and its inverse, Decimal charge arithmetic, missing-data semantics, score mappings, determinism |
| `test_analysis.py` | every analysis module, unit conversion, peer gating, formula presence, absent-not-zero |
| `test_scoring.py` | weight renormalisation, contributions summing to the score, reproducibility |
| `test_prediction.py` | the refusal path, scenario ordering, interval bracketing, append-only behaviour, calibration gates |
| `test_leakage.py` | as-of filtering, the leakage guard, chronological splits, non-overlap, verified-only training |
| `test_learning.py` | verification rules, error attribution, append-only performance rows, registry promote and rollback |
| `test_ml.py` | the training gate, benchmark comparison, artifact hash enforcement, walk-forward isolation |
| `test_sources.py` | adapter configuration, dedupe, provenance, GMP labelling, CSV handling, failure logging |
| `test_api.py` | 48 endpoint tests including the refusal response and secret redaction |
| `test_migrations.py` | upgrade, downgrade, model/migration drift, foreign keys |
| `test_docs.py` | the documentation set exists, and its relative links and table-of-contents anchors resolve |

Frontend:

```bash
cd frontend
npm run typecheck
npm run build
```

---

## Project layout

See [docs/architecture.md](docs/architecture.md) for the module-by-module walkthrough.

---

## Documentation

| Document | Contents |
|---|---|
| [SETUP.md](SETUP.md) | requirements, scripted and manual setup, running it, troubleshooting |
| [docs/api.md](docs/api.md) | every endpoint, with request and response shapes |
| [docs/data_sources.md](docs/data_sources.md) | each source, its legal position, the provider response contract, credentials |
| [docs/methodology.md](docs/methodology.md) | the calculations, the factor model, the calibration, the learning loop |
| [docs/architecture.md](docs/architecture.md) | module responsibilities and the data model |
| [docs/limitations.md](docs/limitations.md) | what this platform cannot tell you |

---

## Limitations

Read [docs/limitations.md](docs/limitations.md) before using any number from this
platform. The short version:

- **No exchange API.** NSE and BSE publish IPO data for human readers; neither offers a
  free public API for it and their terms do not permit automated retrieval. Data arrives
  by manual entry, CSV, document extraction, or a licensed feed you configure.
- **Accuracy needs history.** Until verified outcomes accumulate, the platform publishes
  no gain estimate and reports no accuracy. That is intended.
- **Interval calibration is sample-size dependent.** On small samples observed coverage
  can sit well below the stated level. The learning dashboard shows both figures side by
  side and flags a gap above ten percentage points.
- **Factor weights are a starting configuration**, carried as
  `empirically_validated = false` until a backtest justifies them.
- **Charge and tax rates are assumptions** that change with budgets and circulars.

This is an analysis tool. It is not investment advice.
