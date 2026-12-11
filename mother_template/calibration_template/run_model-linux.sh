#!/bin/sh
# PEST model command: one SPHY run in a PEST++ agent folder (pest.pst).
set -e

cfg_file=${1:-./standard_global.cfg}
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)

find_runmodel_root() {
  if [ -n "${SPHY_RUNMODEL_ROOT:-}" ]; then
    printf '%s\n' "$SPHY_RUNMODEL_ROOT"
    return 0
  fi

  for candidate in "$script_dir" "$script_dir/.." "$script_dir/../.."; do
    if [ -d "$candidate/input" ] && [ -f "$candidate/sphy.py" ]; then
      (cd "$candidate" && pwd -P)
      return 0
    fi
  done

  printf '%s\n' "$script_dir"
}

export SPHY_RUNMODEL_ROOT=$(find_runmodel_root)

if [ -n "${SPHY_PYTHON:-}" ]; then
  python_bin="$SPHY_PYTHON"
elif [ -n "${PYTHON:-}" ]; then
  python_bin="$PYTHON"
elif command -v python >/dev/null 2>&1; then
  python_bin=python
elif command -v python3 >/dev/null 2>&1; then
  python_bin=python3
else
  echo "Error: neither python nor python3 was found." >&2
  exit 1
fi

rm -f SIMU.OUT

if command -v ionice >/dev/null 2>&1; then
  exec ionice -c 3 "$python_bin" sphy.py "$cfg_file"
fi

exec "$python_bin" sphy.py "$cfg_file"
