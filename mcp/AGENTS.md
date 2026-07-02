# Integrating the Helix Stadium MCP server

A short guide for **AI agents** (and the developers wiring them up) that want to
drive a Line 6 Helix Stadium through this server. For human install/build details
see [README.md](README.md); this file is about *connecting an agent and calling the
tools correctly*.

## What this server is

An [MCP](https://modelcontextprotocol.io) server (stdio transport) that exposes a
Helix Stadium as a set of tools. It bundles a **model/parameter knowledge catalog**,
so an agent can speak in human terms — *"add a 2204 Mod amp on path 1 and set Drive
to 6"* — and the server resolves the model, converts the display value to the raw
wire value, and sends it over Wi-Fi.

- **Server name:** `helix-stadium`
- **Transport:** stdio (`python -m helix_mcp`)
- **Works offline:** catalog + tone tools need no device; only editing/inspection
  tools require a connection.

## Register the server

Pick whichever matches your MCP client. The command must launch the Python
interpreter from the environment where `helix-stadium-mcp` is installed.

**Claude Code**

```bash
# offline (catalog + tone tools only)
claude mcp add helix-stadium -- /path/to/.venv/bin/python -m helix_mcp

# pointed at a device
claude mcp add helix-stadium -e HELIX_HOST=helix.local -- /path/to/.venv/bin/python -m helix_mcp
```

**Generic MCP client (`mcp.json` / Claude Desktop config)**

```json
{
  "mcpServers": {
    "helix-stadium": {
      "command": "/path/to/.venv/bin/python",
      "args": ["-m", "helix_mcp"],
      "env": { "HELIX_HOST": "helix.local" }
    }
  }
}
```

On Windows use the full path to `python.exe` (e.g.
`C:\\path\\to\\.venv\\Scripts\\python.exe`). `uv run --project mcp python -m helix_mcp`
also works if you let uv manage the environment.

### Environment variables

| Variable          | Meaning                                  | Default |
| ----------------- | ---------------------------------------- | ------- |
| `HELIX_HOST`      | Device hostname/IP, or `auto` for mDNS   | unset   |
| `HELIX_PORT_2001` | Device→editor port                       | `2001`  |
| `HELIX_PORT_2002` | Editor→device port                       | `2002`  |
| `HELIX_BANK_SIZE` | Presets per bank for `3A`-style decoding | `4`     |

Without `HELIX_HOST` the catalog/tone tools still work; editing tools return a clear
"not connected" message. The Stadium must have **Remote Access enabled** and be on the
same network. `auto`/mDNS needs Bonjour/`dns-sd`; passing an explicit host is the
reliable path on Windows.

## The loop an agent should follow

1. **`get_status`** — is a device connected, what preset/snapshot is active, are there
   unsaved edits? If not connected, call **`connect`** (uses `HELIX_HOST`, or pass a
   host / `"auto"`).
2. **`get_current_patch`** — read the live signal chain (blocks, models, enabled
   state, key params, routing, per-path + total DSP estimate) *before* editing.
3. **Find models / starting points** — `search_models`, `get_model` (display ranges,
   units, enum labels), `tone_recipe` (genre/artist chains), `tone_adjust` (param
   moves for a goal).
4. **Edit** the live buffer. Batch related edits into one **`apply_actions`** call.
5. **`save_preset(confirm=true)`** — only when the user wants it persisted.

Re-read `get_current_patch` after substantial changes to confirm the result.

## Calling conventions that trip agents up

- **Block addressing.** `path` is `0` or `1`. `block` is the chain position:
  **1–12 = row A**, **15–26 = row B** (0/13/14/27 are input/output/split/join slots).
  Prefer `next_empty_block` / `append_block` over hand-computing positions.
- **`set_param` takes display values, not wire values.** Pass `Drive = 5`,
  `Mic = "67 Cond"`, `Polarity = "Inverted"`, `true`/`false`/`on`/`off`. The server
  reads the block to learn its model; pass `model=` to skip that lookup.
- **Edits are not permanent.** Everything lands in the **live edit buffer**.
  `save_preset` is **destructive and gated** behind `confirm=true`. `load_preset`
  discards unsaved edits unless you pass `save_first=true` or `force=true`.
- **Undo is in-session.** `checkpoint` snapshots the buffer in memory; `restore`
  rolls it back (live buffer only — never a stored preset; read-back verified).
- **Parallel layers.** For a summed Row A‖Row B blend call **`add_parallel_path`**,
  then add blocks to Row B (15–26). Don't hand-wire `set_split`/`set_join` for the
  common summed case.
- **Presets are addressable** by hardware label (`"3A"`), name (`"Again"`), or numeric
  content id, with an optional `setlist`. `browse_setlist` produces the address map.
- **DSP numbers are estimates.** `get_dsp_usage` is planning guidance summed from
  per-model estimates, not the device's hard ceiling.
- **Don't fight the limits.** Never try to bypass DSP, model-count, or routing limits.
  If an out-of-range edit is accepted, treat it as a bug to report, not a feature.

## Resources (read these for deeper context)

- `helix://help/tools` — extended notes/examples for tools whose inline descriptions
  are kept to one line.
- `helix://tone/recipes` — every curated tone recipe.
- `helix://tone/conventions` — the general signal-chain ordering convention.

## Tool map

| Area | Tools |
| ---- | ----- |
| Catalog (offline) | `search_models`, `get_model`, `list_categories` |
| Tone knowledge (offline) | `tone_recipe`, `tone_adjust` |
| Connection / status | `discover_devices`, `connect`, `get_status` |
| Inspection | `get_current_patch`, `get_dsp_usage`, `list_snapshots` |
| Undo (in-session) | `checkpoint`, `list_checkpoints`, `restore` |
| Editing | `set_block_model`, `insert_block`, `append_block`, `next_empty_block`, `clear_block`, `clear_all_blocks`, `move_block`, `set_block_enable`, `set_param`, `enable_snapshot_control`, `copy_path`, `set_split`, `set_join`, `set_input_source`, `set_output_destination`, `add_parallel_path` |
| Snapshots | `activate_snapshot`, `rename_snapshot`, `set_snapshot_color`, `copy_snapshot` |
| Setlists & presets | `list_setlists`, `browse_setlist`, `refresh_setlists`, `list_presets`, `load_preset`, `save_preset`, `save_preset_as`, `rename_preset` |
| Globals | `set_tempo`, `set_auto_cab`, `set_preset_notes` |
| Batch | `apply_actions` |

## Worked example

> *"Set up a clean+dirt parallel rhythm tone."*

```jsonc
// 1. inspect
get_current_patch {}

// 2. (optional) grab a starting chain
tone_recipe { "query": "rhythm" }

// 3. build it in one batch
apply_actions {
  "actions": [
    { "op": "add_parallel_path", "path": 0 },
    { "op": "append_block", "path": 0, "row": "A", "model": "US Double Nrm", "auto_cab": true },
    { "op": "append_block", "path": 0, "row": "B", "model": "2204 Mod", "auto_cab": true },
    { "op": "set_param", "path": 0, "block": 15, "param": "Drive", "value": 6 }
  ]
}

// 4. verify, then persist if asked
get_current_patch {}
save_preset { "confirm": true }
```

## Testing your integration without hardware

```bash
python -m unittest discover -s mcp/tests -t mcp
```

Catalog parsing and value conversion run against the real checked-in knowledge files;
editing tools are driven through a recording fake session, so the suite needs no device.
