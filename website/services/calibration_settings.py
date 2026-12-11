"""Task-specific Smart Tune policy selected during administrator approval."""


def smart_tune_enabled(job=None) -> bool:
    policy = (job or {}).get("metadata", {}).get("smart_tune_policy", {})
    value = policy.get("enabled", True)
    if not isinstance(value, bool):
        raise ValueError("Task Smart Tune policy must be a boolean.")
    return value
