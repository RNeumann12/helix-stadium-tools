# Helix Stadium MCP — improvement backlog

Running list of open/possible improvements, so they aren't lost. Ordered roughly
by value-per-effort. Update statuses as items land.

Status legend: **OPEN** (not started) · **IN PROGRESS** · **DONE** · **NEEDS DEVICE** (code ready, needs live verification).

---

## 1. `restore` verb verification — NEEDS DEVICE
`restore` is implemented and unit-tested, but it writes the live edit buffer via an
**unconfirmed `/EditBufferStateSet`** OSC verb (`helix/session.py::set_edit_buffer_blob`).
It is read-back verified and never touches stored presets, so it's safe, but the verb
is a guess.

**To close:** at the device (p35x1.local) run `checkpoint` → change a param →
`restore(confirm=true)` → confirm the buffer reverts. If it reports `verified:false`,
find the real edit-buffer write command and fix `set_edit_buffer_blob`.

While at the device, also probe whether the firmware exposes an actual **DSP meter**
(real % used) — if so, surface it in `get_dsp_usage` alongside the estimate (see #5).

---

## 2. Save As — DONE
`save_preset_as` saves the current edit buffer to a *different* slot (or auto-picks
the first empty "New Preset" slot), optionally naming it. Confirm-gated; `overwrite`
required to replace a non-blank preset; saving to a non-active slot preserves the
active preset's unsaved-edits flag (via the new `clear_edited` arg on
`save_preset_with_cid`). Verified by read-back. Tests in
`mcp/tests/test_server_tools.py::TestSaveAs`.

---

## 3. Next-empty-slot / `append_block` helper — DONE
Two new tools remove the position math when adding blocks:
- `next_empty_block(path, row="A")` — read-only; returns the slot `append_block`
  would use (right after the last occupied block, or the first slot on an empty
  row), plus `occupied`, `empty_positions`, and a `full` flag. No `get_current_patch`
  round-trip needed.
- `append_block(path, model, row="A", auto_cab=None)` — inserts a model at the end
  of the row in one call; errors cleanly (no write) when the row is full.

Both honour the row layout (A = 1–12, B = 15–26). `append_block` is also a batch op
for `apply_actions`. Tests in `mcp/tests/test_server_tools.py::TestAppendAndNextEmpty`.
(No device needed — built on the same edit-buffer read + `insert_block` write that
existing tools use.)

---

## 4. Controller / footswitch / expression-pedal assignments — OPEN (biggest)
No tools yet for assigning a parameter to the expression pedal, a footswitch, or a
controller ("put the wah on the expression pedal", "assign this to footswitch 3").
This is the largest remaining capability gap and needs protocol reverse-engineering
(capture the editor app assigning a controller, decode the messages) before any tool
can be written. Scope as its own effort.

---

## 5. Real DSP ceiling — OPEN
`get_dsp_usage` currently reports per-model **estimates** summed across blocks, not the
device's true headroom. If the firmware exposes a DSP meter (probe during #1), report
actual % used / remaining so the model knows real limits, not just relative cost.

---

## 6. `set_tempo` scope — DONE
`set_tempo(bpm, scope="global")` now takes a `scope` argument: `"global"` (default,
writes `global.tempo.bpm` — unchanged behaviour) or `"preset"` (writes
`preset.tempo.bpm`, the per-preset tempo used when Global Settings → Tempo Select is
"Per Preset"). Scope is case-insensitive; an unknown scope is rejected with a clear
error and makes no device call. Still a batch op for `apply_actions`, and the result
echoes the resolved `scope`. The third path `volatile.tempo.bpm` is read-only (the
live effective value) and intentionally not writable here. Tests in
`mcp/tests/test_server_tools.py::TestGlobals`. (No device needed — same generic
`set_property` write the global path already used.)

---

## 7. Tool-description / token overhead — DONE
Trimmed the verbose tool docstrings to one-liners that keep only what's needed to
*call* the tool (gating like `confirm=true`, position ranges, param semantics);
moved the rationale/examples/edge-cases into a new `helix://help/tools` resource
(`TOOL_HELP` dict in `server.py`), which is opt-in and not loaded every session.
Measured: always-loaded tool descriptions dropped from ~7713 chars (~1928 tokens)
to ~6425 chars (~1606 tokens), ~17% off, across the same 45 tools. Guard tests in
`mcp/tests/test_server_tools.py::TestServerWiring` keep every `TOOL_HELP` key tied
to a real tool and assert no tool ends up description-less. (No device needed.)

---

## 8. Grow the tone knowledge — OPEN (cheap, ongoing)
`tone_knowledge.json` has 6 generic genre recipes + an adjustments map. Easy to extend
with more genres and more "make it ___" goals. A guard test
(`test_tone.py::test_recipe_models_and_params_resolve_against_catalog`) already verifies
every recipe's models/params exist in the catalog, so additions can't silently break.
(Note: the user's personal "Hysteria" chain is intentionally NOT shipped here — kept
private in user memory.)
