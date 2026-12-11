#!/bin/bash

set -e

# Check if a config file was provided as an argument
if [ -z "$1" ]; then
    echo "Usage: $0 <config_file.cfg>"
    exit 1
fi

# Resolve this script's real location, even when launched through a symlink.
SOURCE="${BASH_SOURCE[0]}"
while [ -L "$SOURCE" ]; do
    SOURCE_DIR="$(cd -P "$(dirname "$SOURCE")" >/dev/null 2>&1 && pwd)"
    SOURCE="$(readlink "$SOURCE")"
    if [[ "$SOURCE" != /* ]]; then
        SOURCE="$SOURCE_DIR/$SOURCE"
    fi
done

SCRIPT_DIR="$(cd -P "$(dirname "$SOURCE")" >/dev/null 2>&1 && pwd)"
CFG_ARG="$1"

if [[ "$CFG_ARG" = /* ]]; then
    CFG_FILE="$CFG_ARG"
elif [ -f "$CFG_ARG" ]; then
    CFG_FILE="$(cd -P "$(dirname "$CFG_ARG")" >/dev/null 2>&1 && pwd)/$(basename "$CFG_ARG")"
elif [ -f "$SCRIPT_DIR/$CFG_ARG" ]; then
    CFG_FILE="$SCRIPT_DIR/$CFG_ARG"
else
    CFG_FILE="$CFG_ARG"
fi

# Verify that the specified config file exists
if [ ! -f "$CFG_FILE" ]; then
    echo "Error: Config file '$CFG_FILE' not found."
    echo "Tried the path as given and relative to '$SCRIPT_DIR'."
    exit 1
fi

# Path to main.py inside the src directory
MAIN_PY="$SCRIPT_DIR/src/main.py"
PREFLIGHT_PY="$SCRIPT_DIR/src/funcs/preflight_checks.py"

if [ ! -f "$MAIN_PY" ]; then
    echo "Error: main.py not found at '$MAIN_PY'."
    exit 1
fi

if [ ! -f "$PREFLIGHT_PY" ]; then
    echo "Error: preflight_checks.py not found at '$PREFLIGHT_PY'."
    exit 1
fi

PYTHON_BIN="${PYTHON:-}"
if [ -n "$PYTHON_BIN" ]; then
    if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
        echo "Error: PYTHON is set to '$PYTHON_BIN', but that command was not found."
        exit 1
    fi
elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="python"
elif command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
else
    echo "Error: neither python nor python3 was found."
    exit 1
fi

PYTHON_BIN="$(command -v "$PYTHON_BIN")"
PYTHON_ENV_BIN="$(cd -P "$(dirname "$PYTHON_BIN")" >/dev/null 2>&1 && pwd)"
PYTHON_ENV_DIR="$(cd -P "$PYTHON_ENV_BIN/.." >/dev/null 2>&1 && pwd)"

# A conda env given by PYTHON is not activated: add its bin folder and the GDAL, PROJ and
# UDUNITS data paths.
export PATH="$PYTHON_ENV_BIN:$PATH"
if [ -d "$PYTHON_ENV_DIR/share/proj" ]; then
    export PROJ_DATA="$PYTHON_ENV_DIR/share/proj"
    export PROJ_LIB="$PYTHON_ENV_DIR/share/proj"
fi
if [ -d "$PYTHON_ENV_DIR/share/gdal" ]; then
    export GDAL_DATA="$PYTHON_ENV_DIR/share/gdal"
fi
if [ -f "$PYTHON_ENV_DIR/share/udunits/udunits2.xml" ]; then
    export UDUNITS2_XML_PATH="$PYTHON_ENV_DIR/share/udunits/udunits2.xml"
elif [ -f "$PYTHON_ENV_DIR/share/doc/udunits/udunits2.xml" ]; then
    export UDUNITS2_XML_PATH="$PYTHON_ENV_DIR/share/doc/udunits/udunits2.xml"
fi

cd "$SCRIPT_DIR"

# Check the config before the preprocessing starts.
echo "Running preflight checks: $PYTHON_BIN $PREFLIGHT_PY $CFG_FILE"
"$PYTHON_BIN" "$PREFLIGHT_PY" "$CFG_FILE"

# Preprocess
echo "Running: $PYTHON_BIN $MAIN_PY $CFG_FILE"
"$PYTHON_BIN" "$MAIN_PY" "$CFG_FILE"
