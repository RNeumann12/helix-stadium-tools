"""Turn the raw edit-buffer state into a human-readable patch summary.

This is what the LLM "reads" before deciding how to edit a sound: per path, the
occupied positions with their model names (resolved via the catalog), enabled
state, key parameters as display values, and the **routing** -- which rows are
used, whether the signal is series or parallel, and any split/join links.

Block roles are derived without the proprietary model definitions:
- positions 0 / 14 are the row A / row B **inputs**;
- positions 13 / 27 are the row A / row B **outputs**;
- split blocks are model ids 474-477, join blocks are model id 478
  (from ``helix.session``);
- everything else is a signal **block** (amp / cab / effect).
"""

from __future__ import annotations

from helix.editbuffer import extract_flow_clipboard, normalize_edit_buffer
from helix.session import JOIN_MODEL_IDS, SPLIT_MODEL_IDS

from .catalog import ModelCatalog
from .conversions import to_display

# Flow index i maps to Path i+1.
_PATH_LABELS = {0: "Path 1", 1: "Path 2"}

# Row A occupies positions 0..13, row B occupies positions 14..27.
_INPUT_POSITIONS = {0: "A", 14: "B"}
_OUTPUT_POSITIONS = {13: "A", 27: "B"}
# extract_flow_clipboard's default omits position 14 (input B); include it so the
# routing view captures the row B input when a parallel path is in use.
_ALL_POSITIONS = (0, 14, *range(1, 13), 13, *range(15, 27), 27)

# Output models that route a row's signal into path 2 / both rows rather than a
# physical jack -- their presence on row B is an explicit merge (summed parallel).
_MERGE_OUTPUT_IDS = {779, 788}  # "Path 2A", "Path 2A+B"


def _role(position: int, model_id) -> str:
    if isinstance(model_id, int) and model_id in SPLIT_MODEL_IDS:
        return "split"
    if isinstance(model_id, int) and model_id in JOIN_MODEL_IDS:
        return "join"
    if position in _INPUT_POSITIONS:
        return "input"
    if position in _OUTPUT_POSITIONS:
        return "output"
    return "block"


def _row_of(position: int) -> str:
    return "A" if position <= 13 else "B"


def summarize_edit_buffer(raw_state, catalog: ModelCatalog, max_params: int = 6) -> dict:
    """Build a JSON-friendly summary of the current patch, including routing.

    Parameters
    ----------
    raw_state:
        The value returned by ``HelixSession.get_edit_buffer_state()``.
    catalog:
        Used to resolve model ids -> names and raw param values -> display values.
    max_params:
        Cap on parameters shown per signal block (keeps the summary skimmable).
        ``0`` omits parameters entirely (used by DSP-only summaries).
    """
    state = normalize_edit_buffer(raw_state)
    if state is None:
        return {"paths": [], "note": "No edit buffer state available."}

    flows = state.get("sfg_", {}).get("flow", [])
    paths = []
    total_dsp = 0.0
    any_dsp = False
    for flow_index in range(len(flows)) if isinstance(flows, list) else []:
        blocks = [
            _summarize_block(entry, catalog, max_params)
            for entry in extract_flow_clipboard(state, flow_index, positions=_ALL_POSITIONS)
        ]
        path_dsp = _path_dsp_estimate(blocks)
        if path_dsp is not None:
            total_dsp += path_dsp
            any_dsp = True
        paths.append(
            {
                "path": flow_index,
                "label": _PATH_LABELS.get(flow_index, f"Path {flow_index + 1}"),
                "blocks": blocks,
                "routing": _describe_routing(blocks),
                "dsp_estimate": path_dsp,
            }
        )
    result = {"paths": paths}
    if any_dsp:
        # An estimate summed from per-model DSP figures; the device's absolute
        # ceiling is firmware-specific, so this is guidance, not a hard limit.
        result["dsp_estimate_total"] = round(total_dsp, 1)
    return result


def _path_dsp_estimate(blocks: list[dict]) -> float | None:
    """Sum the DSP estimate of the enabled signal blocks on a path (None if unknown)."""
    total = 0.0
    seen = False
    for b in blocks:
        if b.get("role") == "block" and b.get("enabled", True) and isinstance(b.get("dsp_estimate"), (int, float)):
            total += float(b["dsp_estimate"])
            seen = True
    return round(total, 1) if seen else None


def _summarize_block(entry: dict, catalog: ModelCatalog, max_params: int) -> dict:
    position = entry.get("position")
    model_id = entry.get("model_id")
    role = _role(position, model_id)
    model = catalog.get_model(model_id) if isinstance(model_id, int) else None

    if model:
        name = model.name
    elif role == "input":
        name = f"Input {_INPUT_POSITIONS.get(position, '')}".strip()
    elif role == "output":
        name = f"Output {_OUTPUT_POSITIONS.get(position, '')}".strip()
    elif role in ("split", "join"):
        name = role.capitalize()
    else:
        name = f"<unknown model {model_id}>"

    summary = {
        "position": position,
        "row": _row_of(position),
        "role": role,
        "model_id": model_id,
        "model": name,
        "enabled": entry.get("enabled", True),
    }
    if model:
        summary["category"] = model.category
        if role == "block" and model.dsp is not None:
            summary["dsp_estimate"] = model.dsp

    # Only show parameters for known signal blocks; I/O and routing block params
    # need the proprietary model definitions to name meaningfully.
    # max_params == 0 means "no parameters" (not "unlimited").
    if role == "block" and model is not None and max_params > 0:
        params = []
        # Ordinary and harness params (e.g. a dynamics block's Sidechain) live in
        # separate on-device structures with overlapping id spaces, so each side
        # must be resolved against its own table (get_param / get_harness_param)
        # rather than a single id lookup that could match the wrong one.
        combined = [(p, False) for p in entry.get("params", [])]
        combined += [(p, True) for p in entry.get("harness_params", [])]
        for p, is_harness in combined[:max_params]:
            param_def = (
                model.get_harness_param(p.get("param_id")) if is_harness else model.get_param(p.get("param_id"))
            )
            if param_def is not None:
                params.append(
                    {
                        "name": param_def.name,
                        "value": to_display(param_def, p.get("value")),
                        "unit": param_def.unit or None,
                    }
                )
        if params:
            summary["params"] = params

    link_flow = entry.get("link_flow")
    link_position = entry.get("link_position")
    if isinstance(link_flow, int) and isinstance(link_position, int):
        summary["link"] = {"path": link_flow, "position": link_position}
    return summary


def _describe_routing(blocks: list[dict]) -> dict:
    """Summarize the topology of one path from its classified blocks.

    Beyond split/join nodes, this detects the **summed-parallel** routing the
    hardware uses for a Row A||Row B layer: row B's output points at the same
    destination as row A's (or at a path-merge output), so the two rows sum.
    That is reported truthfully instead of as "two independent rows".
    """
    rows_used = {"A": False, "B": False}
    io = {}  # (role, row) -> model_id
    splits = []
    joins = []
    for b in blocks:
        if b["role"] == "block":
            rows_used[b["row"]] = True
        elif b["role"] == "split":
            splits.append(b)
        elif b["role"] == "join":
            joins.append(b)
        elif b["role"] in ("input", "output"):
            io[(b["role"], b["row"])] = b.get("model_id")

    active_rows = [r for r, used in rows_used.items() if used]

    in_a, in_b = io.get(("input", "A")), io.get(("input", "B"))
    out_a, out_b = io.get(("output", "A")), io.get(("output", "B"))
    shared_output = out_a is not None and out_a == out_b
    mirrored_input = in_a is not None and in_a == in_b
    merge_output = out_b in _MERGE_OUTPUT_IDS
    both_rows = rows_used["A"] and rows_used["B"]
    summed = both_rows and (shared_output or merge_output)

    if splits or joins:
        topology = "parallel"
    elif summed:
        topology = "parallel (summed via shared I/O)"
    elif both_rows:
        topology = "dual-row"
    else:
        topology = "series"

    parts = []
    if topology == "series":
        parts.append(f"Series chain on row {active_rows[0]}" if active_rows else "Empty path")
    elif topology == "dual-row":
        parts.append("Two independent rows (A and B)")
    elif summed:
        how = "shared output destination" if shared_output else "row B output merges into row A"
        mirror = " with mirrored input source" if mirrored_input else ""
        parts.append(f"Row A and Row B run in parallel and sum ({how}{mirror})")
    else:
        parts.append("Parallel routing")
    for s in splits:
        link = s.get("link")
        dest = f" -> path {link['path']} pos {link['position']}" if link else ""
        parts.append(f"split at pos {s['position']}{dest}")
    for j in joins:
        link = j.get("link")
        src = f" <- path {link['path']} pos {link['position']}" if link else ""
        parts.append(f"join at pos {j['position']}{src}")

    result = {
        "topology": topology,
        "rows_in_use": active_rows,
        "splits": [s["position"] for s in splits],
        "joins": [j["position"] for j in joins],
        "summary": "; ".join(parts),
    }
    if summed:
        result["summed_parallel"] = True
    return result
