#!/bin/bash
# Hydro2Go launcher for macOS (Run-macOS.command, double-click) and Linux
# (run-linux.sh, run it in a terminal). Both files are this script.
#
# It prepares the Python runtime once, shared by every Hydro2Go package of
# this user, and then hands over to model/hydro2go.py (menu: model run,
# calibration, course notebooks). Arguments are passed on, e.g.
# "./run-linux.sh run".
#
# Runtime folder: ~/Library/Application Support/Hydro2Go/runtime (macOS) or
# ${XDG_DATA_HOME:-~/.local/share}/hydro2go/runtime (Linux); HYDRO2GO_HOME
# changes it. Apple Silicon Macs download the ready runtime listed in
# model/runtime.env (sha256-checked). Linux and Intel Macs build it once from
# model/environment.yml with conda, mamba or micromamba (micromamba is
# downloaded when none is installed). HYDRO2GO_PYTHON=/path/to/python skips all
# of this and uses that Python.
set -u

ROOT="$(cd "$(dirname "$0")" && pwd)"
MODEL="${ROOT}/model"

pause() {
    if [ -t 0 ] && [ -z "${HYDRO2GO_NO_PAUSE:-}" ]; then
        printf '\nPress Return to close this window...'
        read -r _ || true
    fi
}

fail() {
    echo
    echo "ERROR: $*" >&2
    pause
    exit 1
}

[ -f "${MODEL}/hydro2go.py" ] || fail "model/hydro2go.py was not found. Keep this file next to the model folder:
unzip the whole package first (e.g. into ~/Hydro2Go/) and start this file there."
[ -f "${MODEL}/runtime.env" ] || fail "model/runtime.env was not found."

RUNTIME_VERSION=""
RUNTIME_BASE_URL=""
MACOS_ARM64_FILE=""
MACOS_ARM64_SHA256=""
# KEY=value lines written by the Hydro2Go website.
while IFS='=' read -r key value; do
    case "${key}" in
        RUNTIME_VERSION|RUNTIME_BASE_URL|MACOS_ARM64_FILE|MACOS_ARM64_SHA256)
            value="${value%$'\r'}"
            printf -v "${key}" '%s' "${value}" ;;
    esac
done < "${MODEL}/runtime.env"
[ -n "${RUNTIME_VERSION}" ] || fail "RUNTIME_VERSION is missing in model/runtime.env."

case "$(uname -s)-$(uname -m)" in
    Darwin-arm64) PLATFORM="macos-arm64"; MAMBA_PLATFORM="osx-arm64" ;;
    Darwin-x86_64) PLATFORM="macos-x64"; MAMBA_PLATFORM="osx-64" ;;
    Linux-x86_64) PLATFORM="linux-x64"; MAMBA_PLATFORM="linux-64" ;;
    Linux-aarch64|Linux-arm64) PLATFORM="linux-arm64"; MAMBA_PLATFORM="linux-aarch64" ;;
    *) fail "Unsupported system: $(uname -s) $(uname -m)" ;;
esac

if [ -n "${HYDRO2GO_HOME:-}" ]; then
    BASE="${HYDRO2GO_HOME}"
elif [ "$(uname -s)" = "Darwin" ]; then
    BASE="${HOME}/Library/Application Support/Hydro2Go"
else
    BASE="${XDG_DATA_HOME:-${HOME}/.local/share}/hydro2go"
fi
mkdir -p "${BASE}/runtime" || fail "Could not create ${BASE}/runtime"

sha256_of() {
    if command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$1" | awk '{print $1}'
    else
        sha256sum "$1" | awk '{print $1}'
    fi
}

download() {
    # download URL TARGET: resumes a partial download, retries on network errors.
    if command -v curl >/dev/null 2>&1; then
        curl -fL --retry 5 --retry-delay 5 -C - -o "$2.part" "$1" || return 1
    elif command -v wget >/dev/null 2>&1; then
        wget -c -O "$2.part" "$1" || return 1
    else
        echo "Neither curl nor wget is installed." >&2
        return 1
    fi
    mv -f "$2.part" "$2"
}

LOCK=""
take_lock() {
    # One window prepares the runtime; others wait for it.
    LOCK="$1.lock"
    local waited=0
    until mkdir "${LOCK}" 2>/dev/null; do
        if [ -f "$1/.hydro2go-ready" ]; then
            LOCK=""
            return 1
        fi
        if [ "${waited}" -eq 0 ]; then
            echo "Another window is preparing the runtime. Waiting ... (delete ${LOCK} if no other window is open)"
        fi
        sleep 5
        waited=$((waited + 5))
    done
    trap 'rmdir "${LOCK}" 2>/dev/null' EXIT
    return 0
}

release_lock() {
    [ -n "${LOCK}" ] && rmdir "${LOCK}" 2>/dev/null
    LOCK=""
    trap - EXIT
}

check_runtime() {
    "$1/bin/python" -c "import pcraster, osgeo.gdal, netCDF4, pandas" >/dev/null 2>&1
}

install_ready_runtime() {
    RT="${BASE}/runtime/${RUNTIME_VERSION}"
    [ -f "${RT}/.hydro2go-ready" ] && return 0
    take_lock "${RT}" || return 0
    echo "=========================================="
    echo "Preparing the Hydro2Go runtime (first run only)"
    echo "=========================================="
    echo "Folder: ${RT}"
    local archive=""
    local downloaded=0
    for candidate in "${ROOT}/${MACOS_ARM64_FILE}" "${MODEL}/${MACOS_ARM64_FILE}" "${BASE}/runtime/${MACOS_ARM64_FILE}"; do
        [ -f "${candidate}" ] && archive="${candidate}" && break
    done
    if [ -z "${archive}" ]; then
        archive="${BASE}/runtime/${MACOS_ARM64_FILE}"
        local url="${RUNTIME_BASE_URL%/}/${RUNTIME_VERSION}/${MACOS_ARM64_FILE}"
        echo "Downloading ${url}"
        download "${url}" "${archive}" || fail "Download failed. Check the internet connection and run again (the download resumes).
You can also download ${url}
yourself and put it next to this file."
        downloaded=1
    fi
    echo "Checking the download ..."
    if [ "$(sha256_of "${archive}")" != "${MACOS_ARM64_SHA256}" ]; then
        [ "${downloaded}" -eq 1 ] && rm -f "${archive}"
        fail "The runtime file is damaged (sha256 mismatch): ${archive}. Run again to download it again."
    fi
    echo "Unpacking ..."
    rm -rf "${RT}"
    mkdir -p "${RT}" && tar -xzf "${archive}" -C "${RT}" || fail "Could not unpack ${archive}"
    "${RT}/bin/python" "${RT}/bin/conda-unpack" || fail "Could not finish the runtime in ${RT}"
    check_runtime "${RT}" || fail "The runtime in ${RT} does not work. Delete that folder and run again."
    touch "${RT}/.hydro2go-ready"
    [ "${downloaded}" -eq 1 ] && rm -f "${archive}"
    release_lock
    echo "Runtime ready."
    echo
}

find_conda_tool() {
    local tool
    for tool in micromamba mamba conda; do
        if command -v "${tool}" >/dev/null 2>&1; then
            command -v "${tool}"
            return 0
        fi
    done
    if [ -x "${BASE}/bin/micromamba" ]; then
        echo "${BASE}/bin/micromamba"
        return 0
    fi
    echo "No conda, mamba or micromamba found: downloading micromamba ..." >&2
    mkdir -p "${BASE}/bin"
    local tmp="${BASE}/bin/micromamba.tar.bz2"
    download "https://micro.mamba.pm/api/micromamba/${MAMBA_PLATFORM}/latest" "${tmp}" || return 1
    tar -xjf "${tmp}" -C "${BASE}" bin/micromamba || return 1
    rm -f "${tmp}"
    echo "${BASE}/bin/micromamba"
}

install_conda_runtime() {
    # Linux and Intel Macs: build the runtime once from model/environment.yml.
    RT="${BASE}/runtime/${RUNTIME_VERSION}-conda"
    [ -f "${RT}/.hydro2go-ready" ] && return 0
    [ -f "${MODEL}/environment.yml" ] || fail "model/environment.yml was not found."
    take_lock "${RT}" || return 0
    echo "=========================================="
    echo "Installing the Hydro2Go runtime (first run only, several minutes)"
    echo "=========================================="
    echo "Folder: ${RT}"
    local tool
    tool="$(find_conda_tool)" || fail "micromamba could not be downloaded. Install conda or micromamba and run again."
    rm -rf "${RT}"
    case "$(basename "${tool}")" in
        micromamba)
            export MAMBA_ROOT_PREFIX="${MAMBA_ROOT_PREFIX:-${BASE}/micromamba}"
            "${tool}" create -y -p "${RT}" -f "${MODEL}/environment.yml" ;;
        *)
            "${tool}" env create -p "${RT}" -f "${MODEL}/environment.yml" ;;
    esac || fail "The runtime could not be installed from model/environment.yml."
    check_runtime "${RT}" || fail "The runtime in ${RT} does not work. Delete that folder and run again."
    touch "${RT}/.hydro2go-ready"
    release_lock
    echo "Runtime ready."
    echo
}

if [ -n "${HYDRO2GO_PYTHON:-}" ]; then
    PYTHON_BIN="${HYDRO2GO_PYTHON}"
elif [ "${PLATFORM}" = "macos-arm64" ] && [ -n "${MACOS_ARM64_FILE}" ] && [ -n "${MACOS_ARM64_SHA256}" ]; then
    install_ready_runtime
    PYTHON_BIN="${RT}/bin/python"
else
    install_conda_runtime
    PYTHON_BIN="${RT}/bin/python"
fi

"${PYTHON_BIN}" "${MODEL}/hydro2go.py" "$@"
EXIT_CODE=$?
pause
exit "${EXIT_CODE}"
