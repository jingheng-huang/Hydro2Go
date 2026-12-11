"""File and folder names of the calibration workflow.

PEST++ GLM runs from one calibration folder and writes one run report:

  Runmodel/Run_calibration/                  calibration folder
  run_calibration-linux.sh / -windows.cmd    launchers in that folder
  Runmodel/calibration_run_report.csv        run report (+ <report stem>_columns.json)
  Runmodel/calibration_simu_files/           per-run saved simulations
  [Calibration] calibration_flag, calibration_runpath, calibration_save_simu

Pure standard library: imported by the model runtime, src/ and website/.
"""

CALIBRATION_DIR = 'Run_calibration'
LAUNCHER_LINUX = 'run_calibration-linux.sh'
LAUNCHER_WINDOWS = 'run_calibration-windows.cmd'
REPORT_FILE = 'calibration_run_report.csv'
SIMU_DIR = 'calibration_simu_files'
RUNTIME_CHECKS = 'calibration_runtime_checks.py'


def is_calibration_dir_name(name):
    """True for Run_calibration and its copies (Run_calibration_glm, Run_calibration2)."""
    return str(name).lower().startswith(CALIBRATION_DIR.lower())
