#!/usr/bin/env bash
# Runs the browser tests against the synthetic stub, entirely inside containers on a private network.
#
# The stub and Playwright each run in a container on a network created for this run and removed after it.
# Nothing is published to the host and no existing network is joined.
set -Eeuo pipefail

usage() {
  cat <<'USAGE'
Usage: frontend/e2e/run.sh [options] [-- playwright args]

Options:
  --out DIR        where screenshots and traces go (default: frontend/test-results)
  --grep PATTERN   run only the tests whose title matches
  --no-large       skip the large corpus, and with it the scale test
  --timeout SECS   upper bound for the whole run (default 1500)
  --no-build       reuse frontend/dist instead of building it first
  --help           show this text
USAGE
}

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
out="$root/frontend/test-results"
grep_pattern=""
use_large=1
limit=1500
build=1
extra=()

while (($#)); do
  case "$1" in
    --out)
      out="$2"
      shift 2
      ;;
    --grep)
      grep_pattern="$2"
      shift 2
      ;;
    --no-large)
      use_large=0
      shift
      ;;
    --timeout)
      limit="$2"
      shift 2
      ;;
    --no-build)
      build=0
      shift
      ;;
    --help | -h)
      usage
      exit 0
      ;;
    --)
      shift
      extra=("$@")
      break
      ;;
    *)
      echo "run.sh: unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

version="$(node -p "require('$root/frontend/package.json').devDependencies['@playwright/test']")"
playwright_image="mcr.microsoft.com/playwright:v${version}-noble"
python_image="python:3.14-slim"
uv_version="0.13.13"
name="ipm-e2e-$(date +%s)-$$"
containers=()

cleanup() {
  local status=$?
  trap - EXIT INT TERM
  if ((${#containers[@]})); then
    docker rm -f "${containers[@]}"
  fi
  if docker network inspect "$name" >/dev/null 2>&1; then
    docker network rm "$name"
  fi
  echo "--- left over after the run (both lists must be empty)"
  docker ps -a --filter "network=$name" --format '{{.Names}}'
  docker network ls --filter "name=$name" --format '{{.Name}}'
  exit "$status"
}
trap cleanup EXIT INT TERM

start_stub() {
  local corpus="$1" memory="$2" container="$name-$1"
  containers+=("$container")
  docker run -d --rm --name "$container" --network "$name" \
    --user "$(id -u):$(id -g)" --memory "$memory" --pids-limit 512 \
    --tmpfs /tmp:exec,size=1g --tmpfs /venv:exec,size=2g --tmpfs /tool:exec,size=512m \
    -e HOME=/tmp -e UV_CACHE_DIR=/tmp/uv -e UV_LINK_MODE=copy -e UV_PROJECT_ENVIRONMENT=/venv \
    -e PIP_DISABLE_PIP_VERSION_CHECK=1 -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/work/src:/work/tests \
    -v "$root:/work:ro" -w /work "$python_image" \
    sh -c "python -m venv /tool && /tool/bin/pip install -q uv==$uv_version \
      && /tool/bin/uv sync -q --frozen --no-dev --no-install-project --python /usr/local/bin/python \
      && exec /venv/bin/python tests/stub_server.py --corpus $corpus --host 0.0.0.0 --stub-port 2283 --app-port 8080 \
        --static-dir frontend/dist" >/dev/null
}

wait_listening() {
  local container="$1" waited=0
  while ((waited < 240)); do
    if ! docker ps --filter "name=^$container\$" --format '{{.Names}}' | grep -q .; then
      echo "run.sh: $container exited early:" >&2
      docker logs "$container" >&2 || true
      return 1
    fi
    if docker logs "$container" 2>&1 | grep -q '^app: '; then
      return 0
    fi
    sleep 1
    waited=$((waited + 1))
  done
  echo "run.sh: $container did not start listening within 240 s" >&2
  return 1
}

if ((build)); then
  (cd "$root/frontend" && npm run build)
fi
mkdir -p "$out"

docker network create "$name" >/dev/null
start_stub small 6g
((use_large)) && start_stub large 16g
wait_listening "$name-small"
((use_large)) && wait_listening "$name-large"

args=(npx playwright test)
[[ -n "$grep_pattern" ]] && args+=(--grep "$grep_pattern")
args+=("${extra[@]}")

env_args=(-e "E2E_SMALL_URL=http://$name-small:8080" -e E2E_OUT=/out)
((use_large)) && env_args+=(-e "E2E_LARGE_URL=http://$name-large:8080")

containers+=("$name-playwright")
timeout "$limit" docker run --rm --name "$name-playwright" --network "$name" \
  --user "$(id -u):$(id -g)" --shm-size 1g --memory 8g --pids-limit 2048 \
  --tmpfs /tmp:exec,size=1g -e HOME=/tmp "${env_args[@]}" \
  -v "$root/frontend:/work/frontend:ro" -v "$out:/out" -w /work/frontend \
  "$playwright_image" "${args[@]}"
