# Helix Stadium MCP Server

An [MCP](https://modelcontextprotocol.io) server that lets an LLM (via Claude Code,
Claude Desktop, or any MCP client) help you **design tones and build patches** on a
Line 6 Helix Stadium.

It wraps two things from this repository:

- the **`helix` library** — device control over Wi-Fi (connect, inspect the edit
  buffer, set models/params, manage blocks, snapshots, presets, routing); and
- the **model knowledge** in `generated/helix-gpt-knowledge/upload-ready/*.md` —
  the catalog that maps human names (e.g. *2204 Mod*, *Drive*, *Mic*) to the numeric
  model/parameter IDs and value ranges the protocol needs. No proprietary Helix
  desktop app is required.

So you can say *"add a 2204 Mod amp on path 1 and set Drive to 6"* and the server
resolves the model, converts the display value to the raw wire value, and sends it.

> **Integrating an AI agent?** See [AGENTS.md](AGENTS.md) for a concise,
> agent-focused guide: registration snippets, the call loop to follow, the
> conventions that trip agents up, and a worked `apply_actions` example.

## Install (with uv)

From the repository root (`helix-stadium-tools/`):

```bash
uv venv                       # if you don't already have a .venv
uv pip install -e .           # the helix library
uv pip install -e ./mcp       # this MCP server
```

## Configure the device (optional, for live use)

The server reads the device endpoint from environment variables. Without them the
**catalog/inspection tools still work**; editing tools return a clear
"not connected" message.

| Variable          | Meaning                                   | Example          |
| ----------------- | ----------------------------------------- | ---------------- |
| `HELIX_HOST`      | Device hostname/IP, or `auto` for mDNS    | `helix.local`    |
| `HELIX_PORT_2001` | Device→editor port (default 2001)         | `2001`           |
| `HELIX_PORT_2002` | Editor→device port (default 2002)         | `2002`           |

> On Windows, mDNS (`auto`) needs Bonjour/`dns-sd` installed. Passing an explicit
> `HELIX_HOST` is the reliable path. The Stadium must have Remote Access enabled and
> be on the same network.

## Register with Claude Code

```bash
claude mcp add helix-stadium -- /path/to/.venv/bin/python -m helix_mcp
```

To point it at a device, add the env var:

```bash
claude mcp add helix-stadium -e HELIX_HOST=helix.local -- /path/to/.venv/bin/python -m helix_mcp
```

(`uv run --project mcp python -m helix_mcp` also works if you prefer uv to manage
the environment.)

## Run standalone (stdio)

```bash
python -m helix_mcp
```

## Tools

**Catalog (work offline, no device):** `search_models` (relevance-ranked),
`get_model` (display values by default; pass `raw=true` for wire values,
`descriptions=false` for a terser list), `list_categories`

**Tone knowledge (work offline, no device):** `tone_recipe` (curated genre/artist
starting-point chains with model names + musical starting params + chain-order
notes), `tone_adjust` (concrete param moves for goals like *brighter*, *tighter*,
*more aggressive*). Also exposed as resources `helix://tone/recipes` and
`helix://tone/conventions`.

**Connection / status:** `discover_devices`, `connect`, `get_status`

**Inspection:** `get_current_patch` (signal chain per path with block roles —
input/output/split/join/block — a routing summary, and per-path + total DSP
estimates), `get_dsp_usage` (per-path + total DSP estimate and the heaviest
blocks, for planning before you overrun the chip), `list_snapshots`

**Undo (in-session):** `checkpoint` (snapshot the live buffer in memory — pure
read), `list_checkpoints`, `restore` (revert the live buffer to a checkpoint;
confirm-gated, read-back verified, never touches stored presets)

**Editing (live edit buffer):** `set_block_model`, `insert_block`, `append_block`
(add a model to the end of a row), `next_empty_block` (find the next free slot),
`clear_block`, `clear_all_blocks`, `move_block`, `set_block_enable`, `set_param`,
`enable_snapshot_control`, `copy_path`, `set_split`, `set_join`

**Snapshots:** `activate_snapshot`, `rename_snapshot`, `set_snapshot_color`,
`copy_snapshot`

**Setlists & presets:** `list_setlists`, `browse_setlist` (auto-discovers the
setlist's structure and labels every preset with a hardware address like `3A`),
`refresh_setlists`, `list_presets`, `load_preset`, `save_preset` (gated — see
below), `save_preset_as` (save the current sound to a *different* slot / "Save
As" — target an address/name/cid or omit it to auto-pick the first empty slot,
optionally `name` it; gated by `confirm`, and `overwrite` to replace a non-blank
preset), `rename_preset`

`load_preset` / `save_preset` / `rename_preset` accept a **hardware address**
(`"3A"`), a **preset name** (`"Again"`), or a numeric **content id** — and an
optional `setlist` (name / list index / cid, default = active setlist). Addresses
map via the Helix grid of 32 banks × 4 (A–D); override the bank size with the
`HELIX_BANK_SIZE` env var if needed. `get_status` reports the active preset's
address, name, and setlist.

**Globals:** `set_tempo`, `set_auto_cab`, `set_preset_notes`

**Batch:** `apply_actions` — run a list of `{"op": ..., ...}` edits in order

### Block addressing

`path` is `0` or `1`. `block` is the position in the chain: **1–12** for row A,
**15–26** for row B (0/13/15/27 are the input/output positions).

### `set_param` values

`set_param` accepts natural inputs and converts them to raw wire values:

- float params: a display value, e.g. `Drive = 5` (mapped onto the param's range);
- enum params: a label, e.g. `Mic = "67 Cond"` (or the raw index);
- bool params: `true`/`false`/`on`/`off` or a label like `Inverted`.

If you don't pass `model=`, the server reads the edit buffer to learn which model is
at that block.

### Snapshot-controlled parameters

Use `enable_snapshot_control` to make a specific block parameter follow snapshots:

```json
{"path": 0, "block": 1, "param": "Drive"}
```

It resolves model/parameter names the same way `set_param` does. Omit `value` to
preserve the current value, or pass `value` to set the selected snapshot's value
while enabling control. `snapshot_index` defaults to the active snapshot.

### Safety

- Edits apply to the **live edit buffer** and are **not permanent** until saved.
- **`save_preset` overwrites the stored preset and requires `confirm=true`.**
- `checkpoint`/`restore` are **session-local and in-memory** (not durable across
  restarts). `restore` writes only the live buffer; the edit-buffer write path is
  experimental (read-back verified, reports `verified:false` if the firmware
  rejects it) and pending live-device confirmation.
- DSP figures are **per-model estimates** summed across enabled blocks — planning
  guidance, not the device's absolute ceiling.
- The server does not attempt to bypass DSP, model-count, or routing limits.

## Tests (no hardware required)

```bash
python -m unittest discover -s mcp/tests -t mcp
```

Catalog parsing and value conversion are tested against the real checked-in
knowledge files; the editing tools are driven through a recording fake session,
so the full suite runs without a device.
