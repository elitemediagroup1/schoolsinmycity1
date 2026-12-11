#!/usr/bin/env bash
set -euo pipefail
RUNNER_TEMP=$(mktemp -d "$PWD/.school-build.XXXXXXXX")
trap 'rm -rf "$RUNNER_TEMP"' EXIT
if [[ -e dist && ( ! -f dist/school-commons/index.html || ! -f dist/sitemap.xml ) ]]; then
  echo "Unrecognized dist folder" >&2
  exit 1
fi
retry_data() {
  local attempt
  for attempt in 1 2 3; do
    if "$@"; then return 0; fi
    echo "Source fetch failed on attempt $attempt; retrying after a short delay" >&2
    sleep $((attempt * 10))
  done
  return 1
}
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
echo 'Reading Census places'
retry_data python3 scripts/cities.py --output "$RUNNER_TEMP/inventory/cities.json"
echo 'Reading NCES schools'
retry_data python3 scripts/k12_directory.py --output "$RUNNER_TEMP/inventory/k12.json"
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
# Keep the last verified site intact until the replacement passes validation.
if [[ -e dist ]]; then mv dist "$RUNNER_TEMP/previous-dist"; fi
if ! mv "$RUNNER_TEMP/site" dist; then
  if [[ -e "$RUNNER_TEMP/previous-dist" ]]; then mv "$RUNNER_TEMP/previous-dist" dist; fi
  exit 1
fi
