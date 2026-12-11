#!/bin/bash
# One SPHY run of this model (Runmodel/standard_global.cfg unless a cfg is given).

PYTHON_BIN="${SPHY_PYTHON:-${PYTHON:-python}}"
RUN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export SPHY_RUNMODEL_ROOT="${SPHY_RUNMODEL_ROOT:-${RUN_DIR}}"
export PYTHONPATH="${RUN_DIR}${PYTHONPATH:+:${PYTHONPATH}}"
CFG_FILE="${1:-${RUN_DIR}/standard_global.cfg}"

# Check if sphy.py file exists next to this script.
if [ ! -f "${RUN_DIR}/sphy.py" ]; then
    echo "sphy.py not found in ${RUN_DIR}."
    exit 1
fi

# Check if the requested config file exists.
if [ ! -f "${CFG_FILE}" ]; then
    echo "config file not found: ${CFG_FILE}"
    exit 1
fi

# Execute from RUN_DIR so relative imports and copied support files are stable.
cd "${RUN_DIR}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    if command -v python3 >/dev/null 2>&1; then
        PYTHON_BIN="python3"
    else
        echo "Python interpreter not found. Set SPHY_PYTHON=/path/to/python."
        exit 1
    fi
fi
"$PYTHON_BIN" sphy.py "${CFG_FILE}"
