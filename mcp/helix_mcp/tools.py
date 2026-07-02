"""Tool logic for the Helix Stadium MCP server.

These methods contain all the behaviour exposed to the LLM. They are kept free
of any MCP-SDK dependency so they can be unit-tested directly against the
``FakeSession`` recording mock the repo already ships. ``server.py`` is a thin
adapter that registers these as MCP tools over stdio.

Every method returns plain JSON-friendly data (dict / list / str). Device
operations are wrapped so protocol errors and "not connected" states come back
as structured ``{"ok": False, "error": ...}`` results instead of exceptions.
"""

from __future__ import annotations

import functools
import os
from typing import Any

from helix.blobs import decode_msgpack_blob
from helix.editbuffer import (
    CLEARABLE_FLOW_POSITIONS,
    COPYABLE_FLOW_POSITIONS,
    extract_flow_clipboard,
    normalize_edit_buffer,
)
from helix.session import HelixSessionError, HelixStatusError

from . import presets
from .catalog import ModelCatalog
from .connection import ConnectionManager, NotConnectedError
from .conversions import ConversionError, to_raw
from .formatting import summarize_edit_buffer
from .status_codes import explain_status
from .tone import ToneKnowledge

# Stadium snapshot colour names -> index (mirrors helix SNAPSHOT_COLOR_NAMES intent).
try:  # pragma: no cover - constant import is best-effort
    from helix import SNAPSHOT_COLOR_NAMES  # type: ignore
except Exception:  # pragma: no cover
    SNAPSHOT_COLOR_NAMES = None


def _tool_errors(fn):
    """Guarantee a device-touching tool method returns a structured error dict.

    Methods keep their own, more specific handlers (which attach context like
    the checkpoint label or save metadata); this wrapper is the safety net that
    (a) new tools can't forget, and (b) is the single place hard socket errors
    (``OSError``, e.g. the device rebooting mid-session) are converted into a
    "connection lost" result that also drops the dead cached session so the
    next call reconnects -- instead of an unstructured exception escaping to
    the MCP client with the dead session still cached.
    """

    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except HelixStatusError as exc:
            return HelixTools._status_error(exc)
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        except OSError as exc:
            return self._connection_lost(exc)
        except (ValueError, ConversionError) as exc:
            return {"ok": False, "error": str(exc)}

    return wrapper


class HelixTools:
    def __init__(
        self,
        catalog: ModelCatalog,
        connection: ConnectionManager,
        bank_size: int | None = None,
        tone: ToneKnowledge | None = None,
    ):
        self.catalog = catalog
        self.conn = connection
        self.tone = tone if tone is not None else ToneKnowledge.load()
        # Session-local, in-memory edit-buffer checkpoints (most-recent last).
        self._checkpoints: list[dict] = []
        # Helix setlists are 32 banks of 4 (A-D); overridable for other layouts.
        if bank_size is None:
            try:
                bank_size = int(os.environ.get("HELIX_BANK_SIZE", presets.DEFAULT_BANK_SIZE))
            except ValueError:
                bank_size = presets.DEFAULT_BANK_SIZE
        self.bank_size = bank_size
        # Discovered structure caches (populated lazily, refreshable).
        self._setlists_cache: list[dict] | None = None
        self._contents_cache: dict[int, list[dict]] = {}

    # -- internal helpers -----------------------------------------------------

    def _connection_lost(self, exc) -> dict:
        """Drop the dead cached session and report a structured connection loss.

        Closing the session makes the next ``get_session()`` reconnect lazily,
        so one failed call is enough to recover once the device is back.
        """
        self.conn.close()
        return {
            "ok": False,
            "error": f"Connection to the device was lost: {exc}. The stale session was "
            "dropped; the next device call reconnects automatically (or call connect).",
            "not_connected": True,
            "connection_lost": True,
        }

    def _run(self, fn, **extra) -> dict:
        """Execute a device call, normalizing success/failure into a dict."""
        try:
            session = self.conn.get_session()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        try:
            status = fn(session)
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except HelixStatusError as exc:
            return self._status_error(exc)
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        except OSError as exc:
            return self._connection_lost(exc)
        except (ValueError, ConversionError) as exc:
            return {"ok": False, "error": str(exc)}
        result = {"ok": True}
        if isinstance(status, int):
            result["status"] = status
        result.update(extra)
        return result

    @staticmethod
    def _status_error(exc: HelixStatusError) -> dict:
        """Turn a non-zero device status into a friendly, actionable error."""
        explained = explain_status(exc.status_values)
        if explained is None:
            return {"ok": False, "error": str(exc), "raw_status": list(exc.status_values)}
        error = explained["message"]
        if explained.get("hint"):
            error = f"{error} {explained['hint']}"
        return {"ok": False, "error": error, "raw_status": explained["raw_status"]}

    def _require_model(self, query) -> Any:
        model = self.catalog.get_model(query)
        if model is None:
            raise ValueError(f"No model matches {query!r}. Use search_models to find one.")
        return model

    @staticmethod
    def _validate_position(position: int, allowed, kind: str) -> int:
        pos = int(position)
        if pos not in allowed:
            raise ValueError(
                f"position {pos} is not a valid {kind} position. "
                f"Allowed: {sorted(allowed)} (1-12 = row A, 15-26 = row B)."
            )
        return pos

    @staticmethod
    def _io_role(position: int) -> str | None:
        """Return 'input'/'output' for an I/O slot, else None (signal slot)."""
        if position in (0, 14):
            return "input"
        if position in (13, 27):
            return "output"
        return None

    def _model_id_at(self, session, path: int, position: int):
        state = normalize_edit_buffer(session.get_edit_buffer_state())
        if state is None:
            return None
        # Pass the exact position so I/O slots (esp. pos 14, input B) -- which the
        # default COPYABLE_FLOW_POSITIONS omit -- are still readable.
        for entry in extract_flow_clipboard(state, int(path), positions=(int(position),)):
            if int(entry.get("position", -1)) == int(position):
                return entry.get("model_id")
        return None

    def _resolve_block_param(self, session, path: int, position: int, param: str, model: str | None = None):
        """Resolve the model + parameter definition for a live block."""
        if model is not None:
            resolved = self._require_model(model)
        else:
            model_id = self._model_id_at(session, int(path), int(position))
            if model_id is None:
                raise ValueError(
                    f"No block found at path {path} position {position}. "
                    "Insert a model first or pass model=."
                )
            resolved = self._require_model(int(model_id))
        param_def = resolved.get_param(param)
        if param_def is None:
            names = ", ".join(p.name for p in resolved.params)
            raise ValueError(f"{resolved.name} has no parameter {param!r}. Available: {names}")
        return resolved, param_def

    def _raw_param_value_at(self, session, path: int, position: int, param_id: int, harness: bool = False):
        state = normalize_edit_buffer(session.get_edit_buffer_state())
        if state is None:
            return None
        key = "harness_params" if harness else "params"
        for entry in extract_flow_clipboard(state, int(path), positions=(int(position),)):
            if int(entry.get("position", -1)) != int(position):
                continue
            for param in entry.get(key, []):
                if int(param.get("param_id", -1)) == int(param_id):
                    return param.get("value")
        return None

    # -- catalog (no device) --------------------------------------------------

    def search_models(self, query: str = "", category: str | None = None, limit: int = 40) -> dict:
        """Find models by name/key, optionally filtered by category."""
        hits = self.catalog.search(query=query, category=category, limit=limit)
        return {
            "count": len(hits),
            "models": [m.to_dict(include_params=False) for m in hits],
        }

    def get_model(self, model: str, raw: bool = False, descriptions: bool = True) -> dict:
        """Full detail for one model: every parameter with display ranges, units,
        enums, defaults. Raw wire values are omitted unless ``raw=True`` (they are
        not needed for set_param, which converts display values internally); pass
        ``descriptions=False`` for a terser knob list."""
        m = self.catalog.get_model(model)
        if m is None:
            return {"ok": False, "error": f"No model matches {model!r}."}
        return m.to_dict(include_params=True, include_raw=bool(raw), include_descriptions=bool(descriptions))

    def list_categories(self) -> dict:
        return {"categories": self.catalog.categories(), "model_count": len(self.catalog)}

    # -- tone knowledge (no device) -------------------------------------------

    def tone_recipe(self, query: str = "") -> dict:
        """Curated starting-point chains for a genre/artist/feel.

        Returns matching recipes (model names + musical starting params + chain
        order notes) plus the general signal-chain convention. Model names are
        catalog names, so they feed straight into insert_block / set_param /
        apply_actions. Values are starting points -- verify exact param names with
        get_model.
        """
        recipes = self.tone.find_recipes(query)
        # Attach known cab pairings for any amp referenced, as a convenience.
        for r in recipes:
            for step in r.get("chain", []):
                if step.get("role") == "amp" and step.get("model"):
                    cabs = self.tone.cab_for(step["model"])
                    if cabs:
                        step["recommended_cabs"] = cabs
        return {
            "ok": True,
            "count": len(recipes),
            "recipes": recipes,
            "chain_conventions": self.tone.chain_conventions,
            **({} if recipes else {"available": [r.get("name") for r in self.tone.recipes]}),
        }

    def tone_adjust(self, goal: str) -> dict:
        """Concrete parameter moves for a tonal goal ("brighter", "tighter", ...).

        Returns the param/direction/suggested-delta guidance to apply against the
        current patch (read it with get_current_patch, then set_param the amp's
        actual params). Param names are the common amp set; confirm per model.
        """
        match = self.tone.adjustments_for(goal)
        if match is None:
            return {
                "ok": False,
                "error": f"No tone adjustment for {goal!r}.",
                "available_goals": self.tone.adjustment_goals(),
            }
        return {"ok": True, **match}

    # -- connection / status --------------------------------------------------

    @_tool_errors
    def discover_devices(self) -> dict:
        from helix.discovery import HelixDiscoveryError, browse_services

        try:
            services = browse_services(timeout=self.conn.connect_timeout)
        except HelixDiscoveryError as exc:
            return {"ok": False, "error": str(exc), "hint": "Bonjour/dns-sd may be unavailable on Windows."}
        return {"ok": True, "devices": services}

    @_tool_errors
    def connect(self, host: str | None = None) -> dict:
        # A new connection means a fresh session; stale checkpoints no longer apply.
        self._checkpoints.clear()
        try:
            session = self.conn.connect(host=host)
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        info = None
        try:
            info = session.get_product_info()
        except Exception:
            pass
        return {"ok": True, "host": self.conn.connected_host, "product_info": info}

    @_tool_errors
    def get_status(self) -> dict:
        try:
            session = self.conn.get_session()
            return {
                "ok": True,
                "product_info": session.get_product_info(),
                "active_preset": self._active_preset_info(session),
                "active_snapshot_index": session.get_active_snapshot_index(),
                "preset_edited": session.is_preset_edited(),
            }
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}

    def _active_preset_info(self, session) -> dict | None:
        """Resolve the active preset into {address, name, setlist, position, cid}."""
        ref = session.get_active_preset_ref()
        if not isinstance(ref, dict):
            cid = session.get_active_preset_content_id()
            return {"cid": cid} if cid is not None else None
        position = ref.get("posi")
        setlist_cid = ref.get("ccid")
        info = {
            "cid": ref.get("cid_"),
            "name": ref.get("name"),
            "position": position,
            "address": presets.position_to_address(position, self.bank_size)
            if isinstance(position, int)
            else None,
            "setlist_cid": setlist_cid,
            "setlist": self._setlist_name(session, setlist_cid),
        }
        return info

    # -- inspection -----------------------------------------------------------

    @_tool_errors
    def get_current_patch(self, max_params: int = 6) -> dict:
        try:
            session = self.conn.get_session()
            raw = session.get_edit_buffer_state()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, **summarize_edit_buffer(raw, self.catalog, max_params=max_params)}

    @_tool_errors
    def get_dsp_usage(self) -> dict:
        """Estimate DSP load of the current patch, per path and total.

        Summed from each model's published DSP-usage estimate. The device's
        absolute ceiling is firmware-specific, so treat this as planning guidance
        (relative cost of blocks / where the weight is), not a hard limit.
        """
        try:
            session = self.conn.get_session()
            raw = session.get_edit_buffer_state()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        summary = summarize_edit_buffer(raw, self.catalog, max_params=0)
        paths = []
        heaviest = []
        for p in summary.get("paths", []):
            blocks = [
                {"position": b["position"], "model": b["model"], "dsp_estimate": b["dsp_estimate"]}
                for b in p.get("blocks", [])
                if b.get("role") == "block" and isinstance(b.get("dsp_estimate"), (int, float))
            ]
            heaviest.extend(blocks)
            paths.append(
                {"path": p["path"], "label": p["label"], "dsp_estimate": p.get("dsp_estimate")}
            )
        heaviest.sort(key=lambda b: b["dsp_estimate"], reverse=True)
        return {
            "ok": True,
            "note": "DSP figures are per-model estimates summed across enabled blocks; "
            "use them to compare block cost, not as an absolute device ceiling.",
            "total_estimate": summary.get("dsp_estimate_total"),
            "paths": paths,
            "heaviest_blocks": heaviest[:5],
        }

    # -- checkpoints (in-session undo of the live edit buffer) ----------------

    # Each checkpoint holds a full edit-buffer blob (tens of KB); cap the list
    # so a marathon session can't grow memory unboundedly. FIFO eviction.
    MAX_CHECKPOINTS = 20

    @_tool_errors
    def checkpoint(self, label: str = "") -> dict:
        """Capture the live edit buffer as a session-local, in-memory snapshot.

        Pure read -- nothing is written to the device. Use it before experimenting
        so you can ``restore`` later. Checkpoints live for the session only and are
        cleared on connect / when a different preset is loaded.
        """
        try:
            session = self.conn.get_session()
            blob = session.get_edit_buffer_blob()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        if not blob:
            return {"ok": False, "error": "Could not read the live edit buffer to checkpoint."}
        # Remember which preset the buffer belonged to, so restore can refuse to
        # replay this chain onto a different preset loaded later (e.g. via the
        # hardware footswitches, which the MCP cannot observe).
        try:
            active_cid = session.get_active_preset_content_id()
        except HelixSessionError:
            active_cid = None
        name = str(label).strip() or f"checkpoint {len(self._checkpoints) + 1}"
        self._checkpoints.append({"label": name, "blob": bytes(blob), "cid": active_cid})
        evicted = None
        if len(self._checkpoints) > self.MAX_CHECKPOINTS:
            evicted = self._checkpoints.pop(0)["label"]
        result = {
            "ok": True,
            "label": name,
            "checkpoint_count": len(self._checkpoints),
            "note": "In-memory snapshot of the live edit buffer (not saved to the device).",
        }
        if evicted is not None:
            result["evicted_oldest"] = evicted
        return result

    def list_checkpoints(self) -> dict:
        return {
            "ok": True,
            "count": len(self._checkpoints),
            "checkpoints": [
                {"index": i, "label": c["label"], "bytes": len(c["blob"])}
                for i, c in enumerate(self._checkpoints)
            ],
        }

    @_tool_errors
    def restore(self, label=None, confirm: bool = False, force: bool = False) -> dict:
        """Restore a checkpoint into the live edit buffer (most recent by default).

        Overwrites the live buffer only -- it never writes a stored preset, so it
        cannot corrupt a saved patch. Read-back verified. Gated behind ``confirm``
        because it discards the current live edits. If the active preset changed
        since the checkpoint was taken (e.g. switched on the hardware), the
        restore refuses with ``preset_mismatch`` unless ``force=true``.

        The firmware has no working "write whole edit buffer" verb, so the restore
        is reconstructed by replaying the checkpoint's signal chain (blocks,
        routing, I/O) through the granular setters -- the same proven path
        ``copy_path`` uses. Snapshots and controller assignments are not part of a
        checkpoint. ``verified`` reports whether the replayed chain read back
        matching the checkpoint.
        """
        if not self._checkpoints:
            return {"ok": False, "error": "No checkpoints in this session. Call checkpoint() first."}
        entry = self._find_checkpoint(label)
        if entry is None:
            return {
                "ok": False,
                "error": f"No checkpoint matches {label!r}.",
                "available": [c["label"] for c in self._checkpoints],
            }
        if not confirm:
            return {
                "ok": False,
                "requires_confirmation": True,
                "label": entry["label"],
                "error": "restore overwrites the live edit buffer (discarding current edits). "
                "Re-call with confirm=true. It never touches stored presets and is "
                "read-back verified.",
            }
        try:
            session = self.conn.get_session()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}

        # Guard: the user may have switched presets on the hardware since the
        # checkpoint was taken; replaying the old chain would clobber the newly
        # loaded preset's buffer.
        checkpoint_cid = entry.get("cid")
        if not force and checkpoint_cid is not None:
            try:
                active_cid = session.get_active_preset_content_id()
            except HelixSessionError:
                active_cid = None
            if active_cid is not None and active_cid != checkpoint_cid:
                return {
                    "ok": False,
                    "preset_mismatch": True,
                    "label": entry["label"],
                    "checkpoint_cid": checkpoint_cid,
                    "active_cid": active_cid,
                    "error": "The active preset changed since this checkpoint was taken "
                    "(e.g. via the hardware), so restoring would replay the old preset's "
                    "chain onto the current one. Re-load the checkpoint's preset first, "
                    "or pass force=true to restore onto the current preset anyway.",
                }

        decoded = decode_msgpack_blob(entry["blob"])
        if decoded is None:
            return {"ok": False, "error": "Checkpoint blob could not be decoded.", "label": entry["label"]}
        try:
            summary = session.restore_signal_chain(decoded, wait_status=True)
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except (HelixSessionError, ValueError) as exc:
            return {"ok": False, "error": str(exc), "label": entry["label"]}
        if summary is None:
            return {
                "ok": False,
                "error": "Checkpoint did not contain a signal chain to restore.",
                "label": entry["label"],
            }

        verified, mismatches = self._verify_signal_chain(session, decoded)
        result = {
            "ok": True,
            "label": entry["label"],
            "verified": verified,
            "flows": summary.get("flows"),
            "blocks_restored": summary.get("entry_count"),
            "note": "Signal chain (blocks, routing, I/O) replayed into the live edit "
            "buffer; snapshots and controller assignments are not captured by a "
            "checkpoint. No stored preset was written.",
        }
        if verified is False:
            result["mismatches"] = mismatches
            result["warning"] = (
                "Some positions did not read back matching the checkpoint; "
                "inspect get_current_patch before relying on the restore."
            )
        return result

    def _verify_signal_chain(self, session, state):
        """Compare the live signal chain to ``state`` per flow on model/enable/links.

        Returns ``(verified, mismatches)``; ``verified`` is ``None`` if either side
        could not be read.
        """
        expected = normalize_edit_buffer(state)
        try:
            live = normalize_edit_buffer(session.get_edit_buffer_state())
        except HelixSessionError:
            live = None
        if expected is None or live is None:
            return None, []
        flows = expected.get("sfg_", {}).get("flow")
        n = len(flows) if isinstance(flows, list) else 0
        mismatches = []
        for flow in range(n):
            exp = {int(e["position"]): e for e in extract_flow_clipboard(expected, flow, positions=COPYABLE_FLOW_POSITIONS)}
            cur = {int(e["position"]): e for e in extract_flow_clipboard(live, flow, positions=COPYABLE_FLOW_POSITIONS)}
            for pos, e in exp.items():
                c = cur.get(pos)
                if (
                    c is None
                    or int(c.get("model_id", -1)) != int(e["model_id"])
                    or bool(c.get("enabled", True)) != bool(e["enabled"])
                    or c.get("link_flow") != e.get("link_flow")
                    or c.get("link_position") != e.get("link_position")
                ):
                    mismatches.append({"flow": flow, "position": pos})
            for pos in cur:
                if pos not in exp:
                    mismatches.append({"flow": flow, "position": pos, "unexpected": True})
        return (len(mismatches) == 0), mismatches

    def _find_checkpoint(self, label):
        if label is None:
            return self._checkpoints[-1]
        if isinstance(label, bool):
            return None
        if isinstance(label, int):
            return self._checkpoints[label] if 0 <= label < len(self._checkpoints) else None
        text = str(label).strip()
        if text.lstrip("-").isdigit():
            i = int(text)
            return self._checkpoints[i] if 0 <= i < len(self._checkpoints) else None
        needle = text.lower()
        for c in reversed(self._checkpoints):  # most-recent match wins
            if c["label"].lower() == needle:
                return c
        return None

    @_tool_errors
    def list_snapshots(self) -> dict:
        try:
            session = self.conn.get_session()
            snaps = session.get_snapshots()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        out = []
        for s in snaps or []:
            out.append(
                {
                    "index": s.get("si__"),
                    "name": s.get("name"),
                    "color": s.get("colr"),
                    "bpm": s.get("bpm_"),
                }
            )
        return {"ok": True, "snapshots": out}

    # -- editing (live edit buffer; non-permanent until saved) ----------------

    @_tool_errors
    def set_block_model(self, path: int, block: int, model: str, slot: int = 0) -> dict:
        try:
            m = self._require_model(model)
            pos = self._validate_position(block, COPYABLE_FLOW_POSITIONS, "block")
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        # Guard: I/O slots (0/13/14/27) take input/output models only; signal
        # slots take everything else. Crossing the two is always a mistake and
        # the device rejects it with a cryptic routing error, so catch it here.
        slot_role = self._io_role(pos)
        model_cat = (m.category or "").lower()
        if slot_role is None and model_cat in ("input", "output"):
            return {
                "ok": False,
                "error": f"{m.name!r} is an {model_cat} model and can't go at signal "
                f"position {pos}. Use set_input_source / set_output_destination.",
            }
        if slot_role is not None and model_cat in ("input", "output") and model_cat != slot_role:
            return {
                "ok": False,
                "error": f"position {pos} is an {slot_role} slot but {m.name!r} is an "
                f"{model_cat} model.",
            }
        if slot_role is not None and model_cat not in ("input", "output"):
            return {
                "ok": False,
                "error": f"position {pos} is an {slot_role} slot; {m.name!r} is a signal "
                f"model. Pick an empty signal position (1-12 row A, 15-26 row B).",
            }
        return self._run(
            lambda s: s.set_model(int(path), pos, m.id, slot=int(slot)),
            model=m.name,
            model_id=m.id,
            path=int(path),
            block=pos,
        )

    @_tool_errors
    def insert_block(self, path: int, block: int, model: str, auto_cab: bool | None = None) -> dict:
        try:
            m = self._require_model(model)
            pos = self._validate_position(block, CLEARABLE_FLOW_POSITIONS, "block")
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        return self._run(
            lambda s: s.insert_block(int(path), pos, m.id, auto_cab=auto_cab),
            model=m.name,
            model_id=m.id,
            path=int(path),
            block=pos,
        )

    # Signal-block positions per row, in signal-flow order (left to right).
    # Row A occupies 1-12, row B occupies 15-26 (I/O lives at 0/13/14/27).
    _ROW_SIGNAL_POSITIONS = {"A": tuple(range(1, 13)), "B": tuple(range(15, 27))}

    @staticmethod
    def _normalize_row(row) -> str:
        r = str(row).strip().upper()
        if r not in HelixTools._ROW_SIGNAL_POSITIONS:
            raise ValueError(f"row must be 'A' or 'B', got {row!r}.")
        return r

    def _occupied_positions(self, session, path: int, row: str) -> set[int]:
        """Signal positions on (path, row) that currently hold a model."""
        state = normalize_edit_buffer(session.get_edit_buffer_state())
        if state is None:
            return set()
        candidates = self._ROW_SIGNAL_POSITIONS[row]
        return {
            int(entry["position"])
            for entry in extract_flow_clipboard(state, int(path), positions=candidates)
            if int(entry.get("position", -1)) in candidates
        }

    def _append_position(self, occupied: set[int], row: str) -> int | None:
        """The slot to append at: just after the last occupied block, or the
        first slot if the row is empty. Falls back to the lowest free slot if
        the tail is full but earlier gaps remain. Returns None when the row is
        completely full."""
        candidates = self._ROW_SIGNAL_POSITIONS[row]
        free = [p for p in candidates if p not in occupied]
        if not free:
            return None
        if occupied:
            last = max(occupied)
            after = [p for p in free if p > last]
            if after:
                return after[0]
        return free[0]

    @_tool_errors
    def next_empty_block(self, path: int, row: str = "A") -> dict:
        """Return the next free signal position on a path/row without editing.

        ``position`` is where ``append_block`` would place a model (right after
        the last occupied block, or the first slot on an empty row). ``full`` is
        true when the row has no free slot."""
        try:
            r = self._normalize_row(row)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        try:
            session = self.conn.get_session()
            occupied = self._occupied_positions(session, int(path), r)
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        candidates = self._ROW_SIGNAL_POSITIONS[r]
        empty = [p for p in candidates if p not in occupied]
        pos = self._append_position(occupied, r)
        return {
            "ok": True,
            "path": int(path),
            "row": r,
            "position": pos,
            "full": pos is None,
            "occupied": sorted(occupied),
            "empty_positions": empty,
        }

    @_tool_errors
    def append_block(self, path: int, model: str, row: str = "A", auto_cab: bool | None = None) -> dict:
        """Insert a model at the end of a row in one call (no position math).

        Picks the slot after the last occupied block (or the first slot on an
        empty row) and inserts there, like ``insert_block``."""
        try:
            r = self._normalize_row(row)
            m = self._require_model(model)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        try:
            session = self.conn.get_session()
            occupied = self._occupied_positions(session, int(path), r)
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        pos = self._append_position(occupied, r)
        if pos is None:
            return {
                "ok": False,
                "error": f"row {r} on path {path} is full (positions "
                f"{self._ROW_SIGNAL_POSITIONS[r][0]}-{self._ROW_SIGNAL_POSITIONS[r][-1]} all in use).",
                "path": int(path),
                "row": r,
                "full": True,
            }
        return self._run(
            lambda s: s.insert_block(int(path), pos, m.id, auto_cab=auto_cab),
            model=m.name,
            model_id=m.id,
            path=int(path),
            row=r,
            block=pos,
        )

    @_tool_errors
    def clear_block(self, path: int, block: int) -> dict:
        try:
            pos = self._validate_position(block, CLEARABLE_FLOW_POSITIONS, "block")
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        return self._run(lambda s: s.clear_block_position(int(path), pos), path=int(path), block=pos)

    @_tool_errors
    def clear_all_blocks(self, path: int | None = None) -> dict:
        return self._run(lambda s: s.clear_all_blocks(path=path if path is None else int(path)))

    @_tool_errors
    def move_block(self, path: int, from_block: int, to_block: int, overwrite: bool = False) -> dict:
        """Move a signal block (with its params/enable) to another position.

        Read-back verified. Because the move clears the source, an unconfirmed
        move is reported as a loud failure (``ok:false``) rather than a silent
        success. Note: only the block's *current* parameter values move --
        per-snapshot values and controller assignments are not carried over
        (the replay primitives write each param once with the no-snapshot flag).
        """
        try:
            src = self._validate_position(from_block, CLEARABLE_FLOW_POSITIONS, "block")
            dst = self._validate_position(to_block, CLEARABLE_FLOW_POSITIONS, "block")
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        try:
            session = self.conn.get_session()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        try:
            outcome = session.move_block(int(path), src, dst, overwrite=bool(overwrite))
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except (HelixSessionError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}
        meta = {"path": int(path), "from_block": src, "to_block": dst}
        if isinstance(outcome, dict):
            return {"ok": True, "verified": True, "model_id": outcome.get("model_id"), **meta}
        return {
            "ok": False,
            "verified": False,
            "error": "Move was sent but could not be confirmed by read-back; "
            "check get_current_patch (the source block may already be cleared).",
            **meta,
        }

    @_tool_errors
    def set_block_enable(self, path: int, block: int, enabled: bool) -> dict:
        try:
            pos = self._validate_position(block, COPYABLE_FLOW_POSITIONS, "block")
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        return self._run(
            lambda s: s.set_block_enable(int(path), pos, int(bool(enabled))),
            path=int(path),
            block=pos,
            enabled=bool(enabled),
        )

    @_tool_errors
    def set_param(self, path: int, block: int, param: str, value, model: str | None = None, slot: int = 0) -> dict:
        """Set a parameter using a display value or enum label (e.g. Drive 5)."""
        try:
            pos = self._validate_position(block, COPYABLE_FLOW_POSITIONS, "block")
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        try:
            session = self.conn.get_session()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}

        # Resolve which model occupies this block so we can find the parameter.
        try:
            resolved, param_def = self._resolve_block_param(session, int(path), pos, param, model=model)
        except (ValueError, HelixSessionError) as exc:
            return {"ok": False, "error": str(exc)}

        try:
            raw, value_type = to_raw(param_def, value)
        except ConversionError as exc:
            return {"ok": False, "error": str(exc)}

        # Harness params (e.g. a dynamics block's Sidechain) live in a separate
        # on-device structure with their own id space -- writing them through the
        # ordinary numbered-param verb can silently hit an unrelated colliding id.
        if param_def.harness:
            def action(s):
                return s.set_harness_param_value(int(path), pos, param_def.id, raw, value_type=value_type)
        else:
            def action(s):
                return s.set_param_value(int(path), pos, param_def.id, raw, slot=int(slot), value_type=value_type)

        return self._run(
            action,
            model=resolved.name,
            param=param_def.name,
            requested_value=value,
            raw_value=raw,
        )

    @_tool_errors
    def enable_snapshot_control(
        self,
        path: int,
        block: int,
        param: str,
        value: Any = None,
        model: str | None = None,
        slot: int = 0,
        snapshot_index: int | None = None,
    ) -> dict:
        """Enable snapshot control for a block parameter.

        ``value`` is optional; when omitted the current raw value from the edit
        buffer is preserved. When provided, it accepts the same natural display
        values as ``set_param``. ``snapshot_index`` defaults to the active
        snapshot.
        """
        try:
            pos = self._validate_position(block, COPYABLE_FLOW_POSITIONS, "block")
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

        try:
            session = self.conn.get_session()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}

        try:
            resolved, param_def = self._resolve_block_param(session, int(path), pos, param, model=model)
            if snapshot_index is None:
                active = session.get_active_snapshot_index()
                if active is None:
                    return {
                        "ok": False,
                        "error": "Could not read the active snapshot index; pass snapshot_index explicitly.",
                    }
                snapshot = int(active)
            else:
                snapshot = int(snapshot_index)
            if value is None:
                raw = self._raw_param_value_at(session, int(path), pos, param_def.id, harness=param_def.harness)
                if raw is None:
                    return {
                        "ok": False,
                        "error": f"Could not read the current value for {resolved.name} {param_def.name}; "
                        "pass value= to set the snapshot value while enabling control.",
                    }
                value_type = "b" if isinstance(raw, bool) else "i" if isinstance(raw, int) else "f"
                requested = None
            else:
                raw, value_type = to_raw(param_def, value)
                requested = value
        except (ValueError, ConversionError, HelixSessionError) as exc:
            return {"ok": False, "error": str(exc)}

        if param_def.harness:
            def action(s):
                return s.set_harness_param_value(
                    int(path), pos, param_def.id, raw, flags=snapshot, value_type=value_type
                )
        else:
            def action(s):
                return s.set_param_snapshot_control(
                    int(path),
                    pos,
                    param_def.id,
                    raw,
                    snapshot,
                    slot=int(slot),
                    value_type=value_type,
                )

        res = self._run(
            action,
            path=int(path),
            block=pos,
            model=resolved.name,
            param=param_def.name,
            param_id=param_def.id,
            snapshot_index=snapshot,
            raw_value=raw,
            snapshot_flag=snapshot,
        )
        if requested is not None:
            res["requested_value"] = requested
        if not res.get("ok"):
            return res
        try:
            targets = session.get_snapshot_targets(snapshot)
        except HelixSessionError as exc:
            res["snapshot_targets_warning"] = str(exc)
        else:
            if targets is not None:
                res["snapshot_targets"] = targets
        return res

    @_tool_errors
    def copy_path(self, source: int, target: int) -> dict:
        return self._run(lambda s: s.copy_path(int(source), int(target)), source=int(source), target=int(target))

    @_tool_errors
    def set_split(self, path: int, position: int, linked_path: int, linked_position: int) -> dict:
        return self._run(
            lambda s: s.set_split_destination(int(path), int(position), int(linked_path), int(linked_position))
        )

    @_tool_errors
    def set_join(self, path: int, position: int, linked_path: int, linked_position: int) -> dict:
        return self._run(
            lambda s: s.set_join_origin(int(path), int(position), int(linked_path), int(linked_position))
        )

    # Row -> I/O flow position. Row A input/output sit at 0/13, row B at 14/27.
    _INPUT_POSITIONS = {"A": 0, "B": 14}
    _OUTPUT_POSITIONS = {"A": 13, "B": 27}

    @_tool_errors
    def set_input_source(self, path: int, row: str, source: str) -> dict:
        """Set a row's input source (e.g. 'Instrument 2', 'Path 2A', or an id)."""
        return self._set_io(path, row, source, "input", self._INPUT_POSITIONS)

    @_tool_errors
    def set_output_destination(self, path: int, row: str, dest: str) -> dict:
        """Set a row's output destination (e.g. 'Path 2A', 'Multi', or an id)."""
        return self._set_io(path, row, dest, "output", self._OUTPUT_POSITIONS)

    def _set_io(self, path, row, model_ref, io_type, pos_map) -> dict:
        r = str(row).strip().upper()
        if r not in pos_map:
            return {"ok": False, "error": f"row must be 'A' or 'B', got {row!r}."}
        pos = pos_map[r]
        m = self.catalog.resolve_in_category(model_ref, io_type)
        if m is None:
            return {
                "ok": False,
                "error": f"No {io_type} matches {model_ref!r}. "
                f"Use search_models(category='{io_type}').",
            }
        return self._run(
            lambda s: s.set_model(int(path), pos, m.id),
            model=m.name,
            model_id=m.id,
            path=int(path),
            row=r,
            position=pos,
        )

    @_tool_errors
    def add_parallel_path(self, path: int, mode: str = "io_mirror", input_source=None, output_dest=None) -> dict:
        """Build a summed Row A||Row B parallel layer on ``path``.

        Mode ``io_mirror`` (the hardware-verified mechanism): point Row B's input
        (pos 14) at the same source as Row A's input and Row B's output (pos 27)
        at the same destination as Row A's output, so the two rows sum. Pass
        ``input_source`` / ``output_dest`` to override what Row B mirrors. After
        adding the parallel, place blocks on Row B (positions 15-26).

        Idempotent: if Row B already mirrors the same I/O it is a no-op. The
        writes are read-back verified.
        """
        if str(mode) != "io_mirror":
            return {"ok": False, "error": f"mode {mode!r} is not supported yet; use 'io_mirror'."}
        try:
            session = self.conn.get_session()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        p = int(path)

        # Determine the target Row B input source and output destination.
        try:
            in_target = self._resolve_io_target(input_source, "input", self._model_id_at(session, p, 0))
            out_target = self._resolve_io_target(output_dest, "output", self._model_id_at(session, p, 13))
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}

        info = {
            "path": p,
            "row": "B",
            "input_source": in_target,
            "input_source_name": self._model_name(in_target),
            "output_dest": out_target,
            "output_dest_name": self._model_name(out_target),
        }

        # Idempotency: already mirrored on Row B?
        if self._model_id_at(session, p, 14) == in_target and self._model_id_at(session, p, 27) == out_target:
            return {"ok": True, "already_parallel": True, **info}

        res_in = self._run(lambda s: s.set_model(p, 14, in_target))
        if not res_in.get("ok"):
            return {**res_in, **info, "stage": "set_input_b"}
        res_out = self._run(lambda s: s.set_model(p, 27, out_target))
        if not res_out.get("ok"):
            return {**res_out, **info, "stage": "set_output_b"}

        # Read-back verify the merge actually landed.
        verified = (
            self._model_id_at(session, p, 14) == in_target
            and self._model_id_at(session, p, 27) == out_target
        )
        result = {"ok": True, "verified": verified, **info}
        if not verified:
            result["warning"] = (
                "Parallel writes were sent but read-back did not confirm them; "
                "re-check get_current_patch before relying on the routing."
            )
        return result

    def _resolve_io_target(self, override, io_type: str, mirror_id) -> int:
        """Pick an I/O model id: an explicit override (resolved) or the value to mirror."""
        if override is not None:
            m = self.catalog.resolve_in_category(override, io_type)
            if m is None:
                raise ValueError(f"No {io_type} matches {override!r}. Use search_models(category='{io_type}').")
            return m.id
        if not isinstance(mirror_id, int):
            raise ValueError(
                f"Could not read Row A's {io_type} to mirror; "
                f"pass {'input_source' if io_type == 'input' else 'output_dest'}= explicitly."
            )
        return mirror_id

    def _model_name(self, model_id):
        m = self.catalog.get_model(model_id) if isinstance(model_id, int) else None
        return m.name if m else None

    # -- snapshots ------------------------------------------------------------

    @_tool_errors
    def activate_snapshot(self, index: int) -> dict:
        return self._run(lambda s: s.activate_snapshot(int(index)), index=int(index))

    @_tool_errors
    def rename_snapshot(self, index: int, name: str) -> dict:
        return self._run(lambda s: s.set_snapshot_name(int(index), str(name)), index=int(index), name=str(name))

    @_tool_errors
    def set_snapshot_color(self, index: int, color) -> dict:
        color_id = self._resolve_color(color)
        if color_id is None:
            return {"ok": False, "error": f"Unknown snapshot color {color!r}."}
        return self._run(lambda s: s.set_snapshot_color(int(index), color_id), index=int(index), color=color_id)

    @_tool_errors
    def copy_snapshot(self, source_index: int, target_index: int) -> dict:
        return self._run(lambda s: s.copy_snapshot(int(source_index), int(target_index)))

    @staticmethod
    def _resolve_color(color):
        # bool is an int subclass; reject it so set_snapshot_color(..., True)
        # doesn't silently become color 1.
        if isinstance(color, bool):
            return None
        if isinstance(color, int):
            return color
        text = str(color).strip()
        if text.lstrip("-").isdigit():
            return int(text)
        if SNAPSHOT_COLOR_NAMES:
            # SNAPSHOT_COLOR_NAMES is a {index: name} mapping (it may also be a
            # bare sequence of names in other layouts); handle both so a name
            # like "Red" resolves to its index.
            pairs = (
                SNAPSHOT_COLOR_NAMES.items()
                if isinstance(SNAPSHOT_COLOR_NAMES, dict)
                else enumerate(SNAPSHOT_COLOR_NAMES)
            )
            for idx, name in pairs:
                if str(name).lower() == text.lower():
                    return int(idx)
        return None

    # -- setlists & presets (auto-discovered structure) -----------------------

    def _setlists(self, session, force: bool = False) -> list[dict]:
        """Discover and cache the setlist directory (list of setlist containers)."""
        if self._setlists_cache is None or force:
            raw = session.list_setlists() or []
            out = []
            for i, sl in enumerate(raw):
                if not isinstance(sl, dict):
                    continue
                out.append(
                    {
                        "index": i,
                        "cid": sl.get("cid_"),
                        "name": sl.get("name"),
                        "position": sl.get("posi"),
                    }
                )
            self._setlists_cache = out
        return self._setlists_cache

    def _setlist_name(self, session, setlist_cid) -> str | None:
        if setlist_cid is None:
            return None
        for sl in self._setlists(session):
            if sl["cid"] == setlist_cid:
                return sl["name"]
        return None

    def _setlist_contents(self, session, setlist_cid: int, force: bool = False) -> list[dict]:
        """Discover and cache one setlist's presets, with addresses attached."""
        if setlist_cid not in self._contents_cache or force:
            items = session.get_container_contents(int(setlist_cid)) or []
            presets_out = []
            for it in items:
                if not isinstance(it, dict):
                    continue
                position = it.get("posi")
                presets_out.append(
                    {
                        "address": presets.position_to_address(position, self.bank_size)
                        if isinstance(position, int)
                        else None,
                        "position": position,
                        "cid": it.get("cid_"),
                        "name": it.get("name"),
                    }
                )
            presets_out.sort(key=lambda p: (p["position"] if isinstance(p["position"], int) else 1 << 30))
            self._contents_cache[setlist_cid] = presets_out
        return self._contents_cache[setlist_cid]

    def _resolve_setlist_cid(self, session, setlist) -> int | None:
        """Resolve a setlist reference (None=active, index, name, or cid) to a cid."""
        if setlist is None:
            ref = session.get_active_preset_ref()
            if isinstance(ref, dict) and ref.get("ccid") is not None:
                return ref.get("ccid")
            lists = self._setlists(session)
            return lists[0]["cid"] if lists else None
        lists = self._setlists(session)
        if isinstance(setlist, int) or (isinstance(setlist, str) and setlist.lstrip("-").isdigit()):
            n = int(setlist)
            for sl in lists:  # match by cid first, then by list index
                if sl["cid"] == n:
                    return n
            if 0 <= n < len(lists):
                return lists[n]["cid"]
            # Unknown number: don't pass it through as a container id -- browsing
            # a bogus cid would report an empty setlist instead of an error.
            # (If the device structure changed, refresh_setlists re-discovers it.)
            return None
        needle = str(setlist).strip().lower()
        for sl in lists:
            if str(sl["name"]).lower() == needle:
                return sl["cid"]
        for sl in lists:
            if needle in str(sl["name"]).lower():
                return sl["cid"]
        return None

    @_tool_errors
    def refresh_setlists(self) -> dict:
        """Force re-discovery of the setlist structure (clears the cache)."""
        self._setlists_cache = None
        self._contents_cache = {}
        try:
            session = self.conn.get_session()
            lists = self._setlists(session, force=True)
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "setlists": lists}

    @_tool_errors
    def list_setlists(self) -> dict:
        """List all setlists on the device (index, name, cid), marking the active one."""
        try:
            session = self.conn.get_session()
            lists = self._setlists(session)
            ref = session.get_active_preset_ref()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        active_cid = ref.get("ccid") if isinstance(ref, dict) else None
        out = [{**sl, "active": sl["cid"] == active_cid} for sl in lists]
        return {"ok": True, "setlists": out}

    @_tool_errors
    def browse_setlist(self, setlist=None) -> dict:
        """List a setlist's presets with hardware addresses (e.g. 3A), positions,
        names, and content ids. Defaults to the active setlist."""
        try:
            session = self.conn.get_session()
            setlist_cid = self._resolve_setlist_cid(session, setlist)
            if setlist_cid is None:
                return {"ok": False, "error": f"No setlist matches {setlist!r}."}
            contents = self._setlist_contents(session, setlist_cid)
            ref = session.get_active_preset_ref()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        active_cid = ref.get("cid_") if isinstance(ref, dict) else None
        items = [{**p, "active": p["cid"] == active_cid} for p in contents]
        return {
            "ok": True,
            "setlist": self._setlist_name(session, setlist_cid),
            "setlist_cid": setlist_cid,
            "bank_size": self.bank_size,
            "count": len(items),
            "presets": items,
        }

    @_tool_errors
    def list_presets(self, source: str = "user") -> dict:
        def op(session):
            if source.lower().startswith("fact"):
                return session.list_factory_presets()
            return session.list_user_presets()

        try:
            session = self.conn.get_session()
            items = op(session)
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "source": source, "presets": items}

    def _resolve_preset(self, session, preset, setlist=None) -> tuple[int | None, dict | None, str | None]:
        """Resolve a preset reference to (cid, matched_entry, error).

        ``preset`` may be a hardware address ("3A"), a preset name (case-insensitive,
        exact then substring), or an int content id (cid).
        """
        # Explicit content id.
        if isinstance(preset, int):
            return int(preset), None, None

        text = str(preset).strip()

        setlist_cid = self._resolve_setlist_cid(session, setlist)
        contents = self._setlist_contents(session, setlist_cid) if setlist_cid is not None else []

        # Hardware address like "3A".
        if presets.is_address(text, self.bank_size):
            position = presets.address_to_position(text, self.bank_size)
            for entry in contents:
                if entry["position"] == position:
                    return entry["cid"], entry, None
            return None, None, (
                f"No preset at address {text.upper()} (position {position}) in "
                f"setlist {self._setlist_name(session, setlist_cid)!r}."
            )

        # Bare integer string -> treat as content id.
        if text.lstrip("-").isdigit():
            return int(text), None, None

        # Name match (exact, then substring) within the setlist.
        needle = text.lower()
        for entry in contents:
            if str(entry["name"]).lower() == needle:
                return entry["cid"], entry, None
        matches = [e for e in contents if needle in str(e["name"]).lower()]
        if len(matches) == 1:
            return matches[0]["cid"], matches[0], None
        if len(matches) > 1:
            names = ", ".join(f"{m['address']} {m['name']}" for m in matches)
            return None, None, f"{text!r} is ambiguous; matches: {names}"
        return None, None, f"No preset matches {text!r} in setlist {self._setlist_name(session, setlist_cid)!r}."

    @_tool_errors
    def load_preset(self, preset, setlist=None, force: bool = False, save_first: bool = False) -> dict:
        """Load a preset by address ("3A"), name, or content id, into the edit buffer.

        Loading replaces the live edit buffer, discarding any unsaved edits. To
        prevent silent loss this is **guarded**: if the current buffer has
        unsaved edits it refuses by default and returns ``requires_force:true``.
        Choose one:

        - ``save_first=true`` -- save the active preset (verified) and only load
          if the save is confirmed;
        - ``force=true`` -- discard the unsaved edits and load anyway.
        """
        try:
            session = self.conn.get_session()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        try:
            cid, entry, err = self._resolve_preset(session, preset, setlist)
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        if err:
            return {"ok": False, "error": err}

        # Guard against discarding unsaved edits (the exact loss we hit live).
        if not force:
            try:
                dirty = session.is_preset_edited()
            except HelixSessionError:
                dirty = None
            if dirty:
                if save_first:
                    save_res = self.save_preset(preset=None, confirm=True)
                    if not save_res.get("ok"):
                        return {
                            "ok": False,
                            "error": "Refusing to load: saving the current preset first failed, "
                            "so loading would lose the unsaved edits. "
                            + str(save_res.get("error") or save_res.get("warning") or ""),
                            "save_result": save_res,
                        }
                else:
                    return {
                        "ok": False,
                        "requires_force": True,
                        "error": "The current preset has unsaved edits that loading would "
                        "discard. Pass save_first=true to save it first, or force=true to "
                        "discard and load anyway.",
                        "content_id": int(cid),
                        **({"address": entry.get("address"), "name": entry.get("name")} if entry else {}),
                    }

        result = self._run(lambda s: s.load_preset_with_cid(int(cid)), content_id=int(cid))
        if result.get("ok"):
            # Loading replaced the buffer; checkpoints from the previous patch are stale.
            self._checkpoints.clear()
        if entry:
            result.update({"address": entry.get("address"), "name": entry.get("name")})
        return result

    @_tool_errors
    def save_preset(self, preset=None, confirm: bool = False, timeout: float = 6.0) -> dict:
        """Overwrite a preset with the current edit buffer. Requires confirm=True.

        ``preset`` may be an address/name/cid; defaults to the active preset.
        The save is **verified**: it waits for the device to confirm the flash
        write landed (the unsaved-edits flag clears) and only then reports
        success. If it can't confirm, it returns ``ok:false`` with a warning so
        the caller never switches presets on top of an unfinished write.
        ``timeout`` (seconds) bounds the confirmation wait; flash saves can take
        a few seconds.
        """
        try:
            session = self.conn.get_session()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        try:
            if preset is None:
                cid = session.get_active_preset_content_id()
                entry = None
                err = None if cid is not None else "No active preset to save."
            else:
                cid, entry, err = self._resolve_preset(session, preset, None)
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        if err:
            return {"ok": False, "error": err}
        if not confirm:
            return {
                "ok": False,
                "error": "save_preset overwrites the stored preset and is gated. "
                "Re-call with confirm=true to proceed.",
                "requires_confirmation": True,
                "content_id": int(cid),
                **({"address": entry.get("address"), "name": entry.get("name")} if entry else {}),
            }
        meta = {
            "content_id": int(cid),
            **({"address": entry.get("address"), "name": entry.get("name")} if entry else {}),
        }
        try:
            outcome = session.save_preset_with_cid(int(cid), wait_clean=True, timeout=float(timeout))
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True, **meta}
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc), **meta}
        return self._interpret_save_outcome(outcome, meta)

    @staticmethod
    def _interpret_save_outcome(outcome, meta: dict) -> dict:
        """Turn session.save_preset_with_cid's result into a tool envelope.

        A successful save is proven by the device's synchronous ``/status`` ack
        on the ``/SetContentData`` write, so ``ok:true`` here means persisted.
        """
        saved = isinstance(outcome, dict) and outcome.get("saved") is True
        if saved:
            return {"ok": True, "verified": True, "edited_after": False, **meta}
        reason = outcome.get("reason") if isinstance(outcome, dict) else None
        detail = outcome.get("detail") if isinstance(outcome, dict) else None
        return {
            "ok": False,
            "verified": False,
            "error": "Save was not confirmed by the device, so the write may not have "
            "persisted. Do NOT switch presets; re-check get_status and try save_preset again.",
            "reason": reason or "unconfirmed",
            **({"detail": detail} if detail else {}),
            **meta,
        }

    # Helix setlist slots are always populated; a free slot is a factory blank.
    _BLANK_PRESET_NAMES = {"", "new preset", "empty"}

    @classmethod
    def _is_blank_preset(cls, name) -> bool:
        return str(name or "").strip().lower() in cls._BLANK_PRESET_NAMES

    def _first_blank_slot(self, session, setlist_cid) -> dict | None:
        for entry in self._setlist_contents(session, setlist_cid):
            if self._is_blank_preset(entry.get("name")):
                return entry
        return None

    def _targets_active_storage(self, session, cid) -> bool:
        """True if ``cid`` resolves to the same storage as the active preset."""
        try:
            active_cid = session.get_active_preset_content_id()
            if active_cid is None:
                return False
            return session.resolve_storage_content_id(int(active_cid)) == session.resolve_storage_content_id(int(cid))
        except HelixSessionError:
            return False

    @_tool_errors
    def save_preset_as(
        self,
        target=None,
        name: str | None = None,
        setlist=None,
        confirm: bool = False,
        overwrite: bool = False,
        timeout: float = 6.0,
    ) -> dict:
        """Save the current edit buffer to a *different* slot ("Save As").

        ``target`` is an address/name/cid; omit it to auto-pick the first empty
        ("New Preset") slot in the setlist. ``name`` optionally renames the saved
        preset. DESTRUCTIVE: requires ``confirm=true``. An existing, non-blank
        target is protected -- you must pass ``overwrite=true`` to replace it.

        Saving to a slot other than the active one deliberately leaves the active
        preset's unsaved-edits flag intact (the live buffer still differs from the
        active stored preset), so the load dirty-guard keeps protecting it.
        """
        try:
            session = self.conn.get_session()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}

        # Resolve the destination slot.
        auto_picked = target is None
        try:
            if target is None:
                setlist_cid = self._resolve_setlist_cid(session, setlist)
                if setlist_cid is None:
                    return {"ok": False, "error": "No setlist to save into."}
                entry = self._first_blank_slot(session, setlist_cid)
                if entry is None:
                    return {
                        "ok": False,
                        "error": "No empty ('New Preset') slot found in setlist "
                        f"{self._setlist_name(session, setlist_cid)!r}; pass target= to choose a slot.",
                    }
                cid, err = entry["cid"], None
            else:
                cid, entry, err = self._resolve_preset(session, target, setlist)
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        if err:
            return {"ok": False, "error": err}

        dest_name = entry.get("name") if entry else None
        dest_is_blank = self._is_blank_preset(dest_name) if entry else False

        # Guard: never silently clobber an existing, non-blank preset.
        if entry and not dest_is_blank and not overwrite:
            return {
                "ok": False,
                "requires_overwrite": True,
                "error": f"Slot {entry.get('address') or cid} already holds {dest_name!r}. "
                "Pass overwrite=true to replace it, or choose an empty slot / different target.",
                "content_id": int(cid),
                "address": entry.get("address"),
                "name": dest_name,
            }

        meta = {
            "content_id": int(cid),
            **({"address": entry.get("address")} if entry else {}),
            "name": name or dest_name,
            **({"auto_picked": True} if auto_picked else {}),
        }

        if not confirm:
            # Name the slot's current contents explicitly: "blank" detection is
            # name-based, so a genuine preset that happens to be called
            # "New Preset" must be visible in the gate before it is overwritten.
            current = f" (currently {dest_name!r})" if dest_name is not None else ""
            picked = "auto-picked slot" if auto_picked else "slot"
            return {
                "ok": False,
                "requires_confirmation": True,
                "error": f"save_preset_as writes the current sound to {picked} "
                f"{meta.get('address') or cid}{current}"
                f"{(' as ' + repr(name)) if name else ''}. "
                "Re-call with confirm=true.",
                **meta,
            }

        clear_edited = self._targets_active_storage(session, cid)
        try:
            outcome = session.save_preset_with_cid(
                int(cid), wait_clean=True, timeout=float(timeout), clear_edited=clear_edited
            )
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True, **meta}
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc), **meta}

        result = self._interpret_save_outcome(outcome, meta)
        if not result.get("ok"):
            return result

        # Rename the saved preset if requested.
        if name:
            try:
                session.rename_content(int(cid), str(name))
            except HelixSessionError as exc:
                result["rename_warning"] = f"Saved, but rename failed: {exc}"

        # Slot contents changed; drop the cache so addresses/names re-read fresh.
        self._contents_cache = {}
        result["saved_as"] = True
        if not clear_edited:
            # We wrote a different slot; the active preset is still dirty.
            result.pop("edited_after", None)
            result["active_preset_still_edited"] = True
            result["note"] = (
                "Saved to a different slot; the active preset still has your unsaved edits. "
                "Use save_preset (or load_preset save_first) for the active one."
            )
        return result

    @_tool_errors
    def rename_preset(self, preset, name: str) -> dict:
        """Rename a preset by address/name/cid."""
        try:
            session = self.conn.get_session()
        except NotConnectedError as exc:
            return {"ok": False, "error": str(exc), "not_connected": True}
        try:
            cid, _entry, err = self._resolve_preset(session, preset, None)
        except HelixSessionError as exc:
            return {"ok": False, "error": str(exc)}
        if err:
            return {"ok": False, "error": err}
        result = self._run(lambda s: s.rename_content(int(cid), str(name)), content_id=int(cid), name=str(name))
        # The rename invalidates cached names for that setlist.
        self._contents_cache = {}
        return result

    # -- globals --------------------------------------------------------------

    _TEMPO_SCOPES = {
        "global": "global.tempo.bpm",
        "preset": "preset.tempo.bpm",
    }

    @_tool_errors
    def set_tempo(self, bpm: float, scope: str = "global") -> dict:
        scope = str(scope).lower()
        key = self._TEMPO_SCOPES.get(scope)
        if key is None:
            return {
                "ok": False,
                "error": f"scope must be one of {sorted(self._TEMPO_SCOPES)}; got {scope!r}.",
            }
        return self._run(lambda s: s.set_property(key, float(bpm), "f"), bpm=float(bpm), scope=scope)

    @_tool_errors
    def set_auto_cab(self, enabled: bool) -> dict:
        return self._run(lambda s: s.set_auto_cab(bool(enabled)), enabled=bool(enabled))

    @_tool_errors
    def set_preset_notes(self, text: str) -> dict:
        return self._run(lambda s: s.set_preset_notes(str(text)))

    # -- batch ----------------------------------------------------------------

    _BATCH_OPS = {
        "set_param",
        "enable_snapshot_control",
        "set_block_model",
        "insert_block",
        "append_block",
        "clear_block",
        "clear_all_blocks",
        "move_block",
        "set_block_enable",
        "activate_snapshot",
        "rename_snapshot",
        "set_snapshot_color",
        "copy_path",
        "set_split",
        "set_join",
        "set_input_source",
        "set_output_destination",
        "add_parallel_path",
        "set_tempo",
        "set_auto_cab",
    }

    @_tool_errors
    def apply_actions(self, actions: list[dict]) -> dict:
        """Run a sequence of edit operations. Each action is {"op": <name>, ...kwargs}.

        Stops at the first failure and reports how far it got. Destructive
        preset saves are intentionally excluded -- call save_preset separately.
        """
        if not isinstance(actions, list):
            return {"ok": False, "error": "actions must be a list of {op, ...} objects."}
        results = []
        for i, action in enumerate(actions):
            if not isinstance(action, dict) or "op" not in action:
                return {"ok": False, "error": f"action {i} missing 'op'.", "results": results}
            op = action["op"]
            if op not in self._BATCH_OPS:
                return {"ok": False, "error": f"action {i}: unsupported op {op!r}.", "results": results}
            kwargs = {k: v for k, v in action.items() if k != "op"}
            method = getattr(self, op)
            try:
                res = method(**kwargs)
            except TypeError as exc:
                # Bad/extra/missing kwargs for this op: report instead of letting
                # the exception escape the tool call.
                return {
                    "ok": False,
                    "error": f"action {i} ({op}): {exc}",
                    "completed": i,
                    "results": results,
                }
            results.append({"op": op, **res})
            if not res.get("ok", False):
                return {"ok": False, "completed": i, "results": results}
        return {"ok": True, "completed": len(results), "results": results}
