#!/bin/bash

set -e

# PEST++ GLM calibration: edit the settings below; the steps are the functions after them.

sphy_path='@modules_path'  # Runmodel folder (model code and utilities)
main_sphy='@main_sphy'     # sphy.py of the Runmodel folder
# Number of agents: a positive integer or 'auto'. auto = the GLM Jacobian batch:
#   max(adjustable parameters + max(1, glm_num_reals),
#       PEST_GLM_JACOBIAN_BATCH_FACTOR (default 1) * adjustable parameters)
# PEST_GLM_INCLUDE_LAMBDA_BATCH_IN_AUTO=yes also counts the lambda-trial batch;
# PEST_MAX_AUTO_AGENTS caps the value. The partition must provide this many cores.
agents_num='@agents_num'
partition='@partition'     # Slurm partition name (env override: PEST_PARTITION)
port_number='auto'         # 'auto' or a numeric base port such as 49500
sending_jobs='yes'         # 'no' prepares the folders without starting PEST++
submit_backend='auto'      # 'auto', 'slurm' or 'local' (auto: slurm when sbatch exists)
create_pestpst='yes'       # Create a new pest.pst from tsprocpest.dat: yes/no (true/false/1/0 also accepted, any case)
recalculate_weights='no'   # 'yes' recalculates all weights; 'no' keeps existing valid weights

resolve_paths() {
  script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
  PEST_path="${script_dir}/"

  resolve_from_pest_path() {
    raw_path="$1"
    case "$raw_path" in
      /*) printf '%s\n' "$raw_path" ;;
      *)
        if [ -d "${PEST_path}${raw_path}" ]; then
          (cd "${PEST_path}${raw_path}" && pwd -P)
        else
          (cd "$PEST_path" && cd "$(dirname -- "$raw_path")" && printf '%s/%s\n' "$(pwd -P)" "$(basename -- "$raw_path")")
        fi
        ;;
    esac
  }

  sphy_path=$(resolve_from_pest_path "$sphy_path")
  main_sphy=$(resolve_from_pest_path "$main_sphy")

  if [[ "$sphy_path" != */ ]]; then
    sphy_path="${sphy_path}/"
  fi
  export SPHY_RUNMODEL_ROOT="${sphy_path%/}"

  runtime_checks="${sphy_path}utilities/calibration_runtime_checks.py"
  parallel_py="${sphy_path}utilities/parallel.py"
}

choose_python() {
  # Same order as run_model-linux.sh: SPHY_PYTHON, PYTHON, python, python3.
  if [ -n "${SPHY_PYTHON:-}" ]; then
    PYTHON_BIN="$SPHY_PYTHON"
  elif [ -n "${PYTHON:-}" ]; then
    PYTHON_BIN="$PYTHON"
  elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="python"
  elif command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
  else
    echo "Error: neither python nor python3 was found. Set SPHY_PYTHON=/path/to/python (or PYTHON)."
    exit 1
  fi

  # Keep system libraries first on macOS; DYLD_LIBRARY_PATH breaks _scproxy/iconv.
  python_prefix=$("$PYTHON_BIN" -c 'import sys; print(sys.prefix)')
  if [ -d "${python_prefix}/lib" ]; then
    export LD_LIBRARY_PATH="${python_prefix}/lib${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"
    export DYLD_FALLBACK_LIBRARY_PATH="${python_prefix}/lib${DYLD_FALLBACK_LIBRARY_PATH:+:${DYLD_FALLBACK_LIBRARY_PATH}}"
  elif [ -n "${CONDA_PREFIX:-}" ] && [ -d "${CONDA_PREFIX}/lib" ]; then
    export LD_LIBRARY_PATH="${CONDA_PREFIX}/lib${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"
    export DYLD_FALLBACK_LIBRARY_PATH="${CONDA_PREFIX}/lib${DYLD_FALLBACK_LIBRARY_PATH:+:${DYLD_FALLBACK_LIBRARY_PATH}}"
  fi
}

require_file() {
  if [ ! -f "$1" ]; then
    echo "Error: required file not found: $1"
    exit 1
  fi
}

apply_environment_overrides() {
  agents_num="${PEST_AGENTS_NUM:-$agents_num}"
  partition="${PEST_PARTITION:-$partition}"
  port_number="${PEST_PORT_NUMBER:-$port_number}"
  sending_jobs="${PEST_SENDING_JOBS:-$sending_jobs}"
  submit_backend="${PEST_SUBMIT_BACKEND:-$submit_backend}"
  create_pestpst="${PEST_CREATE_PESTPST:-$create_pestpst}"
  recalculate_weights="${PEST_RECALCULATE_WEIGHTS:-$recalculate_weights}"
}

run_runtime_checks() {
  require_file "$runtime_checks"
  "$PYTHON_BIN" "$runtime_checks" preflight \
    --pest-path "$PEST_path" \
    --countdown 5 \
    --recalculate-weights "$recalculate_weights"
}

prepare_tsproc_inputs() {
  "$PYTHON_BIN" to_txt_align.py
  rm -f pest.ins
  printf '\n'
}

resolve_tsproc() {
  if [ -n "${TSPROC_BIN:-}" ]; then
    tsproc_program="$TSPROC_BIN"
  else
    case "$(uname -s 2>/dev/null || printf unknown)" in
      Darwin*) tsproc_candidates="tsproc_mac tsproc" ;;
      *) tsproc_candidates="tsproc_linux tsproc tsproc_mac" ;;
    esac
    for candidate in $tsproc_candidates; do
      if [ -f "./${candidate}" ]; then
        chmod +x "./${candidate}" 2>/dev/null || true
        tsproc_program="./${candidate}"
        break
      fi
    done
    if [ -z "${tsproc_program:-}" ]; then
      echo "Error: TSPROC executable was not found. Tried: ${tsproc_candidates}"
      exit 1
    fi
  fi
}

is_yes() {
  case "$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')" in
    yes|y|true|1|on) return 0 ;;
    no|n|false|0|off) return 1 ;;
    *)
      echo "Error: $2 must be yes or no (true/false/1/0 also accepted), got '$1'."
      exit 1
      ;;
  esac
}

create_or_refresh_pest_control() {
  if is_yes "$create_pestpst" create_pestpst; then
    rm -f pest.pst
    "$tsproc_program" tsprocpest.dat junk.txt
  else
    if [ ! -f pest.pst ]; then
      echo "Error: create_pestpst='${create_pestpst}' keeps the existing pest.pst, but none exists in ${PEST_path}. Set create_pestpst='yes'."
      exit 1
    fi
    mv pest.pst temp.pst
    "$tsproc_program" tsprocpest.dat junk.txt
    mv temp.pst pest.pst
    echo 'will use the existing pest.pst'
  fi
}

apply_pest_options() {
  "$PYTHON_BIN" pest++option.py pest.pst
}

show_running_pest_processes() {
  echo "== Existing run_pbs.sh processes, if any:"
  ps aux | grep '[r]un_pbs.sh' || true
}

launch_agents() {
  require_file "$main_sphy"
  require_file "$parallel_py"

  cp "$main_sphy" "${PEST_path}sphy.py"
  "$PYTHON_BIN" "$parallel_py" \
    "$PEST_path" \
    "$agents_num" \
    "$port_number" \
    "$sending_jobs" \
    "$partition" \
    "$submit_backend"
}

main() {
  resolve_paths
  choose_python
  apply_environment_overrides
  cd "$PEST_path"

  run_runtime_checks
  resolve_tsproc
  prepare_tsproc_inputs
  create_or_refresh_pest_control
  apply_pest_options
  show_running_pest_processes
  launch_agents
}

main "$@"
