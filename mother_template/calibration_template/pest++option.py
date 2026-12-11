"""Set the PEST++ GLM options of pest.pst (run_calibration-*: pest++option.py pest.pst).

Environment variables (optional):
  PEST_NOPTMAX_OVERRIDE       int >= 0   NOPTMAX of this round (Smart Tune continuation rounds; default 8)
  PEST_GLM_NUM_REALS          int >= 0   posterior draws after GLM (default 1)
  PEST_GLM_LAMBDAS            list       Levenberg-Marquardt lambdas (default 0.01,0.1,1,10,100,1000)
  PEST_GLM_LAMBDA_SCALE_FAC   list       step scale factors per lambda (default 0.75,1.0,1.1)
  PEST_GLM_MAXSING            int >= 1   SVD truncation (default max(30, adjustable parameters))
  PEST_MAX_RUN_FAIL           int >= 1   retries of one failed model run (default 3)
  PEST_PANTHER_ECHO           true/false PANTHER manager console echo (default true)
"""
import warnings

with warnings.catch_warnings():
    # pyemu warns about flopy and matplotlib, which are not used here.
    warnings.filterwarnings("ignore", message=".*Failed to import legacy module.*")
    warnings.filterwarnings("ignore", message="error importing matplotlib")
    import pyemu
import sys
from pathlib import Path
import os

def restore_parameter_precision(pst_file):
    """Replace the five-digit TSPROC parameter rows by the full rows of parameter.txt."""
    path = Path(pst_file)
    source = path.parent / "parameter.txt"
    if not source.is_file():
        return
    parameters = {}
    for line in source.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 9:
            parameters[parts[0].lower()] = parts[:9]
    output, active = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("*"):
            active = line.strip().lower().startswith("* parameter data")
        elif active:
            parts = line.split()
            # Short tied-parameter relation lines are not parameter definitions.
            if len(parts) >= 9 and parts[0].lower() in parameters:
                line = " ".join(parameters[parts[0].lower()] + parts[9:])
        output.append(line)
    path.write_text("\n".join(output) + "\n", encoding="utf-8")


def write_pest_control_file(pst, pst_file):
    """Write pest.pst in the inline version-1 format (no external CSV tables)."""
    pst.write(pst_file, version=1)
    remove_external_control_tables(pst_file)

def remove_external_control_tables(pst_file):
    """Remove version-2 external tables left next to pest.pst."""
    pst_path = Path(pst_file)
    for path in pst_path.parent.glob(f"{pst_path.stem}.*_data.csv"):
        path.unlink()

def configure_panther_run_manager(pst):
    """PANTHER manager-agent communication settings (no effect on the objective)."""
    pst.pestpp_options["panther_agent_restart_on_error"] = "true"
    pst.pestpp_options["panther_agent_no_ping_timeout_secs"] = 3600
    pst.pestpp_options["panther_echo"] = os.environ.get("PEST_PANTHER_ECHO", "true")

def pest_noptmax(default):
    """NOPTMAX of this round: PEST_NOPTMAX_OVERRIDE or the default."""
    raw = os.environ.get("PEST_NOPTMAX_OVERRIDE", "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError("PEST_NOPTMAX_OVERRIDE must be an integer, got {!r}".format(raw)) from exc
    if value < 0:
        raise ValueError("PEST_NOPTMAX_OVERRIDE must be >= 0, got {}".format(value))
    return value

def pest_int_env(name, default, minimum=None):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError("{} must be an integer, got {!r}".format(name, raw)) from exc
    if minimum is not None and value < minimum:
        raise ValueError("{} must be >= {}, got {}".format(name, minimum, value))
    return value

def pest_option_env(name, default):
    value = os.environ.get(name, "").strip()
    return value or default

def adjustable_parameter_count(pst):
    """Number of adjustable (not fixed/tied) parameters of the control file, or None."""
    try:
        count = int(pst.npar_adj)
        return count if count > 0 else None
    except Exception:
        pass
    try:
        transforms = pst.parameter_data["partrans"].astype(str).str.lower()
        count = int((~transforms.isin(["fixed", "tied"])).sum())
        return count if count > 0 else None
    except Exception:
        return None

def default_maxsing(pst):
    """max(30, adjustable parameters), so that no update direction is truncated."""
    count = adjustable_parameter_count(pst)
    return max(30, count or 0)

def adjust_pest_control_file_glm(pst_file):
    pst = pyemu.Pst(pst_file)

    # One posterior draw after GLM; no Monte Carlo inside the iterations, and the
    # lambda trials alone choose the accepted upgrade.
    pst.pestpp_options["glm_num_reals"] = pest_int_env("PEST_GLM_NUM_REALS", 1, minimum=0)
    pst.pestpp_options["glm_accept_mc_phi"] = "false"
    pst.pestpp_options["glm_iter_mc"] = "false"
    # Prior-covariance normal equations: MAXSING and EIGTHRESH regularise the update.
    pst.pestpp_options["glm_normal_form"] = "prior"

    pst.control_data.relparmax = 5.0
    pst.control_data.facparmax = 5.0
    pst.control_data.facorig = 0.001

    # Iteration limit and stopping criteria (phi and parameter change).
    pst.control_data.noptmax = pest_noptmax(8)
    pst.control_data.phiredstp = 1.0e-4
    pst.control_data.nphistp = 3
    pst.control_data.nphinored = 3
    pst.control_data.relparstp = 5.0e-4
    pst.control_data.nrelpar = 3

    # Levenberg-Marquardt lambdas and step scale factors: 6 x 3 = 18 trial runs.
    pst.pestpp_options["lambdas"] = pest_option_env("PEST_GLM_LAMBDAS", "0.01,0.1,1,10,100,1000")
    pst.pestpp_options["lambda_scale_fac"] = pest_option_env("PEST_GLM_LAMBDA_SCALE_FAC", "0.75,1.0,1.1")

    # Retries of one failed parameter set (not a budget of failed runs).
    pst.pestpp_options["max_run_fail"] = pest_int_env("PEST_MAX_RUN_FAIL", 3, minimum=1)
    configure_panther_run_manager(pst)

    # SVD: keep every direction except numerically weak ones.
    pst.svd_data.maxsing = pest_int_env("PEST_GLM_MAXSING", default_maxsing(pst), minimum=1)
    pst.svd_data.eigthresh = 1e-06

    write_pest_control_file(pst, pst_file)
    print(f"PEST++ control file updated: {pst_file}")


input_pst_file = sys.argv[1]
restore_parameter_precision(input_pst_file)
adjust_pest_control_file_glm(input_pst_file)
