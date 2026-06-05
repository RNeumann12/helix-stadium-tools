"""Human-readable explanations for Helix device status codes.

The device acknowledges some commands with a ``/status [cmdId, code, flag]``
tuple. A non-zero ``(code, flag)`` means the command was rejected, but the raw
numbers are opaque. This module maps the ones observed in real sessions to a
plain-language explanation plus an actionable hint, so a tool error reads like
"Invalid routing -- the split/join node doesn't exist..." instead of
"status=(-4, 1)".

Keep this conservative: only map codes we actually understand. Unknown codes
get a generic message and still carry the raw tuple for debugging.
"""

from __future__ import annotations

# (code, flag) -> (short explanation, actionable hint)
_STATUS_MEANINGS: dict[tuple[int, int], tuple[str, str]] = {
    (-4, 1): (
        "Invalid routing",
        "The split/join node doesn't exist at that position, or the link is not "
        "allowed. To build a parallel layer use add_parallel_path; set_split / "
        "set_join only reconfigure a split/join block that already exists.",
    ),
}

# Fallbacks keyed on the code alone, when the exact (code, flag) isn't mapped.
_CODE_MEANINGS: dict[int, str] = {
    -4: "Invalid routing or parameter for this command.",
    -3: "The command target (block/position/preset) was not found.",
    -2: "The command arguments were rejected by the device.",
    -1: "The device rejected the command.",
}


def explain_status(status_values) -> dict | None:
    """Explain a device status tuple.

    Parameters
    ----------
    status_values:
        An iterable of the status ints, typically ``(code, flag)``.

    Returns
    -------
    dict | None
        ``{"message": str, "hint": str | None, "raw_status": [..]}`` when the
        status is non-zero, or ``None`` when the status is all-zero / empty
        (i.e. not an error worth explaining).
    """
    try:
        values = [int(v) for v in status_values]
    except (TypeError, ValueError):
        return None
    if not values or not any(values):
        return None

    code = values[0]
    flag = values[1] if len(values) > 1 else 0
    mapped = _STATUS_MEANINGS.get((code, flag))
    if mapped is not None:
        message, hint = mapped
        return {"message": message, "hint": hint, "raw_status": values}
    generic = _CODE_MEANINGS.get(code)
    return {
        "message": generic or f"The device rejected the command (status {tuple(values)}).",
        "hint": None,
        "raw_status": values,
    }
