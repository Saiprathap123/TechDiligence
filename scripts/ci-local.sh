#!/usr/bin/env bash
# Runs, on this machine, every step CI runs, plus the commit-message rule. Run it before every
# push; a push should never be the first time a check runs.
#
#   scripts/ci-local.sh           everything, including the browser suite (about 5 minutes)
#   scripts/ci-local.sh --fast    skip the browser suite
#
# Needs Docker running. It uses its own throwaway Postgres (container techdiligence-test-local on the
# first free port of 55432, 15432, 25432..., password kept in .git/ci-local-password), never your
# development database.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

fast=false
[ "${1:-}" = "--fast" ] && fast=true
step() { printf '\n=== %s\n' "$1"; }

step "commit messages: no co-author or tool attribution lines"
base=$(git merge-base HEAD origin/main 2>/dev/null || git rev-parse origin/main)
if git log "$base..HEAD" --format=%B | grep -iE "^co-authored-by:|generated with" >/dev/null; then
  echo "A commit in $base..HEAD has a co-author or attribution line:"
  git log "$base..HEAD" --format='%h %s' | while read -r sha subject; do
    git log -1 --format=%B "$sha" | grep -iqE "^co-authored-by:|generated with" && echo "  $sha $subject"
  done
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  echo "Docker is not running. Start Docker Desktop, wait until it is ready, and run this again."
  echo "(The database and browser suites need a real Postgres; nothing is skipped silently.)"
  exit 2
fi

NAME=techdiligence-test-local
PWFILE=.git/ci-local-password
[ -f "$PWFILE" ] || { python -c "import secrets; print(secrets.token_urlsafe(24))" > "$PWFILE"; docker rm -f "$NAME" >/dev/null 2>&1 || true; }
PW=$(cat "$PWFILE")
psql_in() { PGPASSWORD="$PW" docker exec --env PGPASSWORD "$NAME" psql -h 127.0.0.1 -p 5432 -U postgres -v ON_ERROR_STOP=1 -qtA "$@"; }

step "test database"
if docker ps --format '{{.Names}}' | grep -qx "$NAME"; then
  PORT=$(docker port "$NAME" 5432/tcp | head -1 | sed 's/.*://')
else
  docker rm -f "$NAME" >/dev/null 2>&1 || true
  PORT=""
  # Windows reserves ranges of ports for itself and they change after a restart, so a fixed port
  # can stop binding. Take the first of these that does.
  for candidate in 55432 15432 25432 35432 45432; do
    if docker run --detach --name "$NAME" --env POSTGRES_PASSWORD="$PW" --env POSTGRES_DB=techdiligence_test \
        --publish "127.0.0.1:$candidate:5432" postgres:17-alpine >/dev/null 2>&1; then
      PORT=$candidate
      break
    fi
    docker rm -f "$NAME" >/dev/null 2>&1 || true
  done
  [ -n "$PORT" ] || { echo "Could not bind any of the test database ports."; exit 3; }
fi
for _ in $(seq 1 60); do
  psql_in -d techdiligence_test -c "SELECT 1" >/dev/null 2>&1 && break
  sleep 1
done
psql_in -d techdiligence_test -c "SELECT 1" >/dev/null
psql_in -d techdiligence_test -c "SELECT 1 FROM pg_database WHERE datname='techdiligence_browser_test'" | grep -q 1 \
  || psql_in -d techdiligence_test -c "CREATE DATABASE techdiligence_browser_test"
for db in techdiligence_test techdiligence_browser_test; do
  # The browser roles CI simulates, so the lock-down tests mean something.
  psql_in -d "$db" -c "DO \$\$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN CREATE ROLE anon NOLOGIN; END IF; IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF; END \$\$; ALTER DEFAULT PRIVILEGES GRANT ALL ON TABLES TO anon, authenticated;"
done
export POSTGRES_PASSWORD="$PW"
export TEST_DATABASE_URL="postgresql+psycopg://postgres:$PW@127.0.0.1:$PORT/techdiligence_test"

step "backend: lockfile"
uv sync --project backend --locked
step "backend: ruff"
uv run --project backend ruff check backend
step "backend: mypy"
(cd backend && uv run mypy src)
step "backend: pytest (real Postgres)"
uv run --project backend pytest backend/tests -q
step "backend: pip-audit"
# orjson 3.13.0 has four advisories with no fixed release yet. Nothing we run calls orjson on
# user data: it is imported only by LangSmith tracing (off), the LangGraph Store and the LangGraph
# SDK client (neither used). Remove these ignores once orjson publishes a fix.
uv run --project backend pip-audit --local --ignore-vuln PYSEC-2026-4403 --ignore-vuln PYSEC-2026-4404 --ignore-vuln PYSEC-2026-4405 --ignore-vuln PYSEC-2026-4406
step "compose file"
docker compose config --quiet

step "web: lint, typecheck, build, audit"
(cd apps/web && npm run lint && npm run typecheck && npm run build && npm audit --audit-level=high)
git checkout -- apps/web/next-env.d.ts 2>/dev/null || true  # the build rewrites this generated file

if [ "$fast" = false ]; then
  step "web: browser suite (real Postgres)"
  export TEST_DATABASE_URL="postgresql+psycopg://postgres:$PW@127.0.0.1:$PORT/techdiligence_browser_test"
  (cd apps/web && npx playwright install chromium >/dev/null && npm run test:e2e)
  git checkout -- apps/web/next-env.d.ts 2>/dev/null || true
fi

printf '\nAll CI checks passed locally.\n'
