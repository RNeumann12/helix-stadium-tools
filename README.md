# Helix Stadium MCP

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![MCP](https://img.shields.io/badge/MCP-server-7c3aed.svg)](https://modelcontextprotocol.io)

An **[MCP](https://modelcontextprotocol.io) server** that lets an LLM — through
Claude Code, Claude Desktop, or any MCP client — **design guitar tones and build
patches** on a Line 6 Helix Stadium over Wi-Fi.

You describe the sound in plain language; the server resolves human names to the
numeric model/parameter IDs the device protocol needs, converts your display
values to raw wire values, and sends them to the hardware:

> *"Add a 2204 Mod amp on path 1, set Drive to 6, then put a Tube Screamer in
> front of it."*

It works **offline** too: the model catalog, tone recipes, and parameter
knowledge are all checked in, so the search/inspection/tone tools run without a
device connected.

> **Unofficial community project.** Not affiliated with, endorsed by, or
> associated with Line 6, Yamaha Guitar Group, or Yamaha Corporation. See
> [disclaimer](#disclaimer) below.

---

## Contents

- [What you get](#what-you-get)
- [Requirements](#requirements)
- [Install](#install)
- [Connect to your Helix Stadium](#connect-to-your-helix-stadium)
- [Register with an MCP client](#register-with-an-mcp-client)
- [Quick check](#quick-check)
- [Tools](#tools)
- [Safety](#safety)
- [Tests](#tests)
- [Documentation](#documentation)
- [Credits](#credits)
- [Disclaimer](#disclaimer)
- [Licence](#licence)

## What you get

- **Natural-language tone design.** Say *"2204 Mod"*, *"Drive 6"*, *"Mic 67
  Cond"* — the server maps names to model/param IDs and display values to the
  raw wire values automatically.
- **A built-in knowledge catalog.** Curated genre/artist starting chains
  (`tone_recipe`), concrete "make it brighter/tighter/more aggressive" moves
  (`tone_adjust`), and a full searchable model/parameter catalog — **no
  proprietary Helix desktop app required**.
- **Live device control over Wi-Fi.** Inspect the edit buffer, set models and
  params, add/move/clear blocks, manage parallel paths, snapshots, setlists, and
  presets.
- **Guard rails.** Edits hit the live edit buffer and are never persisted until
  you explicitly save; `save_preset` is gated behind `confirm=true`; in-session
  `checkpoint`/`restore` give you undo without ever touching stored presets.

## Requirements

- **Python 3.10+**
- A Line 6 **Helix Stadium** with **Remote Access enabled**, on the same network
  (only needed for live device control — the catalog/tone tools work offline).
- An MCP client (e.g. [Claude Code](https://claude.com/claude-code) or Claude
  Desktop).
- [`uv`](https://docs.astral.sh/uv/) is recommended for environment management,
  but plain `pip` works too.

## Install

Clone the repository and install the server (it pulls in the underlying `helix`
device library as a dependency).

### With `uv` (recommended)

```bash
git clone https://github.com/RNeumann12/helix-stadium-tools.git
cd helix-stadium-tools

uv venv                    # create a .venv
uv pip install -e .        # the helix device library
uv pip install -e ./mcp    # this MCP server
```

### With `pip`

```bash
git clone https://github.com/RNeumann12/helix-stadium-tools.git
cd helix-stadium-tools

python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate

pip install -e .           # the helix device library
pip install -e ./mcp       # this MCP server
```

Verify the entry point runs (it will wait on stdio — `Ctrl+C` to exit):

```bash
python -m helix_mcp
```

## Connect to your Helix Stadium

The server reads the device endpoint from environment variables. Without them,
the **catalog and tone tools still work**; the editing tools simply return a
clear "not connected" message.

| Variable          | Meaning                                  | Example       |
| ----------------- | ---------------------------------------- | ------------- |
| `HELIX_HOST`      | Device hostname/IP, or `auto` for mDNS   | `helix.local` |
| `HELIX_PORT_2001` | Device→editor port (default `2001`)      | `2001`        |
| `HELIX_PORT_2002` | Editor→device port (default `2002`)      | `2002`        |

> **Windows note:** mDNS (`auto`) needs Bonjour / `dns-sd` installed. Passing an
> explicit `HELIX_HOST` (hostname or IP) is the reliable path. The Stadium must
> have **Remote Access** enabled and be on the same network.

## Register with an MCP client

### Claude Code

```bash
# Offline catalog/tone tools only:
claude mcp add helix-stadium -- /path/to/.venv/bin/python -m helix_mcp

# Pointed at a live device:
claude mcp add helix-stadium -e HELIX_HOST=helix.local -- /path/to/.venv/bin/python -m helix_mcp
```

On Windows, the interpreter path is `C:\path\to\.venv\Scripts\python.exe`.
`uv run --project mcp python -m helix_mcp` also works if you prefer `uv` to
manage the environment.

### Claude Desktop (or any client using a JSON config)

Add an entry to your MCP client's config (for Claude Desktop:
`claude_desktop_config.json`):

```jsonc
{
  "mcpServers": {
    "helix-stadium": {
      "command": "/path/to/.venv/bin/python",
      "args": ["-m", "helix_mcp"],
      "env": {
        "HELIX_HOST": "helix.local"
      }
    }
  }
}
```

> On Windows use a full interpreter path such as
> `C:\\path\\to\\.venv\\Scripts\\python.exe` and double-backslash it in JSON.
> Restart the client after editing the config so it reloads the tool list.

## Quick check

Once registered, ask your MCP client:

- *"Search the Helix catalog for a Marshall-style amp."* → runs `search_models`
  (offline).
- *"Give me a tone recipe for modern metal rhythm."* → runs `tone_recipe`
  (offline).
- *"Connect to my Helix and show me the current patch."* → runs `connect` then
  `get_current_patch` (needs a device).

## Tools

**Catalog (offline):** `search_models`, `get_model`, `list_categories`

**Tone knowledge (offline):** `tone_recipe`, `tone_adjust` — also exposed as the
resources `helix://tone/recipes` and `helix://tone/conventions`.

**Connection / status:** `discover_devices`, `connect`, `get_status`

**Inspection:** `get_current_patch`, `get_dsp_usage`, `list_snapshots`

**Undo (in-session):** `checkpoint`, `list_checkpoints`, `restore`

**Editing (live edit buffer):** `set_block_model`, `insert_block`,
`append_block`, `next_empty_block`, `clear_block`, `clear_all_blocks`,
`move_block`, `set_block_enable`, `set_param`, `copy_path`, `set_split`,
`set_join`, `add_parallel_path`

**Snapshots:** `activate_snapshot`, `rename_snapshot`, `set_snapshot_color`,
`copy_snapshot`

**Setlists & presets:** `list_setlists`, `browse_setlist`, `refresh_setlists`,
`list_presets`, `load_preset`, `save_preset`, `save_preset_as`, `rename_preset`

**Globals:** `set_tempo`, `set_auto_cab`, `set_preset_notes`

**Batch:** `apply_actions` — run a list of `{"op": ..., ...}` edits in order.

See [`mcp/README.md`](mcp/README.md) for the full tool reference, including block
addressing, `set_param` value conventions, and preset-addressing rules. Building
an agent on top of this? Read [`mcp/AGENTS.md`](mcp/AGENTS.md).

## Safety

- Edits apply to the **live edit buffer** and are **not permanent** until saved.
- **`save_preset` overwrites the stored preset and requires `confirm=true`.**
- `checkpoint` / `restore` are **session-local, in-memory** undo; they never
  touch stored presets.
- DSP figures are **per-model estimates** — planning guidance, not the device's
  absolute ceiling.
- The server does not try to bypass DSP, model-count, or routing limits. If an
  out-of-range edit is accepted, treat it as a validation bug, not a feature.

## Tests

No hardware required — catalog parsing and value conversion run against the real
checked-in knowledge files, and editing tools are driven through a recording
fake session:

```bash
python -m unittest discover -s mcp/tests -t mcp
```

## Documentation

- [`docs/README.md`](docs/README.md) — documentation index by reader goal.
- [`mcp/README.md`](mcp/README.md) — full MCP server reference (tools, block
  addressing, `set_param` conventions, preset addressing).
- [`mcp/AGENTS.md`](mcp/AGENTS.md) — concise guide for integrating an AI agent.
- [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) — local setup and offline
  verification commands for Python, MCP, and mobile work.
- [`protocol/commands.yaml`](protocol/commands.yaml) — shared protocol contract
  for verified OSC command shapes and status semantics.
- [`docs/TECHNICAL_DETAILS.md`](docs/TECHNICAL_DETAILS.md) — the observed editor
  protocol (ZMTP framing, OSC payloads, snapshot/preset operations).
- [`docs/LIBRARY_API.md`](docs/LIBRARY_API.md) — the underlying importable
  `helix` Python library that powers device control.

> This repository also contains an experimental Python device library
> (`helix/`), capture/analysis scripts (`scripts/`), and an Expo mobile
> companion app (`mobile/`) from the upstream project. They are not required to
> run the MCP server; see their own directories and `docs/` if you want them.

## Credits

This is a fork of [**Vheissu/helix-stadium-tools**](https://github.com/Vheissu/helix-stadium-tools)
by Dwayne Charrington, which provides the underlying `helix` device library,
protocol research, and model catalogs. This fork adds the MCP server and related
fixes. Huge thanks to the original author for the foundational work.

## Disclaimer

This repository is a fan-made, community-run project. It is **not** an official
product and is **not affiliated with, endorsed by, or associated with** Line 6,
Yamaha Guitar Group, Yamaha Corporation, or any of their subsidiaries.

"Helix", "Helix Stadium", "Line 6", "Yamaha", and related names, logos, and
product designs are trademarks or registered trademarks of their respective
owners, referenced here solely for identification and interoperability. No
affiliation or endorsement is implied or intended.

No source code, firmware, or proprietary assets from the Helix editor app or the
device firmware are included in this repository. Everything here is either
independently written or generated from data on a Helix Stadium that the user
already owns and is licensed to use.

Ensure your usage complies with the Line 6 EULA and local law. The protocol
details are observational and may change with firmware or editor updates. If
anyone at Line 6 or Yamaha would prefer something here be removed, renamed, or
clarified, please open an issue.

## Licence

Released under the [MIT License](LICENSE). Original work © 2026 Dwayne
Charrington; see [LICENSE](LICENSE).
