# Setup and running

Everything needed to get the IPO Intelligence platform running, what each requirement is
for, and what to do when a step fails.

Two ways in. **Docker** is one command and needs nothing installed but Docker itself.
**Local** gives you the CLI, the test suite and hot reload, and needs a specific Python
version — read [Requirements](#requirements) before installing anything.

- [Quick start](#quick-start)
- [Requirements](#requirements)
- [Automated setup](#automated-setup)
- [Manual setup, step by step](#manual-setup-step-by-step)
- [Running it](#running-it)
- [First run: what you should see](#first-run-what-you-should-see)
- [Exercising the full pipeline](#exercising-the-full-pipeline)
- [Configuration](#configuration)
- [Everyday commands](#everyday-commands)
- [Tests](#tests)
- [Troubleshooting](#troubleshooting)
- [Uninstalling](#uninstalling)

---

## Quick start

**Docker** — nothing else to install:

```bash
cp .env.example .env     # then set POSTGRES_PASSWORD
docker compose up --build
```

API and interactive docs at <http://localhost:8000/docs>, dashboard at
<http://localhost:3000>. Migrations run in the `migrate` service before the API starts.

**Local, Windows** — the script installs what is missing, then prepares both halves:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Check   # report only
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1          # do it
```

**Local, Linux or macOS** (and WSL):

```bash
bash scripts/setup.sh --check
bash scripts/setup.sh
```

Both default to a SQLite file database, so no database server is needed.

---

## Requirements

### What you must have

| Requirement | Version | Why, and what breaks without it |
|---|---|---|
| **Python** | **3.10, 3.11 or 3.12** | The backend. See the version note below — this range is narrow and it matters. |
| **Node.js** | **20 or newer** | The frontend. Next.js 16 requires a modern runtime. Node 22 is used in the container; Node 24 is verified working. |
| **npm** | ships with Node | `npm ci` installs from `package-lock.json`. |
| Disk | ~1 GB | measured on this setup: 467 MB for `backend/.venv` (numpy, pandas, scikit-learn and PyMuPDF dominate), 389 MB for `frontend/node_modules`, plus 51 MB for a built `frontend/.next`. |

**The Python version range is a hard constraint, not caution.** The pinned
`numpy==2.1.3`, `pandas==2.2.3`, `scikit-learn==1.6.0` and `PyMuPDF==1.25.1` in
[backend/requirements.txt](backend/requirements.txt) publish no wheels for Python 3.13 or
3.14. On a newer interpreter pip falls back to building them from source and fails without
a full C toolchain. The floor is 3.10 because
[backend/app/core/enums.py](backend/app/core/enums.py) backports `StrEnum` only that far.

If `python --version` reports 3.13 or newer, that does not mean you must downgrade
anything. Install a 3.12 alongside it and point the setup script at it with `-PythonExe`
(PowerShell) or `--python` (shell); both scripts also find a registered 3.10-3.12 on their
own through the `py` launcher.

### What you may want

| Requirement | When you need it | Notes |
|---|---|---|
| **Docker** + Compose v2 | the Docker path | the only prerequisite for that path |
| **PostgreSQL 16** | a production-shaped local database | optional. SQLite runs the whole platform, including migrations and the ML pipeline |
| **Git** | cloning | not needed if you already have the tree |

### What is *not* required

- **No API keys, no credentials, no network access.** Every network adapter ships
  disabled (`ALLOW_NETWORK_ADAPTERS=false`, and all three providers default to `none`).
  Manual entry, CSV import and PDF extraction work with no configuration at all. See
  [docs/data_sources.md](docs/data_sources.md) for why.
- **No Redis**, despite the `redis` service in `docker-compose.yml` and `REDIS_URL` in
  `.env.example`. Nothing in `backend/app` imports a Redis client today; the service is
  reserved for a future queue. Removing it from the compose file costs nothing.
- **No GPU.** The ML pipeline is scikit-learn on tabular data.

### Python packages

Installed for you by the scripts, or by `pip install -r backend/requirements-dev.txt`.
Pinned exactly; `requirements-dev.txt` includes `requirements.txt` and adds the test
runner.

| Package | Role |
|---|---|
| `fastapi`, `uvicorn[standard]`, `python-multipart`, `orjson` | the API, its server, file uploads, JSON |
| `pydantic`, `pydantic-settings` | request and response schemas, settings from `.env` |
| `SQLAlchemy`, `alembic`, `psycopg[binary]` | ORM, migrations, the PostgreSQL driver |
| `pandas`, `numpy`, `scikit-learn` | the dataset builder, the trainer, the backtest |
| `PyMuPDF`, `pdfplumber` | RHP and DRHP text extraction, with pdfplumber as the fallback |
| `APScheduler` | the scheduled jobs in the separate scheduler process |
| `httpx` | the HTTP provider adapter, and the API test client |
| `python-dateutil` | date parsing in CSV import |
| `pytest`, `pytest-asyncio` | the 252-test suite |

`psycopg[binary]` ships a compiled driver, so **no local PostgreSQL client or `libpq` is
needed** even when you do point the platform at a Postgres server.

### Node packages

| Package | Role |
|---|---|
| `next`, `react`, `react-dom` | the app-router frontend, server-rendered |
| `recharts` | every chart |
| `tailwindcss`, `postcss`, `autoprefixer` | styling |
| `typescript`, `@types/*` | `npm run typecheck` |

---

## Automated setup

Both scripts do the same three things, print every system-level command before running it,
and ask before installing anything unless you pass `-Yes` / `--yes`:

1. **Prerequisites.** Find or install a Python in 3.10-3.12 and Node 20+ (winget on
   Windows; apt, dnf, pacman or brew elsewhere).
2. **Backend.** Create `backend/.venv`, install the pinned dependencies, write `.env`,
   run `alembic upgrade head`, record the starting factor weights.
3. **Frontend.** `npm ci` from the lockfile.

They are idempotent. An existing venv, `.env` or `node_modules` is left alone unless you
pass `-Recreate` / `--recreate`, and neither script ever drops a database.

### Options

| PowerShell | Shell | Effect |
|---|---|---|
| `-Check` | `--check` | report what is installed and what is missing, change nothing |
| `-Mode docker` | `--mode docker` | only check Docker and write a compose-shaped `.env` |
| `-Database postgres` | `--db postgres` | write a PostgreSQL URL instead of SQLite |
| `-InstallPostgres` | `--install-postgres` | also install the server for that |
| `-PythonExe <path>` | `--python <path>` | build the venv from a specific interpreter |
| `-Recreate` | `--recreate` | rebuild the venv and reinstall `node_modules` |
| `-SkipSystem` | `--skip-system` | never install a system tool; missing ones become errors |
| `-SkipFrontend` | `--skip-frontend` | backend only |
| `-RunTests` | `--run-tests` | finish with the backend suite and the frontend typecheck (~8 min) |
| `-Yes` | `--yes` | assume yes at every install prompt; for CI |

`scripts/setup.sh` is the Linux and macOS installer. Run inside Git Bash or MSYS on
Windows it stops and points at the PowerShell script, because it would otherwise build a
`.venv/bin` layout that Windows cannot use. Inside WSL it is the correct script.

---

## Manual setup, step by step

Equivalent to what the scripts do, if you would rather drive it yourself.

### 1. Backend

```bash
cd backend
python -m venv .venv                 # must be a 3.10-3.12 interpreter
.venv/Scripts/activate               # Windows
# source .venv/bin/activate          # macOS, Linux
pip install --upgrade pip wheel
pip install -r requirements-dev.txt
```

Verify the interpreter before installing anything heavy:

```bash
python -c "import sys; print(sys.version)"
```

### 2. Configuration

```bash
cd ..
cp .env.example .env
```

Then set `DATABASE_URL`. For SQLite use an **absolute** path, so commands run from the
repository root and from `backend/` reach the same file:

```ini
DATABASE_URL=sqlite+pysqlite:///C:/path/to/ipo_intelligence/data/ipo.db
```

Settings are read from `<repo>/.env` and `<repo>/backend/.env`, and a real environment
variable wins over both. Unknown keys are ignored, so `.env.example` can carry
compose-only values like `POSTGRES_PASSWORD`.

### 3. Schema and starting weights

From `backend/`, with `PYTHONPATH` set to `.` — Alembic reads the URL from settings, not
from `alembic.ini`:

```bash
export PYTHONPATH=.                  # $env:PYTHONPATH = "." in PowerShell
alembic upgrade head
python manage.py seed-weights
```

`seed-weights` writes 7 rows. They carry `empirically_validated = false` deliberately; see
[docs/limitations.md](docs/limitations.md).

### 4. Frontend

```bash
cd ../frontend
npm ci                               # npm install if you have no lockfile
```

---

## Running it

Two processes, two shells.

**Backend**, from `backend/`:

```bash
export PYTHONPATH=.
uvicorn app.main:app --reload --port 8000
```

**Frontend**, from `frontend/`:

```bash
export NEXT_PUBLIC_API_BASE=http://localhost:8000/api/v1
npm run dev
```

| URL | What |
|---|---|
| <http://localhost:8000/health> | liveness, used by the container healthcheck |
| <http://localhost:8000/docs> | interactive OpenAPI docs |
| <http://localhost:8000/api/v1/ipos> | the issue list |
| <http://localhost:3000> | the dashboard |

The frontend reads `INTERNAL_API_BASE` first, then `NEXT_PUBLIC_API_BASE`, then
`http://localhost:8000/api/v1`. The split exists because server components call the API
over the container network while the browser calls it over the published port.

**Scheduled jobs are off by default** (`ENABLE_SCHEDULER=false`). Every job is also a CLI
command, so you never need the scheduler in development:

```bash
python manage.py run-job generate_predictions
```

Jobs: `discover_ipos`, `refresh_subscriptions`, `refresh_market_data`, `refresh_gmp`,
`fetch_listing_results`, `generate_predictions`, `learning_cycle`. The ones that fetch do
nothing while the network adapters are disabled, which is the default.

In Docker the scheduler is its own service so API replicas can scale without duplicating
jobs. **Exactly one instance of it may run.**

---

## First run: what you should see

A correctly installed platform looks empty, and refuses to predict. That is the design,
not a broken setup.

```bash
curl http://localhost:8000/health
# {"status":"ok"}

curl "http://localhost:8000/api/v1/ipos?limit=1"
# {"total":0,"limit":1,"offset":0,"items":[],"status_counts":{}}
```

Ask for the calibration on an empty database and it tells you exactly what is missing:

```bash
cd backend && PYTHONPATH=. python manage.py calibration
```

```json
"unavailable_reason": "Only 0 verified listing outcome(s) with a composite score are
available; 30 are required before a score can be mapped to a gain percentage."
```

Enter an issue and ask for a prediction and you get the full analysis plus

> Insufficient verified evidence to generate a reliable listing gain estimate.

until verified listing history exists. [docs/limitations.md](docs/limitations.md) lists
every gate; [README.md](README.md) shows the ingest payloads for loading real data.

---

## Exercising the full pipeline

To see calibration, backtest, training and the learning loop actually work before you have
real history, generate fixtures. **Every record is stamped as synthetic and describes no
real company — use a throwaway database.**

```bash
cd backend
export PYTHONPATH=.
export DATABASE_URL="sqlite+pysqlite:///C:/tmp/ipo-demo.db"
alembic upgrade head
python manage.py seed-weights
python manage.py seed-synthetic --count 180
python manage.py calibration
python manage.py backtest
python manage.py train
```

Measured on this setup, 180 fixtures, SQLite, Python 3.10:

| Step | Time | Result |
|---|---|---|
| `seed-synthetic --count 180` | ~15 s | 180 listed issues with verified outcomes |
| `calibration` | <2 s | `mode: score_regression`, `n_observations: 180`, `r_squared: 0.481` |
| `backtest` | ~5 s | 150 evaluated, 30 skipped, MAE 8.38, interval coverage 0.82 against a nominal 0.80 |
| `train` | ~15 s | `gradient_boosting` promoted, held-out MAE 7.567 |

Your numbers will differ if the fixture seed or count changes. The point of the run is
that each stage reports its own gates rather than silently succeeding.

---

## Configuration

Full annotated list in [.env.example](.env.example). The ones that matter:

| Variable | Default | Notes |
|---|---|---|
| `DATABASE_URL` | a local Postgres URL | the only setting you normally must change |
| `CORS_ORIGINS` | `http://localhost:3000` | comma-separated. The dashboard breaks if the frontend's origin is absent |
| `ENABLE_SCHEDULER` | `false` | leave off locally; run jobs through the CLI |
| `ALLOW_NETWORK_ADAPTERS` | `false` | the master switch. No adapter makes an outbound call while this is false |
| `MIN_EVIDENCE_COMPLETENESS` | `0.55` | the refusal floor. **Lowering it buys predictions by lowering the standard** |
| `MIN_TRAINING_OBSERVATIONS` | `100` | verified outcomes before an ML model may train at all |
| `ML_PROMOTION_MIN_MAE_GAIN` | `0.5` | points of MAE a model must win by to be promoted |
| `UPLOAD_DIR`, `ARTIFACT_DIR` | `./data/uploads`, `./data/models` | created on startup; model artifacts are hash-checked |
| `NEXT_PUBLIC_API_BASE` | `http://localhost:8000/api/v1` | baked in at frontend **build** time, so a change needs a rebuild |

Secrets are redacted from the `/sources` response; a test covers that.

---

## Everyday commands

All from `backend/` with `PYTHONPATH=.`:

| Command | What it does |
|---|---|
| `python manage.py sources` | adapters, their capabilities, and what is configured |
| `python manage.py calibration` | the current score-to-gain mapping, or why there is none |
| `python manage.py predict <slug>` | one prediction, or the stated refusal |
| `python manage.py backtest --include-points` | walk-forward accuracy |
| `python manage.py gmp-contribution` | whether the unofficial signal beats the baseline |
| `python manage.py train` | train, promote only if the gate is met |
| `python manage.py learn` | the full learning cycle |
| `python manage.py run-job <name>` | run one scheduled job now |
| `python manage.py seed-synthetic --count N` | marked synthetic fixtures |
| `python manage.py create-tables` | dev shortcut; prefer `alembic upgrade head` |
| `python manage.py drop-tables` | destructive. Never point it at a database holding real issues |

---

## Tests

```bash
cd backend && export PYTHONPATH=.
python -m pytest                     # 252 tests, about 7 minutes
python -m pytest tests/test_calculations.py tests/test_analysis.py   # fast subset
python -m pytest tests/test_docs.py  # documentation links and anchors, seconds
```

The suite needs no database server: it builds SQLite databases per test. `test_migrations.py`
runs the migrations up and down and fails on drift between the models and the migration.

Frontend:

```bash
cd frontend
npm run typecheck
npm run build
```

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| pip tries to compile numpy, pandas or PyMuPDF and fails | the venv is on Python 3.13 or 3.14, which the pins have no wheels for | rebuild the venv from a 3.10-3.12 interpreter: `setup.ps1 -Recreate -PythonExe <path>` |
| `ModuleNotFoundError: No module named 'app'` | `PYTHONPATH` is not `.`, or you are not in `backend/` | `cd backend` and set `PYTHONPATH=.`; `pytest.ini` sets it for tests only |
| `alembic upgrade head` targets the wrong database | `DATABASE_URL` is unset or points elsewhere. `alembic.ini` has no URL — it comes from settings | check `python -c "from app.core.config import settings; print(settings.database_url)"` |
| Two different SQLite files appear | a *relative* SQLite path resolves against the current directory | use an absolute path in `DATABASE_URL` |
| `connection refused` on 5432 | no PostgreSQL server | start it, or switch to SQLite |
| Dashboard renders but every panel errors | the API is down, or its origin is not in `CORS_ORIGINS` | start the API; add the frontend origin |
| Dashboard still calls the wrong API host | `NEXT_PUBLIC_API_BASE` is compiled into the build | rebuild after changing it |
| `address already in use` on 8000 or 3000 | something else holds the port | `uvicorn ... --port 8001`, or `npx next dev -p 3001` (the `dev` script hard-codes 3000) |
| Every prediction is a refusal | fewer than 30 verified outcomes, completeness under 0.55, or a critical input missing | expected. The response names the reason; see [docs/limitations.md](docs/limitations.md) |
| Predictions appear but barely move with the analysis | the calibration fell back to the historical mean (under 40 outcomes, or R² under 0.02) | check `mode` and `r_squared` in `manage.py calibration` |
| No accuracy figures although results are loaded | a result is only verified from an `exchange_nse` or `exchange_bse` source | re-ingest the outcome with an exchange source |
| PDF extraction returns nothing | the prospectus is scanned, so it has no text layer | enter those figures manually |
| `winget` not found on Windows | older Windows, or App Installer missing | install Python and Node by hand, then `setup.ps1 -SkipSystem` |
| `setup.sh` says it is the wrong installer | it was run in Git Bash or MSYS on Windows | use `scripts/setup.ps1`, or run it inside WSL |
| `npm ci` fails on a lockfile mismatch | `package.json` changed without the lockfile | `npm install` once, commit the lockfile |
| Docker: the API restarts in a loop | the `migrate` service failed, usually an unset `POSTGRES_PASSWORD` | `docker compose logs migrate`, set the password in `.env`, `docker compose up --build` |

---

## Uninstalling

Nothing is installed outside the repository except the system tools you approved.

```bash
rm -rf backend/.venv frontend/node_modules frontend/.next
rm -f .env data/ipo.db
```

Docker: `docker compose down -v` also removes the `db_data` and `app_data` volumes, and
with them every row you entered.
