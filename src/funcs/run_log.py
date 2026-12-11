"""Stage lines and warnings of one preprocess run, summarised at the end and in input/preprocess_summary.json.

The warnings of each stage are kept in input/.stage_warnings.json and repeated when a later run reuses the stage.
"""
import json
import os
import time

STAGE_WARNINGS_FILE = ".stage_warnings.json"
REUSED_MARK = "(from reused stage '{name}')"
# Statuses of a stage that ran its work (its warnings replace the stored ones).
FRESH_STATUSES = ("rebuilt", "done")


class RunLog:
    def __init__(self):
        self.stages = []
        self.warnings = []
        self.started = time.time()
        self.stage_warnings_path = None

    def use_stage_warnings(self, input_folder):
        """Keep per-stage warnings in <input_folder>/.stage_warnings.json."""
        self.stage_warnings_path = os.path.join(str(input_folder), STAGE_WARNINGS_FILE)

    def _read_stage_warnings(self):
        try:
            with open(self.stage_warnings_path, "r", encoding="utf-8") as handle:
                stored = json.load(handle)
        except (OSError, ValueError, TypeError):
            return {}
        return stored if isinstance(stored, dict) else {}

    def record_stage_warnings(self, name, status, first_new):
        """Store the warnings of a stage that ran, or repeat (and return) the stored ones of a reused stage.

        first_new: len(self.warnings) before the stage ran.
        """
        if not self.stage_warnings_path or not os.path.isdir(os.path.dirname(self.stage_warnings_path)):
            return []
        new = list(self.warnings[first_new:])
        stored = self._read_stage_warnings()
        if status in FRESH_STATUSES:
            if stored.get(name, []) != new:
                stored[name] = new
                if not new:
                    stored.pop(name)
                tmp = self.stage_warnings_path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as handle:
                    json.dump(stored, handle, indent=2, sort_keys=True)
                os.replace(tmp, self.stage_warnings_path)
            return []
        if status != "reused":
            return []
        mark = REUSED_MARK.format(name=name)
        carried = []
        for text in stored.get(name, []):
            if not isinstance(text, str) or text in new:
                continue
            line = f"{text} {mark}"
            print("WARNING: " + line)
            self.warnings.append(line)
            carried.append(line)
        return carried

    def warn(self, message):
        text = str(message)
        print("WARNING: " + text)
        self.warnings.append(text)

    def stage(self, name, status, reason="", seconds=0.0):
        """Record and print one stage line. status: reused | rebuilt | skipped | checked."""
        entry = {"stage": name, "status": status, "reason": reason or "", "seconds": round(float(seconds), 1)}
        self.stages.append(entry)
        print(self.format_stage(entry))
        return entry

    @staticmethod
    def format_stage(entry):
        text = f"stage {entry['stage']}: {entry['status']}"
        if entry.get("reason"):
            text += f" ({entry['reason']})"
        return text + f" | {entry['seconds']:.1f} s"

    def summary_lines(self):
        lines = ["== Preprocess summary =="]
        lines += ["  " + self.format_stage(entry) for entry in self.stages]
        lines.append(f"  total: {time.time() - self.started:.1f} s")
        if self.warnings:
            lines.append(f"  {len(self.warnings)} WARNING(s):")
            lines += [f"    - {text}" for text in self.warnings]
        else:
            lines.append("  no warnings")
        return lines

    def write(self, path, extra=None):
        payload = {
            "stages": self.stages,
            "warnings": self.warnings,
            "total_seconds": round(time.time() - self.started, 1),
        }
        if extra:
            payload.update(extra)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
        return payload


LOG = RunLog()


def warn(message):
    """Print a WARNING line and keep it for the end-of-run summary."""
    LOG.warn(message)


def timed(name):
    """Context manager: ``with timed("begin") as t:`` then ``t.done("reused", reason)``."""
    return _StageTimer(name)


class _StageTimer:
    def __init__(self, name):
        self.name = name
        self.status = "rebuilt"
        self.reason = ""
        self.start = None

    def __enter__(self):
        self.start = time.perf_counter()
        return self

    def done(self, status, reason=""):
        self.status = status
        self.reason = reason

    def __exit__(self, exc_type, exc, tb):
        seconds = time.perf_counter() - self.start
        if exc_type is not None:
            LOG.stage(self.name, "failed", f"{exc_type.__name__}: {exc}", seconds)
            return False
        LOG.stage(self.name, self.status, self.reason, seconds)
        return False
