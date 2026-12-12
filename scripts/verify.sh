#!/usr/bin/env bash
# Run the complete, non-mutating release verification gate.

set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

verify_tmp_dir="$(mktemp -d /tmp/pyxctsk-verify.XXXXXX)"
cleanup() {
  rm -rf -- "$verify_tmp_dir"
}
trap cleanup EXIT

uv lock --check
uv sync --frozen --all-extras
uv run ruff check src/ tests/ scripts/
uv run ruff format --check src/ tests/ scripts/
uv run mypy src/ tests/
uv run rumdl check .

git ls-files -z '*.py' '*.md' '*.txt' '*.toml' '*.yml' '*.yaml' '*.json' '*.cfg' '*.ini' \
  | xargs -0 npx --yes cspell --no-progress --no-must-find-files --config cspell.json

uv build --out-dir "$verify_tmp_dir/dist"

wheel_paths=("$verify_tmp_dir/dist/"*.whl)
if [ "${#wheel_paths[@]}" -ne 1 ] || [ ! -f "${wheel_paths[0]}" ]; then
  echo "Expected exactly one wheel in $verify_tmp_dir/dist." >&2
  exit 1
fi

sdist_paths=("$verify_tmp_dir/dist/"*.tar.gz)
if [ "${#sdist_paths[@]}" -ne 1 ] || [ ! -f "${sdist_paths[0]}" ]; then
  echo "Expected exactly one sdist in $verify_tmp_dir/dist." >&2
  exit 1
fi

sdist_root="$(tar -tzf "${sdist_paths[0]}" | sed -n '1{s#/.*##;p;}')"
if [ -z "$sdist_root" ]; then
  echo "Could not identify the sdist root directory." >&2
  exit 1
fi

git ls-files tests | sort -u > "$verify_tmp_dir/expected-tests.txt"
tar -tzf "${sdist_paths[0]}" \
  | sed "s#^$sdist_root/##" \
  | sort -u > "$verify_tmp_dir/sdist-files.txt"
comm -23 "$verify_tmp_dir/expected-tests.txt" "$verify_tmp_dir/sdist-files.txt" \
  > "$verify_tmp_dir/missing-tests.txt"
if [ -s "$verify_tmp_dir/missing-tests.txt" ]; then
  echo "The sdist is missing tracked test files:" >&2
  sed 's/^/  /' "$verify_tmp_dir/missing-tests.txt" >&2
  exit 1
fi

mkdir "$verify_tmp_dir/source"
tar -xzf "${sdist_paths[0]}" -C "$verify_tmp_dir/source"
if [ ! -d "$verify_tmp_dir/source/$sdist_root" ]; then
  echo "Expected sdist root $sdist_root was not extracted." >&2
  exit 1
fi
(
  cd "$verify_tmp_dir/source/$sdist_root"
  uv sync --frozen --all-extras
  uv run --frozen pytest

  # The same tests on a core-only install: the skip markers and import guards
  # run on the install they exist for. The extras are uninstalled rather than
  # re-synced away, and nothing is installed or built after that (--no-sync
  # --no-build). --no-build alone can't sync: simplekml ships only an sdist.
  uv pip uninstall pillow qrcode zxing-cpp requests
  uv run --frozen --no-sync --no-build python -c "
import importlib.util, sys
extras = ('PIL', 'qrcode', 'zxingcpp', 'requests')
present = [m for m in extras if importlib.util.find_spec(m)]
sys.exit(f'an extra is still installed: {present}') if present else None
"
  uv run --frozen --no-sync --no-build pytest
)

uv venv "$verify_tmp_dir/core-only"
uv pip install --python "$verify_tmp_dir/core-only/bin/python" "${wheel_paths[0]}"
"$verify_tmp_dir/core-only/bin/python" scripts/check_core_without_qr.py
"$verify_tmp_dir/core-only/bin/python" scripts/check_core_without_xcontest.py
