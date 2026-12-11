#!/bin/sh

# Clean only the generated Run_calibration* directory that contains this script.
# This script intentionally refuses to run from the source calibration_template folder
# or unrelated directory names, because the cleanup removes almost everything in
# the target folder except the names listed in clean_keep_list.txt (shared with
# clean-macos.sh and clean-windows.cmd).
#
# Order: (1) verify no Slurm jobs still use this folder, (2) restore the
# pre-Smart-Tune weights/initials (or refuse, nothing touched), (3) stop local
# processes of THIS Run_calibration, (4) delete, (5) optionally delete simulations (env
# PEST_CLEAN_SIMU_FILES=yes|no answers without asking).

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P) || exit 1
script_dir_name=${script_dir##*/}
keep_list="$script_dir/clean_keep_list.txt"

case "$script_dir_name" in
    Run_calibration*) ;;
    *)
    printf '%s\n' "Refusing to clean: clean-linux.sh must be inside a generated Run_calibration* directory."
    printf '%s\n' "Resolved script directory: $script_dir"
    printf '%s\n' "Copy or run this script from the generated Run_calibration or Run_calibration_* folder only."
    exit 1
    ;;
esac

if [ ! -f "$script_dir/run_calibration-linux.sh" ] || [ ! -f "$script_dir/pest++option.py" ]; then
    printf '%s\n' "Refusing to clean: $script_dir does not look like a generated Run_calibration directory."
    printf '%s\n' "Expected at least run_calibration-linux.sh and pest++option.py."
    exit 1
fi

if [ ! -s "$keep_list" ]; then
    printf '%s\n' "Refusing to clean: $keep_list is missing or empty (it lists the files to keep)."
    printf '%s\n' "Copy mother_template/calibration_template/clean_keep_list.txt next to this script."
    exit 1
fi

# Everything in the Run_calibration folder except the keep list (one name per line, trailing * = prefix).
list_cleanup_targets() {
    set --
    while IFS= read -r name || [ -n "$name" ]; do
        name=$(printf '%s' "$name" | tr -d '\r')
        case "$name" in ''|'#'*) continue ;; esac
        set -- "$@" ! -name "$name"
    done < "$keep_list"
    find "$script_dir" -mindepth 1 -maxdepth 1 "$@" -print
}

# The portable runtime of a Hydro2Go package first (_env two levels up), then the same
# lookup order as run_calibration-linux.sh: $SPHY_PYTHON, $PYTHON, python, python3.
choose_python() {
    for candidate in "$script_dir/../../_env/bin/python" "${SPHY_PYTHON:-}" "${PYTHON:-}" python python3; do
        [ -n "$candidate" ] || continue
        if command -v "$candidate" >/dev/null 2>&1; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    return 1
}

has_smart_tune_state() {
    [ -f "$script_dir/smart_tune_state.json" ] || [ -f "$script_dir/smart_tune_transaction.json" ]
}

check_slurm_stopped() {
    if [ ! -f "$script_dir/submission_manifest.json" ] && ! command -v squeue >/dev/null 2>&1; then
        return 0
    fi
    if ! python_bin=$(choose_python); then
        printf '%s\n' "Refusing to clean: Python is required to verify that this calibration's Slurm jobs have stopped."
        exit 1
    fi
    "$python_bin" "$script_dir/calibration_cleanup.py" --pest-path "$script_dir" || exit 1
}

# A clean must give a truly fresh calibration. Smart Tune changes the observation
# weights (standard_global.tpl AND tsprocpest.dat) and the parameter.csv initials,
# and this script keeps those files. Put the originals recorded in the Smart Tune
# state back before the state is deleted, or refuse without deleting anything.
restore_smart_tune_base() {
    has_smart_tune_state || return 0
    if ! python_bin=$(choose_python); then
        printf '%s\n' "Refusing to clean: a Smart Tune state exists but python3/python was not found to restore the original weights and parameter initials. Set SPHY_PYTHON=/path/to/python (or PYTHON)."
        exit 1
    fi
    # --message prints what restore-base actually did (or why it failed).
    if "$python_bin" "$script_dir/smart_tune_weight.py" restore-base --pest-path "$script_dir" --message; then
        return 0
    fi
    case "$(printf '%s' "${SMART_TUNE_CLEAN_KEEP_TUNED:-no}" | tr '[:upper:]' '[:lower:]')" in
        yes|true|1)
            printf '%s\n' "WARNING: SMART_TUNE_CLEAN_KEEP_TUNED=yes: cleaning anyway; standard_global.tpl, tsprocpest.dat and parameter.csv keep the Smart Tune weights and initials."
            ;;
        *)
            printf '%s\n' "Refusing to clean: the original (pre-Smart-Tune) inputs could not be restored (see the error above). Nothing was deleted and no process was stopped."
            printf '%s\n' "Set SMART_TUNE_CLEAN_KEEP_TUNED=yes to clean anyway and keep the tuned weights and initials."
            exit 1
            ;;
    esac
}

# PIDs of the PEST++ manager, local agents (submit_backend=local) and model runs that
# work inside THIS Run_calibration: processes whose current directory is manager/ or agent<n>/
# (the local backend starts them there with plain "./runpest.sh" / "python sphy.py"
# command lines) plus processes holding files open under manager/. The user's own
# shell and this script are never listed.
find_calibration_processes() {
    pids=""
    if [ -d /proc/self ]; then
        for entry in /proc/[0-9]*; do
            pid=${entry##*/}
            [ "$pid" = "$$" ] && continue
            [ "$pid" = "$PPID" ] && continue
            cwd=$(readlink "$entry/cwd" 2>/dev/null) || continue
            case "$cwd" in
                "$script_dir"/manager|"$script_dir"/manager/*|"$script_dir"/agent[0-9]*) pids="$pids $pid" ;;
            esac
        done
    elif command -v lsof >/dev/null 2>&1; then
        pids=$(lsof -F pcfn +D "$script_dir" 2>/dev/null | awk -v dir="$script_dir" -v me="$$" -v parent="$PPID" '
            /^p/ { pid = substr($0, 2); keep = 0; next }
            /^c/ { cmd = substr($0, 2); next }
            /^f/ { fd = substr($0, 2); next }
            /^n/ {
                if (pid == me || pid == parent) next
                path = substr($0, 2)
                if (fd == "cwd" && (path == dir "/manager" || index(path, dir "/manager/") == 1 || index(path, dir "/agent") == 1)) print pid
                else if (cmd ~ /^(pestpp|python|Python|tsproc)/ && index(path, dir "/manager/") == 1) print pid
            }' | sort -u)
    fi
    if command -v lsof >/dev/null 2>&1 && [ -d "$script_dir/manager" ]; then
        more=$(lsof +D "$script_dir/manager" 2>/dev/null | awk -v me="$$" -v parent="$PPID" 'NR > 1 && $2 != me && $2 != parent {print $2}')
        pids="$pids $more"
    fi
    printf '%s\n' $pids | sort -u | sed '/^$/d'
}

stop_calibration_processes() {
    if ! command -v lsof >/dev/null 2>&1 && [ ! -d /proc/self ]; then
        printf '%s\n' "Neither /proc nor lsof is available; running PEST++/model processes of this folder were not looked up."
        return 0
    fi
    pids=$(find_calibration_processes)
    if [ -z "$pids" ]; then
        : > "$script_dir/pid.txt"
        printf '%s\n' "No running PEST++ manager, agent or model process found in $script_dir_name."
        return 0
    fi
    printf '%s\n' "$pids" > "$script_dir/pid.txt"
    for pid in $pids; do
        printf '%s\n' "Stopping process ID: $pid ($(ps -o comm= -p "$pid" 2>/dev/null))"
        kill "$pid" 2>/dev/null || true
    done
    sleep 2
    for pid in $pids; do
        kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    done
}

# Saved per-run outputs of this Run_calibration (post_processing.py); they are outside the
# folder, can be large (calibration_run_report.csv rows refer to them by RunRecordRow) and are
# only deleted on request.
simu_files_dir="${script_dir%/*}/calibration_simu_files/$script_dir_name"
offer_simu_files_cleanup() {
    [ -d "$simu_files_dir" ] || return 0
    file_count=$(find "$simu_files_dir" -type f 2>/dev/null | wc -l | tr -d ' ')
    size=$(du -sh "$simu_files_dir" 2>/dev/null | cut -f1)
    answer=$(printf '%s' "${PEST_CLEAN_SIMU_FILES:-}" | tr '[:upper:]' '[:lower:]')
    if [ -z "$answer" ]; then
        printf 'Saved per-run outputs of this Run_calibration exist: %s (%s files, %s).\n' "$simu_files_dir" "$file_count" "$size"
        printf 'Delete them too? They are only needed to inspect old rows of calibration_run_report.csv. Type yes to delete, anything else keeps them (env PEST_CLEAN_SIMU_FILES=yes|no skips this question): '
        IFS= read -r answer || answer=no
    fi
    case "$answer" in
        yes|true|1)
            rm -rf -- "$simu_files_dir"
            printf '%s\n' "Deleted $simu_files_dir."
            ;;
        *)
            printf '%s\n' "Kept $simu_files_dir."
            ;;
    esac
}

printf 'This will clean the Run_calibration* folder below and keep only the files of clean_keep_list.txt:\n%s\n' "$script_dir"
if has_smart_tune_state; then
    printf '%s\n' "Smart Tune state found: the original observation weights (standard_global.tpl, tsprocpest.dat) and parameter.csv initials are restored before it is deleted."
fi
targets=$(list_cleanup_targets)
if [ -z "$targets" ]; then
    printf '%s\n' "Nothing to clean in $script_dir."
    offer_simu_files_cleanup
    exit 0
fi
printf 'The following items will be DELETED:\n'
printf '%s\n' "$targets" | sed 's/^/  /'
printf 'Files in the keep list (templates, executables, scripts) stay.\n'
printf 'Type yes to continue: '
IFS= read -r answer || {
    printf '%s\n' "Cleanup aborted."
    exit 1
}

if [ "$answer" != "yes" ]; then
    printf '%s\n' "Cleanup aborted."
    exit 0
fi

check_slurm_stopped

restore_smart_tune_base

stop_calibration_processes

list_cleanup_targets | while IFS= read -r target; do
    rm -rf -- "$target"
done

chmod +x "$script_dir/clean-linux.sh" "$script_dir/clean-macos.sh" 2>/dev/null || true
printf '%s\n' "Cleanup complete."
offer_simu_files_cleanup
