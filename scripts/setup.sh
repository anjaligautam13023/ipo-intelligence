#!/usr/bin/env bash
# Installs everything needed to run the IPO Intelligence platform on Linux or macOS,
# then prepares the backend and frontend.
#
# Three stages, each skippable:
#   1. Prerequisites  - a compatible Python, Node.js, optionally Docker or PostgreSQL,
#                       through apt / dnf / pacman / brew. Every system install prints
#                       the exact command first and asks, unless --yes is passed.
#   2. Backend        - venv, pinned dependencies, .env, Alembic schema, factor weights.
#   3. Frontend       - npm dependencies.
#
# Idempotent: an existing venv, .env or node_modules is left alone unless --recreate is
# passed. It never drops a database.
#
# Usage:
#   scripts/setup.sh [--check] [--mode local|docker] [--db sqlite|postgres]
#                    [--python /path/to/python3.12] [--recreate] [--skip-system]
#                    [--skip-frontend] [--install-postgres] [--run-tests] [--yes]

set -euo pipefail

# --------------------------------------------------------------------------------------
# Versions this project is known to work with.
#
# The Python ceiling is not caution: the pinned numpy, pandas, scikit-learn and PyMuPDF
# releases in backend/requirements.txt publish no wheels for 3.13 or 3.14, so pip falls
# back to building them from source. 3.10 is the floor because app/core/enums.py
# backports StrEnum only that far.
# --------------------------------------------------------------------------------------
PY_MIN_MINOR=10
PY_MAX_MINOR=12
PY_CANDIDATES=(python3.12 python3.11 python3.10 python3 python)
NODE_MIN_MAJOR=20

MODE=local
DB=sqlite
PYTHON_EXE=""
DO_CHECK=0
DO_RECREATE=0
SKIP_SYSTEM=0
SKIP_FRONTEND=0
INSTALL_POSTGRES=0
RUN_TESTS=0
ASSUME_YES=0

while [ $# -gt 0 ]; do
  case "$1" in
    --check) DO_CHECK=1 ;;
    --mode) MODE="${2:?--mode needs a value}"; shift ;;
    --db) DB="${2:?--db needs a value}"; shift ;;
    --python) PYTHON_EXE="${2:?--python needs a path}"; shift ;;
    --recreate) DO_RECREATE=1 ;;
    --skip-system) SKIP_SYSTEM=1 ;;
    --skip-frontend) SKIP_FRONTEND=1 ;;
    --install-postgres) INSTALL_POSTGRES=1 ;;
    --run-tests) RUN_TESTS=1 ;;
    --yes|-y) ASSUME_YES=1 ;;
    -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

case "$MODE" in local|docker) ;; *) echo "--mode must be local or docker" >&2; exit 2 ;; esac
case "$DB" in sqlite|postgres) ;; *) echo "--db must be sqlite or postgres" >&2; exit 2 ;; esac

# This script builds a POSIX venv layout (.venv/bin/python). On Windows, Git Bash and
# MSYS run it happily but the venv lands in .venv/Scripts, so hand over to the
# PowerShell script rather than half-prepare the tree.
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*)
    cat >&2 <<'WRONGSHELL'
This is the Linux and macOS installer. On Windows, run the PowerShell one instead:

    powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Check
    powershell -ExecutionPolicy Bypass -File scripts\setup.ps1

(WSL is a Linux environment, so this script is the right one inside WSL.)
WRONGSHELL
    exit 2
    ;;
esac

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND_DIR="$REPO_ROOT/backend"
FRONTEND_DIR="$REPO_ROOT/frontend"
VENV_DIR="$BACKEND_DIR/.venv"
VENV_PY="$VENV_DIR/bin/python"
ENV_FILE="$REPO_ROOT/.env"
ENV_EXAMPLE="$REPO_ROOT/.env.example"

PROBLEMS=0

if [ -t 1 ]; then
  C_CYAN=$'\033[36m'; C_GREEN=$'\033[32m'; C_YELLOW=$'\033[33m'
  C_RED=$'\033[31m'; C_GREY=$'\033[90m'; C_OFF=$'\033[0m'
else
  C_CYAN=""; C_GREEN=""; C_YELLOW=""; C_RED=""; C_GREY=""; C_OFF=""
fi

step() { printf '\n%s==> %s%s\n' "$C_CYAN" "$1" "$C_OFF"; }
ok()   { printf '    %s[ok]   %s%s\n' "$C_GREEN" "$1" "$C_OFF"; }
info() { printf '    %s...    %s%s\n' "$C_GREY" "$1" "$C_OFF"; }
warn() { printf '    %s[warn] %s%s\n' "$C_YELLOW" "$1" "$C_OFF"; }
bad()  { printf '    %s[miss] %s%s\n' "$C_RED" "$1" "$C_OFF"; PROBLEMS=$((PROBLEMS + 1)); }

have() { command -v "$1" >/dev/null 2>&1; }

confirm() {
  [ "$ASSUME_YES" -eq 1 ] && return 0
  printf '    %s [y/N] ' "$1"
  read -r answer || answer=""
  [ "$answer" = "y" ] || [ "$answer" = "Y" ]
}

detect_package_manager() {
  if have apt-get; then echo apt
  elif have dnf; then echo dnf
  elif have pacman; then echo pacman
  elif have brew; then echo brew
  else echo none
  fi
}

PKG_MANAGER="$(detect_package_manager)"

# Package names differ per manager, so each tool maps to a command per manager.
install_system() {
  local label="$1" apt_pkgs="$2" dnf_pkgs="$3" pacman_pkgs="$4" brew_pkgs="$5"
  if [ "$SKIP_SYSTEM" -eq 1 ]; then
    bad "$label is missing and --skip-system was passed. Install it yourself."
    return 1
  fi
  local cmd=""
  case "$PKG_MANAGER" in
    apt)    cmd="sudo apt-get update && sudo apt-get install -y $apt_pkgs" ;;
    dnf)    cmd="sudo dnf install -y $dnf_pkgs" ;;
    pacman) cmd="sudo pacman -S --needed --noconfirm $pacman_pkgs" ;;
    brew)   cmd="brew install $brew_pkgs" ;;
    none)   bad "$label is missing and no supported package manager was found."; return 1 ;;
  esac
  printf '    %swould run: %s%s\n' "$C_YELLOW" "$cmd" "$C_OFF"
  if ! confirm "Install $label now?"; then
    bad "$label was not installed."
    return 1
  fi
  bash -c "$cmd"
}

python_version() {
  "$1" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null || true
}

python_supported() {
  local v="$1"
  [ -n "$v" ] || return 1
  local major minor
  major="${v%%.*}"
  minor="${v#*.}"; minor="${minor%%.*}"
  [ "$major" = "3" ] || return 1
  [ "$minor" -ge "$PY_MIN_MINOR" ] && [ "$minor" -le "$PY_MAX_MINOR" ]
}

find_python() {
  if [ -n "$PYTHON_EXE" ]; then
    local v; v="$(python_version "$PYTHON_EXE")"
    if python_supported "$v"; then echo "$PYTHON_EXE"; return 0; fi
    echo "--python $PYTHON_EXE reports '$v', outside 3.$PY_MIN_MINOR-3.$PY_MAX_MINOR" >&2
    return 1
  fi

  if [ -x "$VENV_PY" ]; then
    local v; v="$(python_version "$VENV_PY")"
    if python_supported "$v"; then echo "$VENV_PY"; return 0; fi
    warn "existing venv is Python $v, outside the supported range; pass --recreate"
  fi

  local candidate v
  for candidate in "${PY_CANDIDATES[@]}"; do
    if have "$candidate"; then
      v="$(python_version "$(command -v "$candidate")")"
      if python_supported "$v"; then command -v "$candidate"; return 0; fi
    fi
  done
  return 1
}

resolve_python() {
  local found
  if found="$(find_python)"; then
    ok "Python $(python_version "$found") at $found"
    echo "$found"
    return 0
  fi
  warn "no Python between 3.$PY_MIN_MINOR and 3.$PY_MAX_MINOR found"
  if install_system "Python 3.12" \
      "python3.12 python3.12-venv python3.12-dev build-essential" \
      "python3.12 python3.12-devel gcc" \
      "python" \
      "python@3.12"; then
    if found="$(find_python)"; then
      ok "Python $(python_version "$found") at $found"
      echo "$found"
      return 0
    fi
  fi
  return 1
}

resolve_node() {
  if have node; then
    local v major
    v="$(node --version)"; v="${v#v}"
    major="${v%%.*}"
    if [ "$major" -ge "$NODE_MIN_MAJOR" ]; then
      ok "Node $v at $(command -v node)"
      if have npm; then ok "npm $(npm --version)"; else bad "npm is not on PATH although node is."; return 1; fi
      return 0
    fi
    warn "Node $v is older than the required $NODE_MIN_MAJOR"
  else
    warn "Node.js not found"
  fi
  if install_system "Node.js" "nodejs npm" "nodejs npm" "nodejs npm" "node"; then
    if have node; then ok "Node $(node --version)"; return 0; fi
  fi
  warn "a distribution's nodejs package is often older than $NODE_MIN_MAJOR; nvm or"
  warn "https://nodejs.org is the reliable route if the version above is too old"
  return 1
}

write_env_file() {
  local database_url="$1"
  if [ -f "$ENV_FILE" ] && [ "$DO_RECREATE" -eq 0 ]; then
    ok ".env already exists, left untouched"
    grep -m1 '^DATABASE_URL=' "$ENV_FILE" 2>/dev/null | sed 's/^/    ...    it sets /' || true
    return 0
  fi
  [ -f "$ENV_EXAMPLE" ] || { echo ".env.example is missing from $REPO_ROOT" >&2; exit 1; }
  sed "s|^DATABASE_URL=.*|DATABASE_URL=$database_url|" "$ENV_EXAMPLE" > "$ENV_FILE"
  ok "wrote .env with DATABASE_URL=$database_url"
  if [ "$DB" = "postgres" ]; then
    warn "set POSTGRES_PASSWORD in .env before using the Docker compose stack"
  fi
}

printf '\nIPO Intelligence - setup\n'
printf 'repository: %s\n' "$REPO_ROOT"
printf 'mode: %s    database: %s    package manager: %s\n' "$MODE" "$DB" "$PKG_MANAGER"

# ======================================================================================
# Report only
# ======================================================================================

if [ "$DO_CHECK" -eq 1 ]; then
  step "Checking prerequisites only (nothing will be installed or changed)"
  if found="$(find_python 2>/dev/null)"; then
    ok "Python $(python_version "$found") at $found"
  else
    bad "no Python 3.$PY_MIN_MINOR-3.$PY_MAX_MINOR"
  fi
  if have node; then
    nv="$(node --version)"; nv="${nv#v}"
    if [ "${nv%%.*}" -ge "$NODE_MIN_MAJOR" ]; then ok "Node $nv"; else bad "Node $nv is older than $NODE_MIN_MAJOR"; fi
  else
    bad "Node.js"
  fi
  for tool in npm git docker psql; do
    if have "$tool"; then ok "$tool at $(command -v "$tool")"; else info "$tool not found (only needed for some paths)"; fi
  done
  [ -x "$VENV_PY" ] && ok "backend venv present" || info "backend venv not created yet"
  [ -d "$FRONTEND_DIR/node_modules" ] && ok "frontend node_modules present" || info "frontend dependencies not installed yet"
  [ -f "$ENV_FILE" ] && ok ".env present" || info ".env not created yet"
  printf '\n'
  if [ "$PROBLEMS" -eq 0 ]; then
    printf '%sReady to run setup.%s\n' "$C_GREEN" "$C_OFF"
  else
    printf '%s%d prerequisite(s) missing; run without --check to install them.%s\n' "$C_YELLOW" "$PROBLEMS" "$C_OFF"
  fi
  exit 0
fi

# ======================================================================================
# Docker path
# ======================================================================================

if [ "$MODE" = "docker" ]; then
  step "Docker mode"
  if ! have docker; then
    warn "Docker not found"
    install_system "Docker" "docker.io docker-compose-plugin" "docker docker-compose-plugin" "docker docker-compose" "docker" || {
      echo "Docker is required for --mode docker." >&2; exit 1; }
  else
    ok "docker at $(command -v docker)"
  fi
  write_env_file "postgresql+psycopg://ipo:ipo@db:5432/ipo_intelligence"
  printf '\nNext:\n'
  printf '    1. Edit .env and set POSTGRES_PASSWORD.\n'
  printf '    2. docker compose up --build\n'
  printf '    3. API http://localhost:8000/docs    Dashboard http://localhost:3000\n'
  exit 0
fi

# ======================================================================================
# Prerequisites
# ======================================================================================

step "Prerequisites"
PYTHON="$(resolve_python)" || { echo "A supported Python interpreter is required. Nothing further was changed." >&2; exit 1; }

NODE_READY=1
if [ "$SKIP_FRONTEND" -eq 0 ]; then
  resolve_node || NODE_READY=0
  [ "$NODE_READY" -eq 1 ] || warn "continuing with the backend only"
fi

if [ "$DB" = "postgres" ] && [ "$INSTALL_POSTGRES" -eq 1 ] && ! have psql; then
  install_system "PostgreSQL" "postgresql postgresql-contrib" "postgresql-server" "postgresql" "postgresql@16" || true
fi

# ======================================================================================
# Backend
# ======================================================================================

step "Backend virtual environment"
if [ "$DO_RECREATE" -eq 1 ] && [ -d "$VENV_DIR" ]; then
  info "removing $VENV_DIR"
  rm -rf "$VENV_DIR"
fi

if [ -x "$VENV_PY" ]; then
  ok "venv already at $VENV_DIR"
else
  info "$PYTHON -m venv backend/.venv"
  "$PYTHON" -m venv "$VENV_DIR"
  ok "created $VENV_DIR"
fi

VENV_VERSION="$(python_version "$VENV_PY")"
python_supported "$VENV_VERSION" || {
  echo "The venv interpreter is Python $VENV_VERSION, outside 3.$PY_MIN_MINOR-3.$PY_MAX_MINOR. Re-run with --recreate." >&2
  exit 1; }
ok "venv runs Python $VENV_VERSION"

step "Backend dependencies"
info "pip install --upgrade pip wheel"
"$VENV_PY" -m pip install --upgrade pip wheel
info "pip install -r requirements-dev.txt"
(cd "$BACKEND_DIR" && "$VENV_PY" -m pip install -r requirements-dev.txt)
ok "backend dependencies installed"

step "Configuration"
if [ "$DB" = "sqlite" ]; then
  # An absolute path, so the database is the same file whether a command runs from the
  # repository root or from backend/.
  DATABASE_URL="sqlite+pysqlite:///$REPO_ROOT/data/ipo.db"
else
  DATABASE_URL="postgresql+psycopg://ipo:ipo@localhost:5432/ipo_intelligence"
fi
write_env_file "$DATABASE_URL"

mkdir -p "$REPO_ROOT/data/uploads" "$REPO_ROOT/data/models"
ok "data/uploads and data/models exist"

step "Database schema"
export PYTHONPATH=.
if ! (cd "$BACKEND_DIR" && "$VENV_PY" -m alembic upgrade head); then
  [ "$DB" = "postgres" ] && warn "Could not reach PostgreSQL. Start the server, check DATABASE_URL in .env, then re-run."
  exit 1
fi
ok "schema is at head"
(cd "$BACKEND_DIR" && "$VENV_PY" manage.py seed-weights)
ok "starting factor weights recorded"

# ======================================================================================
# Frontend
# ======================================================================================

if [ "$SKIP_FRONTEND" -eq 0 ] && [ "$NODE_READY" -eq 1 ]; then
  step "Frontend dependencies"
  if [ "$DO_RECREATE" -eq 1 ] && [ -d "$FRONTEND_DIR/node_modules" ]; then
    info "removing node_modules"
    rm -rf "$FRONTEND_DIR/node_modules"
  fi
  if [ -d "$FRONTEND_DIR/node_modules" ]; then
    ok "node_modules already present"
  elif [ -f "$FRONTEND_DIR/package-lock.json" ]; then
    info "npm ci"
    (cd "$FRONTEND_DIR" && npm ci)
    ok "frontend dependencies installed from the lockfile"
  else
    info "npm install"
    (cd "$FRONTEND_DIR" && npm install)
    ok "frontend dependencies installed"
  fi
fi

# ======================================================================================
# Optional verification
# ======================================================================================

if [ "$RUN_TESTS" -eq 1 ]; then
  step "Backend test suite (about 8 minutes)"
  (cd "$BACKEND_DIR" && "$VENV_PY" -m pytest)
  ok "backend suite passed"
  if [ "$SKIP_FRONTEND" -eq 0 ] && [ "$NODE_READY" -eq 1 ]; then
    step "Frontend typecheck"
    (cd "$FRONTEND_DIR" && npm run typecheck)
    ok "frontend typecheck passed"
  fi
fi

# ======================================================================================
# What to do next
# ======================================================================================

cat <<'NEXT'

Setup complete.

Start the backend:
    cd backend
    export PYTHONPATH=.
    .venv/bin/python -m uvicorn app.main:app --reload --port 8000

Start the frontend, in a second shell:
    cd frontend
    export NEXT_PUBLIC_API_BASE=http://localhost:8000/api/v1
    npm run dev

The platform refuses to predict until it holds verified listing history, so a fresh
database shows analysis and a stated refusal. To exercise the full pipeline with marked
synthetic fixtures, in a throwaway database:
    .venv/bin/python manage.py seed-synthetic --count 180
    .venv/bin/python manage.py calibration
    .venv/bin/python manage.py backtest

Full instructions and troubleshooting: SETUP.md
NEXT
