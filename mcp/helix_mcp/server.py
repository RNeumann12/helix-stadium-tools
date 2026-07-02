"""MCP server wiring: expose HelixTools over stdio via the MCP Python SDK.

This module is a thin adapter. All behaviour lives in :mod:`helix_mcp.tools`
(which has no MCP dependency and is unit-tested directly). Here we just build the
catalog + connection, instantiate :class:`HelixTools`, and register each method
as an MCP tool with a clear description for the LLM.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from .catalog import ModelCatalog
from .connection import ConnectionManager
from .tone import ToneKnowledge
from .tools import HelixTools

# Block positions: row A = 1-12, row B = 15-26 (path = 0 or 1).
#
# Extended help for tools whose inline descriptions are kept to one line to save
# context tokens. Exposed via the helix://help/tools resource. Keep keys in sync
# with the tool names in build_server().
TOOL_HELP: dict[str, str] = {
    "add_parallel_path": (
        "Mirrors Row A's input source to Row B (pos 14) and Row A's output "
        "destination to Row B (pos 27) so the two rows sum -- the hardware-verified "
        "way to build a parallel blend (e.g. clean+dirt on Row A, an octave/synth "
        "double on Row B). Pass input_source/output_dest to override what Row B "
        "mirrors. Idempotent and read-back verified. After it succeeds, add blocks "
        "to Row B at positions 15-26."
    ),
    "save_preset": (
        "Overwrites a stored preset in place. Without confirm=true it returns a "
        "gated response describing what would happen. The write is verified: it "
        "waits up to `timeout` seconds for the device to confirm the save "
        "persisted and returns ok:false if it cannot, so you never switch presets "
        "on top of an unsaved buffer."
    ),
    "save_preset_as": (
        "'Save As' to a different slot. Omit target to auto-pick the first empty "
        "'New Preset' slot. overwrite=true is required to replace an existing "
        "non-blank preset. Saving to a non-active slot leaves the active preset's "
        "unsaved-edits flag intact (it is not marked saved)."
    ),
    "load_preset": (
        "preset may be a hardware address like '3A', a preset name, or a numeric "
        "content id. setlist defaults to the active setlist (name/index/cid "
        "accepted). Loading discards unsaved edits, so a dirty buffer refuses with "
        "requires_force; pass save_first=true to save the active preset first, or "
        "force=true to discard and load anyway."
    ),
    "tone_recipe": (
        "Each recipe returns model names + musical starting params + chain-order "
        "notes you can feed straight into insert_block / set_param / apply_actions, "
        "plus the general signal-chain convention. Genres/artists/feels such as "
        "'metal', 'blues', 'ambient'. Empty query lists every recipe."
    ),
    "get_dsp_usage": (
        "Summed from each model's published DSP estimate -- use it to plan before "
        "adding heavy blocks. It is relative guidance, not the device's absolute "
        "ceiling (the firmware DSP meter is not yet surfaced)."
    ),
    "next_empty_block": (
        "'position' is the slot append_block would use: right after the last "
        "occupied block on the row, or the first slot when the row is empty. Also "
        "returns occupied, empty_positions, and a full flag. Saves a "
        "get_current_patch round-trip."
    ),
    "browse_setlist": (
        "This is the map for addressing presets by 3A-style labels everywhere "
        "else. setlist may be omitted (active setlist), or given as a name, list "
        "index, or cid."
    ),
}


def build_server(tools: HelixTools | None = None) -> FastMCP:
    if tools is None:
        catalog = ModelCatalog.load()
        tools = HelixTools(catalog, ConnectionManager(), tone=ToneKnowledge.load())

    mcp = FastMCP(
        "helix-stadium",
        instructions=(
            "Design guitar tones and build/edit patches on a Line 6 Helix Stadium over "
            "Wi-Fi, using a built-in catalog that maps human names (e.g. '2204 Mod', "
            "'Drive', 'Mic') to the numeric model/param IDs the device protocol needs.\n"
            "\n"
            "RECOMMENDED WORKFLOW:\n"
            "1. get_status to confirm a device is connected (call connect first if not; "
            "catalog/tone tools work offline without a device).\n"
            "2. get_current_patch to see the live signal chain and block roles before "
            "editing. Re-read after big changes to verify.\n"
            "3. search_models / get_model to find a model and its parameters (display "
            "ranges, units, enum labels). tone_recipe gives genre/artist starting chains; "
            "tone_adjust gives concrete param moves for goals like 'brighter'/'tighter'.\n"
            "4. Edit with insert_block/append_block/set_block_model/set_param/etc. Batch "
            "multiple edits into ONE apply_actions call instead of many round-trips.\n"
            "5. save_preset(confirm=true) only when the user wants it persisted.\n"
            "\n"
            "KEY FACTS:\n"
            "- Blocks: path = 0 or 1; block position = 1-12 (row A) or 15-26 (row B). Use "
            "next_empty_block / append_block to avoid position math.\n"
            "- set_param takes natural values: Drive 5, Mic '67 Cond', Polarity 'Inverted'. "
            "The wire conversion is automatic.\n"
            "- enable_snapshot_control marks a specific block parameter as snapshot-controlled "
            "without requiring raw param IDs; pass value= to set the selected snapshot's value.\n"
            "- Edits hit the LIVE EDIT BUFFER and are NOT permanent. save_preset is "
            "DESTRUCTIVE and gated behind confirm=true. load_preset discards unsaved edits.\n"
            "- For an in-session undo, call checkpoint before risky edits and restore to "
            "roll back (live buffer only, never a stored preset).\n"
            "- For a summed parallel layer (Row A || Row B), call add_parallel_path, then "
            "add blocks to Row B (15-26). Don't hand-wire splits/joins for this.\n"
            "- Address presets by hardware label ('3A'), name, or content id; browse_setlist "
            "maps them. get_dsp_usage is planning guidance, not the device's hard ceiling.\n"
            "- Read the helix://help/tools resource for extended notes on individual tools.\n"
            "- Never try to bypass DSP, model-count, or routing limits; treat an accepted "
            "out-of-range edit as a bug, not a feature."
        ),
    )

    # --- catalog (no device) -------------------------------------------------
    @mcp.tool()
    def search_models(query: str = "", category: str | None = None, limit: int = 40) -> dict:
        """Search the Helix model catalog by name/key, optional category filter
        (amp, cab_ir_interp, delay, distortion, dynamics, eq, filter, modulation,
        pitch, preamp, reverb, synth, volume, wah, ...)."""
        return tools.search_models(query=query, category=category, limit=limit)

    @mcp.tool()
    def get_model(model: str, raw: bool = False, descriptions: bool = True) -> dict:
        """Full detail for one model (name, key, or id): every parameter with
        display range, unit, default, and enum labels. raw=true adds wire values;
        descriptions=false gives a terser knob list."""
        return tools.get_model(model, raw=raw, descriptions=descriptions)

    @mcp.tool()
    def list_categories() -> dict:
        """List all model categories and the total model count."""
        return tools.list_categories()

    # --- tone knowledge (no device) ------------------------------------------
    @mcp.tool()
    def tone_recipe(query: str = "") -> dict:
        """Curated starting-point tone chains for a genre/artist/feel (e.g.
        'metal', 'blues', 'ambient'). Returns model names + starting params +
        chain order for insert_block / set_param / apply_actions. Empty query
        lists all recipes."""
        return tools.tone_recipe(query=query)

    @mcp.tool()
    def tone_adjust(goal: str) -> dict:
        """Concrete parameter moves for a tonal goal: 'brighter', 'warmer',
        'tighter', 'more aggressive', 'scooped', 'more sustain', etc. Returns
        param/direction/delta guidance to apply with set_param."""
        return tools.tone_adjust(goal=goal)

    @mcp.resource("helix://tone/recipes")
    def tone_recipes_resource() -> dict:
        """All curated tone recipes (genre/artist starting points)."""
        return tools.tone_recipe(query="")

    @mcp.resource("helix://tone/conventions")
    def tone_conventions_resource() -> str:
        """The general signal-chain ordering convention."""
        return tools.tone.chain_conventions

    @mcp.resource("helix://help/tools")
    def tools_help_resource() -> dict:
        """Extended notes for tools whose descriptions are kept short. Read this
        for the full rationale, examples, and edge cases behind the one-line tool
        descriptions."""
        return TOOL_HELP

    # --- connection / status -------------------------------------------------
    @mcp.tool()
    def discover_devices() -> dict:
        """Browse the local network for Helix Stadium devices via mDNS/Bonjour
        (may be unavailable on Windows without Bonjour installed)."""
        return tools.discover_devices()

    @mcp.tool()
    def connect(host: str | None = None) -> dict:
        """Connect to a Helix device. Uses HELIX_HOST env var by default; pass a
        hostname/IP, or 'auto' for mDNS discovery. Returns device product info."""
        return tools.connect(host=host)

    @mcp.tool()
    def get_status() -> dict:
        """Get device/connection status: product info, active preset id, active
        snapshot index, and whether the preset has unsaved edits."""
        return tools.get_status()

    # --- inspection ----------------------------------------------------------
    @mcp.tool()
    def get_current_patch(max_params: int = 6) -> dict:
        """Read the current patch (edit buffer) as a human-readable signal chain:
        each path's blocks with model names, enabled state, and key parameters
        shown as display values."""
        return tools.get_current_patch(max_params=max_params)

    @mcp.tool()
    def get_dsp_usage() -> dict:
        """Estimate the patch's DSP load per path and total, plus the heaviest
        blocks. Summed from each model's published estimate -- relative guidance,
        not the device's absolute ceiling."""
        return tools.get_dsp_usage()

    @mcp.tool()
    def list_snapshots() -> dict:
        """List the current preset's snapshots (index, name, color, bpm)."""
        return tools.list_snapshots()

    # --- checkpoints (in-session undo) ---------------------------------------
    @mcp.tool()
    def checkpoint(label: str = "") -> dict:
        """Capture the live edit buffer as an in-memory snapshot for undo via
        restore. Pure read -- nothing is written. Session-local; cleared on
        connect / preset load."""
        return tools.checkpoint(label=label)

    @mcp.tool()
    def list_checkpoints() -> dict:
        """List this session's checkpoints (index, label, size)."""
        return tools.list_checkpoints()

    @mcp.tool()
    def restore(label: Any = None, confirm: bool = False, force: bool = False) -> dict:
        """Restore a checkpoint into the live edit buffer (most recent by default;
        pass an index or label). Overwrites the buffer only, never a stored preset;
        read-back verified. Requires confirm=true (discards current edits). Refuses
        with preset_mismatch if the active preset changed since the checkpoint;
        force=true overrides."""
        return tools.restore(label=label, confirm=confirm, force=force)

    # --- editing -------------------------------------------------------------
    @mcp.tool()
    def set_block_model(path: int, block: int, model: str, slot: int = 0) -> dict:
        """Set/replace the model at a block. path = 0 or 1; block = position
        (1-12 row A, 15-26 row B). model = name/key/id."""
        return tools.set_block_model(path=path, block=block, model=model, slot=slot)

    @mcp.tool()
    def insert_block(path: int, block: int, model: str, auto_cab: bool | None = None) -> dict:
        """Insert a model at an empty block position. Set auto_cab=true to also add
        a matching cab when inserting an amp."""
        return tools.insert_block(path=path, block=block, model=model, auto_cab=auto_cab)

    @mcp.tool()
    def next_empty_block(path: int, row: str = "A") -> dict:
        """Find the next free slot on a path/row without editing. row = 'A'
        (1-12) or 'B' (15-26). 'position' is where append_block would place a
        block; 'full' is true when the row has no free slot."""
        return tools.next_empty_block(path=path, row=row)

    @mcp.tool()
    def append_block(path: int, model: str, row: str = "A", auto_cab: bool | None = None) -> dict:
        """Add a model to the end of a row in one call -- no position math. row =
        'A' (1-12) or 'B' (15-26). auto_cab=true also adds a matching cab when
        appending an amp."""
        return tools.append_block(path=path, model=model, row=row, auto_cab=auto_cab)

    @mcp.tool()
    def clear_block(path: int, block: int) -> dict:
        """Remove the block at a position."""
        return tools.clear_block(path=path, block=block)

    @mcp.tool()
    def clear_all_blocks(path: int | None = None) -> dict:
        """Clear all blocks on one path (0 or 1), or the whole patch if omitted."""
        return tools.clear_all_blocks(path=path)

    @mcp.tool()
    def move_block(path: int, from_block: int, to_block: int, overwrite: bool = False) -> dict:
        """Move a signal block (model + params + enable state) from one position
        to another on the same path. Positions: 1-12 row A, 15-26 row B. The
        destination must be empty unless overwrite=true. Read-back verified.
        Per-snapshot values and controller assignments are not carried over."""
        return tools.move_block(path=path, from_block=from_block, to_block=to_block, overwrite=overwrite)

    @mcp.tool()
    def set_block_enable(path: int, block: int, enabled: bool) -> dict:
        """Enable or disable (bypass) a block."""
        return tools.set_block_enable(path=path, block=block, enabled=enabled)

    @mcp.tool()
    def set_param(path: int, block: int, param: str, value: Any, model: str | None = None, slot: int = 0) -> dict:
        """Set a block parameter using a natural display value or enum label
        (e.g. Drive 5, Mic '67 Cond', Polarity Inverted). The display value is
        converted to the raw wire value automatically. Pass model= to skip the
        edit-buffer lookup that infers which model is at the block."""
        return tools.set_param(path=path, block=block, param=param, value=value, model=model, slot=slot)

    @mcp.tool()
    def enable_snapshot_control(
        path: int,
        block: int,
        param: str,
        value: Any = None,
        model: str | None = None,
        slot: int = 0,
        snapshot_index: int | None = None,
    ) -> dict:
        """Enable snapshot control for one block parameter. path/block/param are
        the same as set_param. value is optional; omit it to preserve the current
        value, or pass a natural display value/enum label to set this snapshot's
        value while enabling control. snapshot_index defaults to the active
        snapshot."""
        return tools.enable_snapshot_control(
            path=path,
            block=block,
            param=param,
            value=value,
            model=model,
            slot=slot,
            snapshot_index=snapshot_index,
        )

    @mcp.tool()
    def copy_path(source: int, target: int) -> dict:
        """Copy an entire signal path (blocks, params, routing) to another path."""
        return tools.copy_path(source=source, target=target)

    @mcp.tool()
    def set_split(path: int, position: int, linked_path: int, linked_position: int) -> dict:
        """Set a split block's destination for parallel routing."""
        return tools.set_split(path=path, position=position, linked_path=linked_path, linked_position=linked_position)

    @mcp.tool()
    def set_join(path: int, position: int, linked_path: int, linked_position: int) -> dict:
        """Set a join block's origin for merging parallel paths."""
        return tools.set_join(path=path, position=position, linked_path=linked_path, linked_position=linked_position)

    @mcp.tool()
    def set_input_source(path: int, row: str, source: str) -> dict:
        """Set a row's input source. row = 'A' or 'B'. source = an input model
        name/key/id (e.g. 'Instrument 2', 'Path 2A', 'None', or 774). Mirroring
        row B's input to row A's source is how a summed parallel layer is wired."""
        return tools.set_input_source(path=path, row=row, source=source)

    @mcp.tool()
    def set_output_destination(path: int, row: str, dest: str) -> dict:
        """Set a row's output destination. row = 'A' or 'B'. dest = an output model
        name/key/id (e.g. 'Path 2A', 'Multi', 'None', or 783). Pointing row B's
        output at row A's destination sums the two rows."""
        return tools.set_output_destination(path=path, row=row, dest=dest)

    @mcp.tool()
    def add_parallel_path(path: int, mode: str = "io_mirror", input_source: Any = None, output_dest: Any = None) -> dict:
        """Build a summed Row A||Row B parallel layer in one call (e.g. clean+dirt
        on A, an octave/synth double on B). Mirrors Row A's input/output to Row B
        so the rows sum; override via input_source/output_dest. Idempotent,
        read-back verified. Then add blocks to Row B (15-26). See helix://help/tools."""
        return tools.add_parallel_path(path=path, mode=mode, input_source=input_source, output_dest=output_dest)

    # --- snapshots -----------------------------------------------------------
    @mcp.tool()
    def activate_snapshot(index: int) -> dict:
        """Switch to a snapshot by index."""
        return tools.activate_snapshot(index=index)

    @mcp.tool()
    def rename_snapshot(index: int, name: str) -> dict:
        """Rename a snapshot."""
        return tools.rename_snapshot(index=index, name=name)

    @mcp.tool()
    def set_snapshot_color(index: int, color: Any) -> dict:
        """Set a snapshot's color (index or color name)."""
        return tools.set_snapshot_color(index=index, color=color)

    @mcp.tool()
    def copy_snapshot(source_index: int, target_index: int) -> dict:
        """Copy one snapshot's settings onto another."""
        return tools.copy_snapshot(source_index=source_index, target_index=target_index)

    # --- setlists & presets --------------------------------------------------
    @mcp.tool()
    def list_setlists() -> dict:
        """List all setlists on the device (index, name, cid), marking the active
        one. Discovered and cached automatically."""
        return tools.list_setlists()

    @mcp.tool()
    def browse_setlist(setlist: Any = None) -> dict:
        """List a setlist's presets with hardware addresses (e.g. 3A), positions,
        names, and content ids. setlist omitted = active (or name/index/cid). The
        map for addressing presets by 3A-style labels."""
        return tools.browse_setlist(setlist=setlist)

    @mcp.tool()
    def refresh_setlists() -> dict:
        """Re-discover the setlist structure from the device (clears the cache).
        Use after reorganizing presets/setlists on the hardware."""
        return tools.refresh_setlists()

    @mcp.tool()
    def list_presets(source: str = "user") -> dict:
        """List raw presets from the user or factory container. source = 'user'
        or 'factory'. For addressable browsing prefer browse_setlist."""
        return tools.list_presets(source=source)

    @mcp.tool()
    def load_preset(preset: Any, setlist: Any = None, force: bool = False, save_first: bool = False) -> dict:
        """Load a preset (address like '3A', name, or content id) into the edit
        buffer. setlist defaults to active. Refuses if the buffer has unsaved edits
        (returns requires_force); pass save_first=true or force=true."""
        return tools.load_preset(preset=preset, setlist=setlist, force=force, save_first=save_first)

    @mcp.tool()
    def save_preset(preset: Any = None, confirm: bool = False, timeout: float = 6.0) -> dict:
        """Overwrite a stored preset with the edit buffer. DESTRUCTIVE: requires
        confirm=true (else returns a gated response). preset (address/name/cid)
        defaults to active. Verified -- waits up to `timeout`s for the write to
        persist and returns ok:false otherwise."""
        return tools.save_preset(preset=preset, confirm=confirm, timeout=timeout)

    @mcp.tool()
    def save_preset_as(
        target: Any = None,
        name: str | None = None,
        setlist: Any = None,
        confirm: bool = False,
        overwrite: bool = False,
        timeout: float = 6.0,
    ) -> dict:
        """Save the edit buffer to a DIFFERENT slot ("Save As"). target =
        address/name/cid, or omit to auto-pick the first empty slot. name
        optionally renames. DESTRUCTIVE: confirm=true required, overwrite=true to
        replace a non-blank slot. Leaves the active preset's edits intact."""
        return tools.save_preset_as(
            target=target, name=name, setlist=setlist, confirm=confirm, overwrite=overwrite, timeout=timeout
        )

    @mcp.tool()
    def rename_preset(preset: Any, name: str) -> dict:
        """Rename a preset by address/name/cid."""
        return tools.rename_preset(preset=preset, name=name)

    # --- globals -------------------------------------------------------------
    @mcp.tool()
    def set_tempo(bpm: float, scope: str = "global") -> dict:
        """Set tempo in BPM. scope='global' (default) or 'preset' for per-preset tempo."""
        return tools.set_tempo(bpm=bpm, scope=scope)

    @mcp.tool()
    def set_auto_cab(enabled: bool) -> dict:
        """Toggle automatic cab insertion when adding amp blocks."""
        return tools.set_auto_cab(enabled=enabled)

    @mcp.tool()
    def set_preset_notes(text: str) -> dict:
        """Set the current preset's notes text."""
        return tools.set_preset_notes(text=text)

    # --- batch ---------------------------------------------------------------
    @mcp.tool()
    def apply_actions(actions: list[dict]) -> dict:
        """Run a sequence of edit operations in order. Each action is
        {"op": <name>, ...kwargs}, e.g.
        {"op": "insert_block", "path": 0, "block": 1, "model": "Fuzz"} then
        {"op": "set_param", "path": 0, "block": 1, "param": "Drive", "value": 7}.
        Stops at the first failure. Preset saving is excluded by design."""
        return tools.apply_actions(actions=actions)

    return mcp
