# Helix Stadium MCP — improvement backlog

Running list of open/possible improvements, so they aren't lost. Ordered roughly
by value-per-effort. Update statuses as items land.

For architecture-level sequencing and design rationale, see
[`docs/IMPROVEMENT_DESIGN.md`](docs/IMPROVEMENT_DESIGN.md).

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

## 8. Grow the tone knowledge — IN PROGRESS (cheap, ongoing)
`tone_knowledge.json` now has 17 generic genre/use-case recipes, broader amp/cab
pairings, and an expanded adjustments map. Current additions cover indie edge,
country/surf, Vox chime, shoegaze, 80s lead, prog lead, doom fuzz, punk crunch,
vintage/modern bass, and jazz clean. A guard test
(`test_tone.py::test_recipe_models_and_params_resolve_against_catalog`) verifies
every recipe's models/params exist in the catalog, so additions can't silently
break. This can continue growing over time with more genres, artist-adjacent
starting points, and "make it ___" goals. (Note: the user's personal "Hysteria"
chain is intentionally NOT shipped here — kept private in user memory.)

---

## 9. `set_param` mis-routes harness params (e.g. Sidechain) — FIXED (hardware-confirmed)
`set_param` and `enable_snapshot_control` used to always write through the
numbered-param path (`session.set_param_value`, `/ParamValueSet`), even when the
resolved param was catalog-flagged `"harness": true` (e.g. every dynamics/filter
block's "Sidechain"). Harness params live in a separate on-device structure
(`helix/editbuffer.py`'s `harness_params`, written via
`session.set_harness_param_value` / `/HarnessParamValueSet`) that `restore`/
`move_block` already handled correctly. Because a harness param's catalog `id`
often collides with a real numbered param's `id` on the same model (e.g.
Rochester Comp: `Sidechain` id=1 vs `Gain` id=1), `set_param("...", "Sidechain",
...)` silently failed to change the field — confirmed live against p35x1.local
(see `docs/TECHNICAL_DETAILS.md` → "Harness parameter writes").

**Fix (this change):** `ModelParam` now carries a `harness` flag, backfilled at
catalog-load time from `generated/helix-models/all_models.json` (the markdown
knowledge files `mcp/helix_mcp/catalog.py` parses at runtime don't carry the flag
themselves). `set_param` and `enable_snapshot_control` (`mcp/helix_mcp/tools.py`)
now check `param_def.harness` and dispatch to `session.set_harness_param_value`
instead of the numbered-param verb when set. `Model.get_param` (id-based lookups)
now skips harness entries so a colliding numbered id can't resolve to the wrong
definition; a new `Model.get_harness_param` does the harness-only lookup.
`get_current_patch` (`mcp/helix_mcp/formatting.py`) now also surfaces harness
param values (previously invisible in the patch summary), so read-back
verification is actually possible. Regression tests: unit-level in
`mcp/tests/test_server_tools.py::TestSetParamHarness` (passing, uses a synthetic
Rochester Comp fixture with the real Sidechain/Gain id=1 collision), live-hardware
in `mcp/tests/test_hardware_integration.py::test_harness_param_write_reaches_hardware`
(opt-in, mirrors the existing bool-param test — **ran green against p35x1.local**
via the project's own `.venv\Scripts\python.exe`; git-bash's `python` failed to
resolve the `.local` mDNS hostname, native Windows Python did not). A live
harness-flagged param was written, read back as actually changed, then restored.
Any already-running MCP server session still needs a restart before its live
`set_param`/`enable_snapshot_control` tools pick up this fix (tools only load at
startup).

---

# Codebase analysis 2026-07-02 — new findings

Full read-through of `helix/` + `mcp/helix_mcp/`. Baseline at time of analysis:
all 460 unit tests green; `ruff check` had 4 E731 errors from the uncommitted
harness fix (now fixed, see #10). Ordered bugs first, then improvements.

**Implementation pass 2026-07-02:** items 10-13, 15-19, 21, 22 fixed; 14
mitigated (the confirm gate now names the slot's current contents and flags
auto-picked slots; content-based blank detection stays open); 20 documented
(replaying per-snapshot values stays open); 23 partially closed with regression
tests (`TestConnectionLoss`, `TestCheckpointPresetGuard`,
`TestResolutionEdgeCases`, plus blobs/session/osc/presets cases). `restore`
gained a `force=` arg for the new preset-mismatch guard. All offline checks
green after the pass: ruff, pyright, 302 + 168 unit tests.

## 10. Ruff E731 lint failures in `tools.py` — DONE (fixed in this pass)
The harness-param fix introduced four `action = lambda s: ...` assignments in
`set_param` / `enable_snapshot_control` (`mcp/helix_mcp/tools.py`). `ruff check`
(which CI runs) failed on them. Rewritten as local `def action(s)` functions;
ruff is clean and both test suites still pass.

## 11. `SystemExit` raised from library code can kill the MCP server — DONE
`helix/blobs.py::build_property_blob` and `helix/session.py::do_agenda` raise
`SystemExit` when `msgpack` is missing. `HelixTools._run` catches
`HelixSessionError` / `ValueError` — not `SystemExit` — so any tool that reaches
these paths in an environment without msgpack terminates the whole MCP server
process instead of returning `{"ok": false}`. `session._encode_msgpack` already
does it right (raises `HelixSessionError`); make the other two match. Low
likelihood (msgpack is a hard dep in practice) but the failure mode is maximal.

## 12. Dead device connection never recovers — DONE (OSError handling + session drop)
`ConnectionManager` caches the session forever and has no health check. If the
Stadium reboots, sleeps, or Wi-Fi drops:
- The sockets are dead but `get_session()` keeps returning the stale session.
- With the default `raise_on_timeout=False`, every `request()` quietly returns
  `None`, so tools report misleading errors ("Could not read the live patch",
  save `no-ack`) instead of "device unreachable".
- A hard socket error (`ConnectionResetError` etc.) is an `OSError`, which
  `_run` does **not** catch — it escapes the tool call as an unstructured
  exception, and the dead session stays cached so every later call fails too.

Fix sketch: catch `OSError` in `_run` (and the hand-rolled try/except blocks) as
"connection lost", drop the cached session on it, and auto-reconnect once (or
tell the caller to re-run `connect`). Consider constructing the session with
`raise_on_timeout=True` in `ConnectionManager.connect` so timeouts surface as
typed errors instead of `None`s that each caller re-interprets differently.

## 13. Stale checkpoints can be restored onto the wrong preset — DONE
Checkpoints are cleared on `connect()` and on MCP-initiated `load_preset`, but
the user can switch presets **on the hardware** (footswitch/knob) without the
MCP noticing. `restore(confirm=true)` would then replay the old preset's signal
chain over the newly loaded one — exactly the "silent clobber" the tool tries to
prevent. Fix: record `get_active_preset_content_id()` in each checkpoint and
refuse (or warn + require an extra flag) when the active preset at restore time
differs. Cheap and testable with FakeSession.

## 14. `save_preset_as` auto-pick can clobber a real preset named "New Preset" — MITIGATED
Blank-slot detection is name-based (`_BLANK_PRESET_NAMES` = "", "new preset",
"empty"). A genuine user preset literally named "New Preset" is treated as a
free slot: auto-pick targets it and `dest_is_blank` **bypasses the overwrite
guard**, so it is silently overwritten. Consider confirming blankness by content
(e.g. `get_content_data` empty / factory-default blob) or at least including the
target's address+name in the `confirm` gate message so the user sees what will
be written (it already does the latter — verify wording makes the risk clear).

## 15. `_resolve_setlist_cid` passes unvalidated ints through — DONE
When an integer `setlist` matches neither a known cid nor a list index, the
method returns the number as-is. `browse_setlist(setlist=99)` then reports
`ok:true` with 0 presets and `setlist: null` instead of "no setlist matches
99". Return `None` in that branch so the existing error path fires.

## 16. `summarize_edit_buffer(max_params=0)` means "all", not "none" — DONE (0 now means none)
`_summarize_block` slices `combined[: max_params if max_params else None]`, so
`0` disables the cap instead of hiding params. `get_dsp_usage` calls with
`max_params=0` and silently does the extra work (it only reads dsp fields, so
output is unaffected). Make `0` mean "no params" (use `combined[:max_params]`
directly and skip the loop when 0) or rename the sentinel; today the docstring
("cap") and behavior disagree.

## 17. `retries` semantics are off-by-one and unlabelled — DONE (documented as total attempts)
`HelixSession(retries=1)` means **one attempt total** (`for attempt in
range(self.retries)`), i.e. no retry — the name suggests otherwise. Also note:
any retry re-sends the command, which double-applies non-idempotent ops (most
setters are idempotent; `/AddContentsToContainer` is not). Rename to
`attempts`, or make `retries=N` mean `N+1` attempts, and document the
idempotency caveat where it matters.

## 18. Protocol decode robustness nits — DONE
- `helix/osc.py::decode_osc`: unknown typetags advance the cursor by a fixed 4
  bytes; a `d` (double, 8 bytes) would desync all following args. Either
  support `d`/`h`-style tags explicitly or stop parsing on unknown tags.
- `helix/session.py::next_cmd_id` grows unbounded; after 2^31-1 commands
  `struct.pack(">i")` raises. Unreachable in practice; wrap at 2^31 anyway
  (one-liner).
- `helix/zmtp.py::recv_frame` only catches `TimeoutError`; a reset socket
  raises `ConnectionResetError` upward (see #12).

## 19. Repeated try/except boilerplate in `tools.py` — DONE (`_tool_errors` decorator)
~15 tool methods hand-roll the same
`NotConnectedError / HelixSessionError -> {"ok": false}` block that `_run`
already encapsulates, because they need the session before building the lambda.
A small decorator (or a `_with_session(fn)` helper that passes the session in)
would remove ~100 lines and guarantee new tools can't forget an except-arm
(today a forgotten arm = unstructured exception to the MCP client). Pairs well
with adding `OSError` handling from #12 in exactly one place.

## 20. `move_block` / `restore` drop snapshot-controlled values — DOCUMENTED (replay fix still open)
The replay primitives write each param once with `flags=-1` (the "no snapshot"
selector), so a moved/restored block loses per-snapshot values and controller
assignments (bypass state per snapshot survives via the block enable). `restore`
's docstring says snapshots aren't replayed; `move_block`'s tool description
does not. At minimum document it in `move_block`; longer-term, capture
`get_snapshot_targets` data in checkpoints and replay per-snapshot values.

## 21. Checkpoint memory growth — DONE (capped at 20, FIFO)
`_checkpoints` is unbounded; each entry is a full edit-buffer blob (tens of KB).
A long tone-design session accumulating hundreds is unlikely but free to guard:
cap at e.g. 20 with FIFO eviction, and say so in the `checkpoint` result.

## 22. Preset address validation has no upper bank bound — DONE (bounded by 128-preset capacity)
`presets.address_to_position("999A")` happily returns 3992; the caller then
reports "No preset at address 999A", which is fine, but `is_address` returning
true for impossible banks means a typo'd cid-like string ("101") vs address
("10A") ambiguity never errors early. Optional: accept a `max_banks` (32) and
reject beyond it.

## 23. Test/tooling gaps worth closing — PARTIAL (regression tests added; TypedDicts + live reconnect test open)
- No test covers `_resolve_setlist_cid` unknown-int fallthrough (#15) or the
  "New Preset"-named-preset clobber (#14) — add FakeSession cases alongside the
  fix.
- `pyright` is in the dev requirements and CI, but there are no type stubs for
  the msgpack-shaped dicts flowing through `session.py`; a couple of TypedDicts
  for the edit-buffer clipboard entries would catch key typos statically.
- The live hardware suite (`test_hardware_integration.py`) is opt-in; item #1's
  `restore`-verb probe is still the standing device task, and #12's reconnect
  behavior deserves a live test (power-cycle the device mid-session).
