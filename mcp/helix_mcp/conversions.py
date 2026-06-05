"""Convert between user-facing display values and raw wire values.

The device protocol always carries the *raw* parameter value (floats are
normalized 0..1, enums/ints are 0-based indexes, bools are 0/1). The catalog
knows each parameter's display range, raw range, and enum labels, so these
helpers let the MCP tools accept natural inputs like ``Drive 5`` or
``Mic "67 Cond"`` and translate them into the right wire value.
"""

from __future__ import annotations

from .catalog import ModelParam, normalize_query


class ConversionError(ValueError):
    """Raised when a value can't be mapped onto a parameter's range."""


_TRUE_TOKENS = {"1", "true", "yes", "on", "enabled", "enable"}
_FALSE_TOKENS = {"0", "false", "no", "off", "disabled", "disable"}


def _coerce_number(value):
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _enum_index(param: ModelParam, value) -> int:
    """Resolve a value to an enum index (raw value) for ``i``/``b`` params."""
    values = param.valid_values or []
    # Direct label match (case/punctuation-insensitive).
    needle = normalize_query(value)
    for idx, label in enumerate(values):
        if normalize_query(label) == needle:
            return idx
    # Boolean-style tokens for two-state params.
    if isinstance(value, bool) or needle in _TRUE_TOKENS or needle in _FALSE_TOKENS:
        truthy = bool(value) if isinstance(value, bool) else needle in _TRUE_TOKENS
        idx = 1 if truthy else 0
        if values and idx >= len(values):
            idx = len(values) - 1
        return idx
    # Numeric index / raw value.
    num = _coerce_number(value)
    if num is not None and float(num).is_integer():
        idx = int(num)
        lo = int(param.raw_min) if param.raw_min is not None else 0
        hi = int(param.raw_max) if param.raw_max is not None else (len(values) - 1 if values else idx)
        if lo <= idx <= hi:
            return idx
    labels = ", ".join(repr(v) for v in values) if values else "(none)"
    raise ConversionError(
        f"value {value!r} is not valid for enum parameter {param.name!r}; choose one of: {labels}"
    )


def to_raw(param: ModelParam, value):
    """Map a display value (or enum label / bool) to the raw wire value.

    Returns a tuple ``(raw_value, value_type)`` where ``value_type`` is the tag
    expected by ``HelixSession.set_param_value`` ("f", "i", or "b").
    """
    if param.is_enum or param.type in ("i", "b"):
        idx = _enum_index(param, value)
        return idx, ("b" if param.type == "b" else "i")

    # Continuous float parameter: linear map [disp_min, disp_max] -> [raw_min, raw_max].
    num = _coerce_number(value)
    if num is None:
        raise ConversionError(f"value {value!r} is not numeric for parameter {param.name!r}")

    dmin, dmax = param.disp_min, param.disp_max
    rmin = param.raw_min if param.raw_min is not None else 0.0
    rmax = param.raw_max if param.raw_max is not None else 1.0

    if dmin is None or dmax is None or dmin == dmax:
        # No usable display range -- treat the input as already raw, clamped.
        raw = _clamp(num, rmin, rmax)
        return raw, "f"

    clamped = _clamp(num, min(dmin, dmax), max(dmin, dmax))
    frac = (clamped - dmin) / (dmax - dmin)
    raw = rmin + frac * (rmax - rmin)
    raw = round(_clamp(raw, min(rmin, rmax), max(rmin, rmax)), 6)
    return raw, "f"


def to_display(param: ModelParam, raw_value):
    """Inverse of :func:`to_raw`, for human-readable patch summaries."""
    if param.is_enum:
        try:
            idx = int(round(_coerce_number(raw_value)))
        except (TypeError, ValueError):
            return raw_value
        values = param.valid_values or []
        if 0 <= idx < len(values):
            return values[idx]
        return idx
    if param.type == "b":
        return bool(round(_coerce_number(raw_value) or 0))

    num = _coerce_number(raw_value)
    if num is None:
        return raw_value
    dmin, dmax = param.disp_min, param.disp_max
    rmin = param.raw_min if param.raw_min is not None else 0.0
    rmax = param.raw_max if param.raw_max is not None else 1.0
    if dmin is None or dmax is None or rmin == rmax:
        return round(num, 4)
    frac = (num - rmin) / (rmax - rmin)
    disp = dmin + frac * (dmax - dmin)
    return round(disp, 2)


def _clamp(value, lo, hi):
    return max(lo, min(hi, value))
