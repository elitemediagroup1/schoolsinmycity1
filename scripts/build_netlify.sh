#!/usr/bin/env bash
set -euo pipefail
RUNNER_TEMP=$(mktemp -d)
trap 'rm -rf "$RUNNER_TEMP"' EXIT
test ! -e dist
mkdir -p "$RUNNER_TEMP/site" "$RUNNER_TEMP/inventory" "$RUNNER_TEMP/delivery"
python3 - "$RUNNER_TEMP/site" <<'PY'
from pathlib import Path
import shutil,sys
for src in Path.cwd().iterdir():
    if src.name.startswith('.') or src.name in {'scripts','netlify.toml','PROGRESS.md','node_modules','dist','README.md'}:
        continue
    dest = Path(sys.argv[1])/src.name
    (shutil.copytree if src.is_dir() else shutil.copy2)(src,dest)
PY
python3 scripts/cities.py --output "$RUNNER_TEMP/inventory/cities.json"
python3 scripts/k12_directory.py --output "$RUNNER_TEMP/inventory/k12.json"
archive="$RUNNER_TEMP/inventory/HD2024.zip"
for base in https://nces.ed.gov/ipeds/datacenter/data https://nces.ed.gov/ipeds/data/zip; do
  if curl --fail --silent --show-error --location --retry 3 --max-time 300 "$base/HD2024.zip" -o "$archive" && unzip -tq "$archive"; then
    break
  fi
  rm -f "$archive"
done
test -s "$archive"
python3 scripts/colleges.py --archive "$archive" --root . --out "$RUNNER_TEMP/site"
python3 scripts/render_directory.py --root . --output "$RUNNER_TEMP/site" \
  --cities "$RUNNER_TEMP/inventory/cities.json" --schools "$RUNNER_TEMP/inventory/k12.json" \
  --colleges "$RUNNER_TEMP/site/content/college_inventory_nationwide.json"
python3 scripts/school_commons.py --site "$RUNNER_TEMP/site" --registry content/school-commons.json
python3 scripts/verify_directory.py --site "$RUNNER_TEMP/site" \
  --cities "$RUNNER_TEMP/inventory/cities.json" --schools "$RUNNER_TEMP/inventory/k12.json" \
  --report "$RUNNER_TEMP/delivery/coverage.json"
test -s "$RUNNER_TEMP/site/school-commons/index.html"
mv "$RUNNER_TEMP/site" dist
