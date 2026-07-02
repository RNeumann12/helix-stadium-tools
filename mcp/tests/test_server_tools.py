"""HelixTools behaviour, driven through a recording FakeSession (no hardware)."""

import unittest

from helix.session import HelixStatusError

from helix_mcp.catalog import ModelCatalog
from helix_mcp.connection import ConnectionManager
from helix_mcp.tools import HelixTools


def edit_buffer_with_2204_at_path0_pos1():
    """Minimal normalized edit buffer: a 2204 Mod (id 628) at path 0, position 1."""
    block = {
        "id__": 100,
        "enbl": True,
        "mdls": [{"id__": 628, "parm": [{"pid_": 1, "valu": 0.33}]}],
    }
    flow0 = {"blks": [block], "bmap": [-1, 0]}  # bmap[1] -> blks[0]
    flow1 = {"blks": [], "bmap": []}
    return {"sfg_": {"flow": [flow0, flow1]}, "snps": [
        {"si__": 0, "name": "Verse", "colr": 1, "bpm_": 120},
        {"si__": 1, "name": "Chorus", "colr": 2, "bpm_": 120},
    ]}


def edit_buffer_with_rochester_comp_at_path0_pos1():
    """Rochester Comp (id 31) at path 0, position 1: its harness Sidechain (id 1,
    value index 3 = "Mic") and ordinary Gain (id 1, value 3) share the same
    numbered id -- the exact collision the harness-param-write bug hinges on."""
    block = {
        "id__": 200,
        "enbl": True,
        "mdls": [{"id__": 31, "parm": [{"pid_": 1, "valu": 3.0}]}],
        "hrns": {"id__": 830, "parm": [{"pid_": 1, "valu": 3}]},
    }
    flow0 = {"blks": [block], "bmap": [-1, 0]}
    flow1 = {"blks": [], "bmap": []}
    return {"sfg_": {"flow": [flow0, flow1]}, "snps": [
        {"si__": 0, "name": "Verse", "colr": 1, "bpm_": 120},
    ]}


def _blk(model_id, params=None):
    return {"id__": model_id, "enbl": True, "mdls": [{"id__": model_id, "parm": params or []}]}


def edit_buffer_summed_parallel():
    """Path 0 with Row A and Row B both occupied, sharing input (774) and output (783)."""
    blks = [
        _blk(774),           # 0: input A (Instrument 2)
        _blk(628),           # 1: row A signal (2204 Mod)
        _blk(783),           # 2: output A (Matrix)
        _blk(774),           # 3: input B (mirrors A)
        _blk(841),           # 4: row B signal (any block id present in catalog)
        _blk(783),           # 5: output B (same dest as A -> summed)
    ]
    bmap = [-1] * 28
    bmap[0], bmap[1], bmap[13], bmap[14], bmap[15], bmap[27] = 0, 1, 2, 3, 4, 5
    flow0 = {"blks": blks, "bmap": bmap}
    flow1 = {"blks": [], "bmap": []}
    return {"sfg_": {"flow": [flow0, flow1]}, "snps": []}


class FakeSession:
    """Records every call; returns canned values where tools read them."""

    def __init__(self, edit_buffer=None, edited=False, save_succeeds=True, move_succeeds=True):
        self.calls = []
        self._edit_buffer = edit_buffer if edit_buffer is not None else edit_buffer_with_2204_at_path0_pos1()
        # Stateful unsaved-edits flag so save/dirty-guard behaviour is testable.
        self._edited = edited
        self._save_succeeds = save_succeeds
        self._move_succeeds = move_succeeds

    def __getattr__(self, name):
        def recorder(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return 0  # device status OK
        return recorder

    # Explicit readers (so they aren't just recorded as no-ops):
    def get_edit_buffer_state(self):
        self.calls.append(("get_edit_buffer_state", (), {}))
        return self._edit_buffer

    def get_snapshots(self):
        self.calls.append(("get_snapshots", (), {}))
        return self._edit_buffer.get("snps")

    def get_snapshot_targets(self, index):
        self.calls.append(("get_snapshot_targets", (index,), {}))
        return [16, 17]

    def get_product_info(self):
        return {"name": "Helix Stadium", "firmware": "1.0"}

    def get_active_preset_content_id(self):
        return 490  # posi 11 -> cid 479 + 11

    def get_active_preset_ref(self):
        # Active = "Last Resort" at posi 11 (3D) in setlist 477.
        return {"ccid": 477, "cid_": 490, "posi": 11, "name": "Last Resort"}

    def list_setlists(self):
        self.calls.append(("list_setlists", (), {}))
        return [
            {"cid_": 215, "name": "Monstera Blue", "posi": 0},
            {"cid_": 477, "name": "Git&Bass", "posi": 1},
        ]

    def get_container_contents(self, cid):
        self.calls.append(("get_container_contents", (cid,), {}))
        if int(cid) != 477:
            return []
        names = [
            "FaceToFace", "Like Ghosts", "Fucked Up", "Too Many People",
            "Insomnia", "Mammamia", "Supermassive", "Come as you are",
            "Again", "Passenger Prince", "In Ruins", "Last Resort",
        ]
        return [
            {"posi": i, "cid_": 479 + i, "rcid": 478 + i, "name": n}
            for i, n in enumerate(names)
        ]

    def get_active_snapshot_index(self):
        return 0

    def is_preset_edited(self):
        return self._edited

    def save_preset_with_cid(
        self, content_id, wait_clean=True, timeout=None, settle_delay=0.15, clear_edited=True
    ):
        self.calls.append(
            ("save_preset_with_cid", (content_id,), {"wait_clean": wait_clean, "timeout": timeout, "clear_edited": clear_edited})
        )
        if not wait_clean:
            return None
        if self._save_succeeds:
            if clear_edited:
                self._edited = False
            return {"saved": True}
        return {"saved": False, "reason": "no-ack", "detail": "simulated no ack"}

    def resolve_storage_content_id(self, content_id):
        # Fake: rcid = cid - 1 (mirrors the get_container_contents rcid mapping),
        # so different slots resolve to different storage ids.
        return int(content_id) - 1

    def load_preset_with_cid(self, content_id):
        self.calls.append(("load_preset_with_cid", (content_id,), {}))
        self._edited = False
        return 0

    # Edit-buffer blob (for checkpoint): a real msgpack snapshot of the live state
    # so the replay-based restore can decode it. Falls back when msgpack is absent.
    def get_edit_buffer_blob(self):
        self.calls.append(("get_edit_buffer_blob", (), {}))
        try:
            import msgpack
        except Exception:
            return b"BLOB-A"
        return msgpack.packb(self._edit_buffer, use_bin_type=True)

    def restore_signal_chain(self, state, wait_status=True):
        # Stand-in for the granular replay: apply the captured state to the buffer
        # so _verify_signal_chain reads it back as a match (the real replay is
        # validated against hardware).
        import copy

        self.calls.append(("restore_signal_chain", (), {"wait_status": wait_status}))
        self._edit_buffer = copy.deepcopy(state)
        self._edited = True
        flows = state.get("sfg_", {}).get("flow", []) if isinstance(state, dict) else []
        n = sum(len(f.get("blks", [])) for f in flows if isinstance(f, dict))
        return {"flows": len(flows), "entry_count": n}

    # Stateful buffer mutators so verify/read-back and move/parallel are testable.
    def _flow(self, path):
        return self._edit_buffer.setdefault("sfg_", {}).setdefault("flow", [])[int(path)]

    def set_model(self, path, pos, model_id, slot=0):
        self.calls.append(("set_model", (path, pos, model_id), {"slot": slot}))
        self._edited = True
        flow = self._flow(path)
        blks = flow.setdefault("blks", [])
        bmap = flow.setdefault("bmap", [])
        while len(bmap) <= int(pos):
            bmap.append(-1)
        blks.append({"id__": model_id, "enbl": True, "mdls": [{"id__": model_id, "parm": []}]})
        bmap[int(pos)] = len(blks) - 1
        return 0

    def clear_block_position(self, path, pos):
        self.calls.append(("clear_block_position", (path, pos), {}))
        self._edited = True
        bmap = self._flow(path).get("bmap", [])
        if int(pos) < len(bmap):
            bmap[int(pos)] = -1
        return 0

    def set_block_enable(self, path, pos, enabled):
        self.calls.append(("set_block_enable", (path, pos, enabled), {}))
        self._edited = True
        return 0

    def set_param_value(self, path, pos, param_id, value, slot=0, flags=-1, value_type="f"):
        self.calls.append(
            ("set_param_value", (path, pos, param_id, value), {"slot": slot, "flags": flags, "value_type": value_type})
        )
        self._edited = True
        return 0

    def set_param_snapshot_control(self, path, pos, param_id, value, snapshot_index, slot=0, value_type="f"):
        self.calls.append(
            (
                "set_param_snapshot_control",
                (path, pos, param_id, value, snapshot_index),
                {"slot": slot, "value_type": value_type},
            )
        )
        self._edited = True
        return 0

    def move_block(self, path, from_position, to_position, overwrite=False):
        self.calls.append(("move_block", (path, from_position, to_position), {"overwrite": overwrite}))
        if not self._move_succeeds:
            return None  # mimics an unconfirmed read-back
        self._edited = True
        flow = self._flow(path)
        blks = flow.setdefault("blks", [])
        bmap = flow.setdefault("bmap", [])
        while len(bmap) <= max(int(from_position), int(to_position)):
            bmap.append(-1)
        src_idx = bmap[int(from_position)]
        model_id = None
        if isinstance(src_idx, int) and 0 <= src_idx < len(blks):
            model_id = blks[src_idx]["mdls"][0]["id__"]
        bmap[int(to_position)] = src_idx
        bmap[int(from_position)] = -1
        return {"path": path, "from_position": from_position, "to_position": to_position, "model_id": model_id}

    def call_names(self):
        return [c[0] for c in self.calls]

    def find_call(self, name):
        for c in self.calls:
            if c[0] == name:
                return c
        return None


def make_tools(session=None):
    cat = ModelCatalog.load()
    sess = session or FakeSession()
    conn = ConnectionManager(host="fake", session_factory=lambda: sess)
    return HelixTools(cat, conn), sess


class TestCatalogTools(unittest.TestCase):
    def test_search_and_get_model_offline(self):
        tools, _ = make_tools()
        res = tools.search_models("2204", category="amp")
        self.assertGreaterEqual(res["count"], 1)
        m = tools.get_model("2204 Mod")
        self.assertEqual(m["id"], 628)
        self.assertTrue(any(p["name"] == "Drive" for p in m["params"]))


class TestSetParam(unittest.TestCase):
    def test_set_param_infers_model_and_converts(self):
        tools, sess = make_tools()
        res = tools.set_param(path=0, block=1, param="Drive", value=5)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["model"], "2204 Mod")
        self.assertAlmostEqual(res["raw_value"], 0.5)
        name, args, kwargs = sess.find_call("set_param_value")
        # signature: set_param_value(path, block, param_id, value, slot=, value_type=)
        self.assertEqual(args[0], 0)
        self.assertEqual(args[1], 1)
        self.assertEqual(args[2], 1)  # Drive param id
        self.assertAlmostEqual(args[3], 0.5)
        self.assertEqual(kwargs["value_type"], "f")

    def test_set_param_explicit_model_enum(self):
        tools, sess = make_tools()
        res = tools.set_param(path=0, block=1, param="Mic", value="67 Cond", model="1x10 US Princess")
        self.assertTrue(res["ok"], res)
        name, args, kwargs = sess.find_call("set_param_value")
        self.assertEqual(args[3], 11)  # index of "67 Cond"
        self.assertEqual(kwargs["value_type"], "i")

    def test_set_param_unknown_param(self):
        tools, _ = make_tools()
        res = tools.set_param(path=0, block=1, param="Nonexistent", value=1)
        self.assertFalse(res["ok"])
        self.assertIn("no parameter", res["error"].lower())

    def test_set_param_invalid_position(self):
        tools, _ = make_tools()
        res = tools.set_param(path=0, block=99, param="Drive", value=5)
        self.assertFalse(res["ok"])
        self.assertIn("position", res["error"].lower())

    def test_set_param_empty_block(self):
        tools, _ = make_tools()
        res = tools.set_param(path=1, block=2, param="Drive", value=5)
        self.assertFalse(res["ok"])
        self.assertIn("no block", res["error"].lower())

    def test_enable_snapshot_control_preserves_current_value(self):
        tools, sess = make_tools()
        res = tools.enable_snapshot_control(path=0, block=1, param="Drive")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["model"], "2204 Mod")
        self.assertEqual(res["param"], "Drive")
        self.assertEqual(res["snapshot_index"], 0)
        self.assertAlmostEqual(res["raw_value"], 0.33)
        self.assertEqual(res["snapshot_targets"], [16, 17])
        name, args, kwargs = sess.find_call("set_param_snapshot_control")
        self.assertEqual(args[:5], (0, 1, 1, 0.33, 0))
        self.assertEqual(kwargs["value_type"], "f")

    def test_enable_snapshot_control_sets_value_and_snapshot(self):
        tools, sess = make_tools()
        res = tools.enable_snapshot_control(path=0, block=1, param="Drive", value=5, snapshot_index=3)
        self.assertTrue(res["ok"], res)
        self.assertAlmostEqual(res["raw_value"], 0.5)
        self.assertEqual(res["requested_value"], 5)
        self.assertEqual(res["snapshot_flag"], 3)
        name, args, kwargs = sess.find_call("set_param_snapshot_control")
        self.assertEqual(args[:5], (0, 1, 1, 0.5, 3))

    def test_enable_snapshot_control_requires_value_if_current_missing(self):
        buf = edit_buffer_with_2204_at_path0_pos1()
        buf["sfg_"]["flow"][0]["blks"][0]["mdls"][0]["parm"] = []
        tools, sess = make_tools(session=FakeSession(edit_buffer=buf))
        res = tools.enable_snapshot_control(path=0, block=1, param="Drive")
        self.assertFalse(res["ok"])
        self.assertIn("pass value", res["error"])
        self.assertIsNone(sess.find_call("set_param_snapshot_control"))


class TestSetParamHarness(unittest.TestCase):
    """Regression coverage for the harness-param-write bug: a harness param
    (e.g. Sidechain) must never go out as a plain numbered /ParamValueSet, since
    its catalog id routinely collides with a real numbered param's id on the
    same model (here: Rochester Comp's Sidechain and Gain both use id 1)."""

    def test_set_param_harness_dispatches_to_harness_verb(self):
        buf = edit_buffer_with_rochester_comp_at_path0_pos1()
        tools, sess = make_tools(session=FakeSession(edit_buffer=buf))
        res = tools.set_param(path=0, block=1, param="Sidechain", value="Mic")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["model"], "Rochester Comp")
        self.assertEqual(res["param"], "Sidechain")
        self.assertIsNone(sess.find_call("set_param_value"))
        name, args, kwargs = sess.find_call("set_harness_param_value")
        self.assertEqual(args[:3], (0, 1, 1))
        self.assertEqual(args[3], 3)  # index of "Mic"
        self.assertEqual(kwargs["value_type"], "i")

    def test_set_param_ordinary_param_unaffected_by_colliding_harness_id(self):
        buf = edit_buffer_with_rochester_comp_at_path0_pos1()
        tools, sess = make_tools(session=FakeSession(edit_buffer=buf))
        res = tools.set_param(path=0, block=1, param="Gain", value=5)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["param"], "Gain")
        self.assertIsNone(sess.find_call("set_harness_param_value"))
        name, args, kwargs = sess.find_call("set_param_value")
        self.assertEqual(args[:3], (0, 1, 1))
        self.assertAlmostEqual(args[3], 5)

    def test_enable_snapshot_control_harness_dispatches_to_harness_verb(self):
        buf = edit_buffer_with_rochester_comp_at_path0_pos1()
        tools, sess = make_tools(session=FakeSession(edit_buffer=buf))
        res = tools.enable_snapshot_control(path=0, block=1, param="Sidechain", snapshot_index=2)
        self.assertTrue(res["ok"], res)
        self.assertIsNone(sess.find_call("set_param_snapshot_control"))
        name, args, kwargs = sess.find_call("set_harness_param_value")
        self.assertEqual(args[:3], (0, 1, 1))
        self.assertEqual(args[3], 3)  # preserved current raw value ("Mic")
        self.assertEqual(kwargs["flags"], 2)

    def test_get_current_patch_shows_harness_param_distinct_from_colliding_gain(self):
        buf = edit_buffer_with_rochester_comp_at_path0_pos1()
        tools, _ = make_tools(session=FakeSession(edit_buffer=buf))
        patch = tools.get_current_patch()
        blk = next(b for b in patch["paths"][0]["blocks"] if b["position"] == 1)
        params = {p["name"]: p["value"] for p in blk["params"]}
        self.assertEqual(params["Sidechain"], "Mic")
        self.assertEqual(params["Gain"], 3)


class TestEditing(unittest.TestCase):
    def test_set_block_model_resolves_name(self):
        tools, sess = make_tools()
        res = tools.set_block_model(path=0, block=2, model="2204 Mod")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["model_id"], 628)
        name, args, kwargs = sess.find_call("set_model")
        self.assertEqual(args[:3], (0, 2, 628))

    def test_set_block_model_unknown(self):
        tools, _ = make_tools()
        res = tools.set_block_model(path=0, block=2, model="Totally Fake Amp")
        self.assertFalse(res["ok"])

    def test_insert_block_validates_position(self):
        tools, _ = make_tools()
        res = tools.insert_block(path=0, block=13, model="2204 Mod")  # 13 not clearable
        self.assertFalse(res["ok"])

    def test_clear_block(self):
        tools, sess = make_tools()
        res = tools.clear_block(path=0, block=1)
        self.assertTrue(res["ok"])
        self.assertIsNotNone(sess.find_call("clear_block_position"))

    def test_set_block_enable(self):
        tools, sess = make_tools()
        res = tools.set_block_enable(path=0, block=1, enabled=False)
        self.assertTrue(res["ok"])
        name, args, kwargs = sess.find_call("set_block_enable")
        self.assertEqual(args, (0, 1, 0))

    def test_set_block_model_rejects_io_model_at_signal_position(self):
        tools, sess = make_tools()
        res = tools.set_block_model(path=0, block=2, model="Instrument 2")
        self.assertFalse(res["ok"])
        self.assertIn("input", res["error"].lower())
        self.assertIsNone(sess.find_call("set_model"))

    def test_set_block_model_rejects_signal_model_at_io_position(self):
        tools, sess = make_tools()
        res = tools.set_block_model(path=0, block=0, model="2204 Mod")  # pos 0 = input
        self.assertFalse(res["ok"])
        self.assertIn("input slot", res["error"].lower())
        self.assertIsNone(sess.find_call("set_model"))

    def test_set_block_model_rejects_output_model_at_input_slot(self):
        tools, sess = make_tools()
        res = tools.set_block_model(path=0, block=0, model="Path 2A")  # output at input slot
        self.assertFalse(res["ok"])
        self.assertIsNone(sess.find_call("set_model"))

    def test_move_block_verified(self):
        tools, sess = make_tools()  # default buffer: 2204 at path 0 pos 1
        res = tools.move_block(path=0, from_block=1, to_block=3)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["verified"])
        self.assertEqual(res["model_id"], 628)
        name, args, kwargs = sess.find_call("move_block")
        self.assertEqual(args, (0, 1, 3))

    def test_move_block_validates_positions(self):
        tools, _ = make_tools()
        res = tools.move_block(path=0, from_block=1, to_block=13)  # 13 is an I/O slot
        self.assertFalse(res["ok"])

    def test_move_block_unconfirmed_is_loud_failure(self):
        sess = FakeSession(move_succeeds=False)
        tools, _ = make_tools(session=sess)
        res = tools.move_block(path=0, from_block=1, to_block=3)
        self.assertFalse(res["ok"])
        self.assertFalse(res["verified"])
        self.assertIn("could not be confirmed", res["error"].lower())


class TestAppendAndNextEmpty(unittest.TestCase):
    def test_next_empty_on_empty_row_is_first_slot(self):
        tools, _ = make_tools()  # path 1 is entirely empty
        res = tools.next_empty_block(path=1, row="A")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["position"], 1)
        self.assertFalse(res["full"])
        self.assertEqual(res["occupied"], [])

    def test_next_empty_appends_after_last_occupied(self):
        # Default buffer: a 2204 at path 0, row A, position 1.
        tools, _ = make_tools()
        res = tools.next_empty_block(path=0, row="A")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["occupied"], [1])
        self.assertEqual(res["position"], 2)  # just after the last block

    def test_next_empty_row_b_uses_b_positions(self):
        tools, _ = make_tools()  # path 1 empty
        res = tools.next_empty_block(path=1, row="B")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["position"], 15)

    def test_next_empty_full_row(self):
        # Fill every row-A signal slot (1-12) on path 0.
        blks = [_blk(628) for _ in range(12)]
        bmap = [-1] * 28
        for i, pos in enumerate(range(1, 13)):
            bmap[pos] = i
        flow0 = {"blks": blks, "bmap": bmap}
        buf = {"sfg_": {"flow": [flow0, {"blks": [], "bmap": []}]}, "snps": []}
        tools, _ = make_tools(session=FakeSession(edit_buffer=buf))
        res = tools.next_empty_block(path=0, row="A")
        self.assertTrue(res["ok"], res)
        self.assertIsNone(res["position"])
        self.assertTrue(res["full"])

    def test_next_empty_rejects_bad_row(self):
        tools, _ = make_tools()
        res = tools.next_empty_block(path=0, row="C")
        self.assertFalse(res["ok"])

    def test_append_block_picks_end_of_row(self):
        # Default buffer has a block at pos 1; append should land at pos 2.
        tools, sess = make_tools()
        res = tools.append_block(path=0, model="2204 Mod", row="A")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["block"], 2)
        self.assertEqual(res["model_id"], 628)
        name, args, kwargs = sess.find_call("insert_block")
        self.assertEqual(args[:3], (0, 2, 628))

    def test_append_block_on_empty_row(self):
        tools, sess = make_tools()
        res = tools.append_block(path=1, model="2204 Mod", row="A")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["block"], 1)
        name, args, kwargs = sess.find_call("insert_block")
        self.assertEqual(args[:3], (1, 1, 628))

    def test_append_block_full_row_errors(self):
        blks = [_blk(628) for _ in range(12)]
        bmap = [-1] * 28
        for i, pos in enumerate(range(1, 13)):
            bmap[pos] = i
        flow0 = {"blks": blks, "bmap": bmap}
        buf = {"sfg_": {"flow": [flow0, {"blks": [], "bmap": []}]}, "snps": []}
        sess = FakeSession(edit_buffer=buf)
        tools, _ = make_tools(session=sess)
        res = tools.append_block(path=0, model="2204 Mod", row="A")
        self.assertFalse(res["ok"])
        self.assertTrue(res["full"])
        self.assertIsNone(sess.find_call("insert_block"))

    def test_append_block_unknown_model(self):
        tools, sess = make_tools()
        res = tools.append_block(path=0, model="Totally Fake Amp", row="A")
        self.assertFalse(res["ok"])
        self.assertIsNone(sess.find_call("insert_block"))


class TestIORouting(unittest.TestCase):
    def test_set_input_source_by_name(self):
        tools, sess = make_tools()
        res = tools.set_input_source(path=1, row="B", source="Instrument 2")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["model_id"], 774)
        self.assertEqual(res["position"], 14)
        name, args, kwargs = sess.find_call("set_model")
        self.assertEqual(args[:3], (1, 14, 774))

    def test_set_input_source_by_id(self):
        tools, sess = make_tools()
        res = tools.set_input_source(path=0, row="A", source=771)  # None input
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["model_id"], 771)
        self.assertEqual(res["position"], 0)

    def test_set_output_destination_by_name(self):
        tools, sess = make_tools()
        res = tools.set_output_destination(path=1, row="B", dest="Path 2A")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["model_id"], 779)
        self.assertEqual(res["position"], 27)
        name, args, kwargs = sess.find_call("set_model")
        self.assertEqual(args[:3], (1, 27, 779))

    def test_io_none_disambiguates_by_category(self):
        tools, _ = make_tools()
        self.assertEqual(tools.set_input_source(path=0, row="A", source="None")["model_id"], 771)
        self.assertEqual(tools.set_output_destination(path=0, row="A", dest="None")["model_id"], 789)

    def test_set_input_source_rejects_output_model(self):
        tools, sess = make_tools()
        res = tools.set_input_source(path=0, row="A", source="Path 2A")  # an output
        self.assertFalse(res["ok"])
        self.assertIn("input", res["error"].lower())
        self.assertIsNone(sess.find_call("set_model"))

    def test_set_io_bad_row(self):
        tools, _ = make_tools()
        res = tools.set_input_source(path=0, row="C", source="Instrument 2")
        self.assertFalse(res["ok"])
        self.assertIn("row", res["error"].lower())


class TestAddParallelPath(unittest.TestCase):
    def _buffer_with_io(self):
        # Path 0: input A = 774, signal at pos 1, output A = 783; Row B empty.
        blks = [_blk(774), _blk(628), _blk(783)]
        bmap = [-1] * 28
        bmap[0], bmap[1], bmap[13] = 0, 1, 2
        flow0 = {"blks": blks, "bmap": bmap}
        flow1 = {"blks": [], "bmap": []}
        return {"sfg_": {"flow": [flow0, flow1]}, "snps": []}

    def test_mirrors_row_a_io_to_row_b(self):
        sess = FakeSession(edit_buffer=self._buffer_with_io())
        tools, sess = make_tools(session=sess)
        res = tools.add_parallel_path(path=0)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["verified"])
        self.assertEqual(res["input_source"], 774)
        self.assertEqual(res["output_dest"], 783)
        self.assertEqual(res["input_source_name"], "Instrument 2")
        # Input B (pos 14) and Output B (pos 27) were written to mirror Row A.
        sets = [c for c in sess.calls if c[0] == "set_model"]
        positions = {c[1][1]: c[1][2] for c in sets}
        self.assertEqual(positions[14], 774)
        self.assertEqual(positions[27], 783)

    def test_idempotent_when_already_parallel(self):
        sess = FakeSession(edit_buffer=edit_buffer_summed_parallel())
        tools, sess = make_tools(session=sess)
        res = tools.add_parallel_path(path=0)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["already_parallel"])
        self.assertIsNone(sess.find_call("set_model"))  # no writes

    def test_override_input_and_output(self):
        sess = FakeSession(edit_buffer=self._buffer_with_io())
        tools, sess = make_tools(session=sess)
        res = tools.add_parallel_path(path=0, input_source="None", output_dest="Path 2A")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["input_source"], 771)  # input None
        self.assertEqual(res["output_dest"], 779)  # Path 2A

    def test_rejects_unknown_mode(self):
        tools, _ = make_tools()
        res = tools.add_parallel_path(path=0, mode="split_join")
        self.assertFalse(res["ok"])
        self.assertIn("not supported", res["error"].lower())

    def test_requires_source_when_row_a_input_unreadable(self):
        # Row A has no input model at pos 0 -> must pass input_source.
        flow0 = {"blks": [_blk(628)], "bmap": [-1, 0] + [-1] * 26}
        buf = {"sfg_": {"flow": [flow0, {"blks": [], "bmap": []}]}, "snps": []}
        sess = FakeSession(edit_buffer=buf)
        tools, _ = make_tools(session=sess)
        res = tools.add_parallel_path(path=0)
        self.assertFalse(res["ok"])
        self.assertIn("input_source", res["error"])


class TestStatusErrorMapping(unittest.TestCase):
    def test_invalid_routing_status_is_explained(self):
        sess = FakeSession()

        def boom(*a, **k):
            raise HelixStatusError("/SplitDestinationSet", 1, (-4, 1))

        sess.set_split_destination = boom
        tools, _ = make_tools(session=sess)
        res = tools.set_split(path=0, position=5, linked_path=1, linked_position=5)
        self.assertFalse(res["ok"])
        self.assertIn("invalid routing", res["error"].lower())
        self.assertIn("add_parallel_path", res["error"])
        self.assertEqual(res["raw_status"], [-4, 1])


class TestSnapshotColor(unittest.TestCase):
    def test_color_by_name(self):
        tools, sess = make_tools()
        res = tools.set_snapshot_color(index=0, color="Red")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["color"], 2)  # Red -> index 2
        name, args, kwargs = sess.find_call("set_snapshot_color")
        self.assertEqual(args, (0, 2))

    def test_color_by_name_case_insensitive(self):
        tools, _ = make_tools()
        self.assertEqual(tools.set_snapshot_color(index=0, color="blue")["color"], 8)

    def test_color_by_index(self):
        tools, _ = make_tools()
        self.assertEqual(tools.set_snapshot_color(index=0, color=5)["color"], 5)
        self.assertEqual(tools.set_snapshot_color(index=0, color="5")["color"], 5)

    def test_unknown_color_rejected(self):
        tools, sess = make_tools()
        res = tools.set_snapshot_color(index=0, color="Chartreuse")
        self.assertFalse(res["ok"])
        self.assertIn("color", res["error"].lower())
        self.assertIsNone(sess.find_call("set_snapshot_color"))


class TestSnapshotsAndPresets(unittest.TestCase):
    def test_list_snapshots(self):
        tools, _ = make_tools()
        res = tools.list_snapshots()
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["snapshots"]), 2)
        self.assertEqual(res["snapshots"][0]["name"], "Verse")

    def test_save_preset_gated_without_confirm(self):
        tools, sess = make_tools()
        res = tools.save_preset(preset=77)
        self.assertFalse(res["ok"])
        self.assertTrue(res["requires_confirmation"])
        self.assertIsNone(sess.find_call("save_preset_with_cid"))

    def test_save_preset_with_confirm(self):
        tools, sess = make_tools()
        res = tools.save_preset(preset=77, confirm=True)
        self.assertTrue(res["ok"], res)
        name, args, kwargs = sess.find_call("save_preset_with_cid")
        self.assertEqual(args[0], 77)

    def test_save_preset_defaults_to_active(self):
        tools, sess = make_tools()
        res = tools.save_preset(confirm=True)
        self.assertTrue(res["ok"], res)
        name, args, kwargs = sess.find_call("save_preset_with_cid")
        self.assertEqual(args[0], 490)  # active preset cid

    def test_save_preset_verifies_persistence(self):
        sess = FakeSession(edited=True, save_succeeds=True)
        tools, sess = make_tools(session=sess)
        res = tools.save_preset(preset=77, confirm=True)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["verified"])
        self.assertFalse(res["edited_after"])
        # The tool must request confirmation (wait_clean=True), not fire-and-forget.
        name, args, kwargs = sess.find_call("save_preset_with_cid")
        self.assertTrue(kwargs["wait_clean"])
        self.assertFalse(sess.is_preset_edited())  # flag cleared

    def test_save_preset_reports_unconfirmed(self):
        sess = FakeSession(edited=True, save_succeeds=False)
        tools, _ = make_tools(session=sess)
        res = tools.save_preset(preset=77, confirm=True)
        self.assertFalse(res["ok"])
        self.assertFalse(res["verified"])
        self.assertEqual(res["reason"], "no-ack")
        self.assertIn("not confirmed", res["error"].lower())

    def test_save_outcome_unconfirmed_envelope(self):
        meta = {"content_id": 1}
        res = HelixTools._interpret_save_outcome(
            {"saved": False, "reason": "edit-buffer-unavailable", "detail": "x"}, meta
        )
        self.assertFalse(res["ok"])
        self.assertFalse(res["verified"])
        self.assertEqual(res["reason"], "edit-buffer-unavailable")
        self.assertIn("not confirmed", res["error"].lower())

    def test_get_current_patch_summary(self):
        tools, _ = make_tools()
        res = tools.get_current_patch()
        self.assertTrue(res["ok"])
        path0 = res["paths"][0]
        block = next(b for b in path0["blocks"] if b["model"] == "2204 Mod")
        self.assertEqual(block["role"], "block")
        self.assertEqual(block["row"], "A")
        # Drive raw 0.33 -> display ~3.3
        drive = next(p for p in block["params"] if p["name"] == "Drive")
        self.assertAlmostEqual(drive["value"], 3.3, places=1)

    def test_get_current_patch_routing(self):
        tools, _ = make_tools()
        res = tools.get_current_patch()
        routing = res["paths"][0]["routing"]
        self.assertEqual(routing["topology"], "series")
        self.assertEqual(routing["rows_in_use"], ["A"])
        self.assertEqual(routing["splits"], [])
        self.assertIn("row A", routing["summary"])

    def test_get_current_patch_detects_summed_parallel(self):
        sess = FakeSession(edit_buffer=edit_buffer_summed_parallel())
        tools, _ = make_tools(session=sess)
        res = tools.get_current_patch()
        routing = res["paths"][0]["routing"]
        self.assertEqual(routing["topology"], "parallel (summed via shared I/O)")
        self.assertTrue(routing["summed_parallel"])
        self.assertEqual(set(routing["rows_in_use"]), {"A", "B"})
        self.assertIn("parallel and sum", routing["summary"])
        self.assertIn("mirrored input", routing["summary"])


class TestSetlistDiscovery(unittest.TestCase):
    def test_list_setlists_marks_active(self):
        tools, _ = make_tools()
        res = tools.list_setlists()
        self.assertTrue(res["ok"])
        names = {s["name"]: s for s in res["setlists"]}
        self.assertIn("Git&Bass", names)
        self.assertTrue(names["Git&Bass"]["active"])
        self.assertFalse(names["Monstera Blue"]["active"])

    def test_browse_setlist_attaches_addresses(self):
        tools, _ = make_tools()
        res = tools.browse_setlist()  # active setlist (Git&Bass)
        self.assertTrue(res["ok"])
        self.assertEqual(res["setlist"], "Git&Bass")
        by_addr = {p["address"]: p for p in res["presets"]}
        self.assertEqual(by_addr["1A"]["name"], "FaceToFace")
        self.assertEqual(by_addr["3A"]["name"], "Again")
        self.assertEqual(by_addr["3A"]["position"], 8)
        # Active preset (posi 11 = 3D) flagged.
        self.assertTrue(by_addr["3D"]["active"])

    def test_browse_setlist_by_name(self):
        tools, _ = make_tools()
        res = tools.browse_setlist(setlist="Monstera Blue")
        self.assertTrue(res["ok"])
        self.assertEqual(res["setlist"], "Monstera Blue")

    def test_load_preset_by_address(self):
        tools, sess = make_tools()
        res = tools.load_preset("3A")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["address"], "3A")
        self.assertEqual(res["name"], "Again")
        name, args, kwargs = sess.find_call("load_preset_with_cid")
        self.assertEqual(args[0], 487)  # cid for posi 8 (479 + 8)

    def test_load_preset_by_name(self):
        tools, sess = make_tools()
        res = tools.load_preset("Come as you are")
        self.assertTrue(res["ok"], res)
        name, args, kwargs = sess.find_call("load_preset_with_cid")
        self.assertEqual(args[0], 479 + 7)

    def test_load_preset_by_cid(self):
        tools, sess = make_tools()
        res = tools.load_preset(495)
        self.assertTrue(res["ok"], res)
        name, args, kwargs = sess.find_call("load_preset_with_cid")
        self.assertEqual(args[0], 495)

    def test_load_preset_blocks_when_dirty(self):
        sess = FakeSession(edited=True)
        tools, sess = make_tools(session=sess)
        res = tools.load_preset(495)
        self.assertFalse(res["ok"])
        self.assertTrue(res["requires_force"])
        self.assertIsNone(sess.find_call("load_preset_with_cid"))  # never loaded

    def test_load_preset_force_discards_and_loads(self):
        sess = FakeSession(edited=True)
        tools, sess = make_tools(session=sess)
        res = tools.load_preset(495, force=True)
        self.assertTrue(res["ok"], res)
        name, args, kwargs = sess.find_call("load_preset_with_cid")
        self.assertEqual(args[0], 495)

    def test_load_preset_save_first_saves_then_loads(self):
        sess = FakeSession(edited=True, save_succeeds=True)
        tools, sess = make_tools(session=sess)
        res = tools.load_preset(495, save_first=True)
        self.assertTrue(res["ok"], res)
        self.assertIsNotNone(sess.find_call("save_preset_with_cid"))
        self.assertIsNotNone(sess.find_call("load_preset_with_cid"))

    def test_load_preset_save_first_aborts_if_save_unconfirmed(self):
        sess = FakeSession(edited=True, save_succeeds=False)
        tools, sess = make_tools(session=sess)
        res = tools.load_preset(495, save_first=True)
        self.assertFalse(res["ok"])
        self.assertIn("failed", res["error"].lower())
        self.assertIsNone(sess.find_call("load_preset_with_cid"))  # not loaded

    def test_load_preset_bad_address(self):
        tools, _ = make_tools()
        res = tools.load_preset("9D")  # position 35, not present
        self.assertFalse(res["ok"])
        self.assertIn("9D", res["error"])

    def test_load_preset_ambiguous_name(self):
        tools, _ = make_tools()
        res = tools.load_preset("a")  # substring matches many
        self.assertFalse(res["ok"])
        self.assertIn("ambiguous", res["error"].lower())

    def test_get_status_includes_address(self):
        tools, _ = make_tools()
        res = tools.get_status()
        self.assertTrue(res["ok"])
        self.assertEqual(res["active_preset"]["address"], "3D")
        self.assertEqual(res["active_preset"]["setlist"], "Git&Bass")
        self.assertEqual(res["active_preset"]["name"], "Last Resort")


class TestNotConnected(unittest.TestCase):
    def test_device_op_without_host(self):
        cat = ModelCatalog.load()
        conn = ConnectionManager(host=None)  # no host, no factory
        tools = HelixTools(cat, conn)
        res = tools.get_status()
        self.assertFalse(res["ok"])
        self.assertTrue(res.get("not_connected"))

    def test_catalog_tools_work_without_device(self):
        cat = ModelCatalog.load()
        tools = HelixTools(cat, ConnectionManager(host=None))
        self.assertGreaterEqual(tools.search_models("delay")["count"], 1)


class TestBatch(unittest.TestCase):
    def test_apply_actions_runs_in_order(self):
        tools, sess = make_tools()
        actions = [
            {"op": "set_block_model", "path": 0, "block": 2, "model": "2204 Mod"},
            {"op": "set_param", "path": 0, "block": 1, "param": "Drive", "value": 8},
        ]
        res = tools.apply_actions(actions)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["completed"], 2)

    def test_apply_actions_stops_on_failure(self):
        tools, _ = make_tools()
        actions = [
            {"op": "set_block_model", "path": 0, "block": 2, "model": "NoSuchModel"},
            {"op": "set_param", "path": 0, "block": 1, "param": "Drive", "value": 8},
        ]
        res = tools.apply_actions(actions)
        self.assertFalse(res["ok"])
        self.assertEqual(res["completed"], 0)

    def test_apply_actions_rejects_unknown_op(self):
        tools, _ = make_tools()
        res = tools.apply_actions([{"op": "save_preset", "content_id": 1}])
        self.assertFalse(res["ok"])
        self.assertIn("unsupported", res["error"].lower())

    def test_apply_actions_bad_kwargs_dont_raise(self):
        tools, _ = make_tools()
        # An extra/typo'd field must come back as a structured error, not an
        # unhandled TypeError escaping the tool call.
        res = tools.apply_actions(
            [{"op": "set_param", "path": 0, "block": 1, "param": "Drive", "value": 5, "bogus": 1}]
        )
        self.assertFalse(res["ok"])
        self.assertEqual(res["completed"], 0)
        self.assertIn("set_param", res["error"])

    def test_apply_actions_supports_snapshot_control(self):
        tools, sess = make_tools()
        res = tools.apply_actions(
            [{"op": "enable_snapshot_control", "path": 0, "block": 1, "param": "Drive", "snapshot_index": 2}]
        )
        self.assertTrue(res["ok"], res)
        name, args, kwargs = sess.find_call("set_param_snapshot_control")
        self.assertEqual(args[:5], (0, 1, 1, 0.33, 2))


class TestGlobals(unittest.TestCase):
    def test_set_tempo_defaults_to_global_scope(self):
        tools, sess = make_tools()
        res = tools.set_tempo(bpm=128)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["scope"], "global")
        self.assertEqual(res["bpm"], 128.0)
        call = sess.find_call("set_property")
        self.assertIsNotNone(call)
        self.assertEqual(call[1][0], "global.tempo.bpm")
        self.assertEqual(call[1][1], 128.0)

    def test_set_tempo_preset_scope_targets_preset_property(self):
        tools, sess = make_tools()
        res = tools.set_tempo(bpm=90, scope="preset")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["scope"], "preset")
        call = sess.find_call("set_property")
        self.assertEqual(call[1][0], "preset.tempo.bpm")

    def test_set_tempo_scope_is_case_insensitive(self):
        tools, sess = make_tools()
        res = tools.set_tempo(bpm=100, scope="Preset")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["scope"], "preset")
        self.assertEqual(sess.find_call("set_property")[1][0], "preset.tempo.bpm")

    def test_set_tempo_rejects_unknown_scope_without_device_call(self):
        tools, sess = make_tools()
        res = tools.set_tempo(bpm=120, scope="song")
        self.assertFalse(res["ok"])
        self.assertIn("scope", res["error"])
        self.assertIsNone(sess.find_call("set_property"))

    def test_set_tempo_is_batchable_with_scope(self):
        tools, sess = make_tools()
        res = tools.apply_actions([{"op": "set_tempo", "bpm": 140, "scope": "preset"}])
        self.assertTrue(res["ok"], res)
        self.assertEqual(sess.find_call("set_property")[1][0], "preset.tempo.bpm")


class TestGetModelFlags(unittest.TestCase):
    def test_get_model_default_omits_raw(self):
        tools, _ = make_tools()
        m = tools.get_model("2204 Mod")
        self.assertNotIn("raw_min", m["params"][0])

    def test_get_model_raw_flag(self):
        tools, _ = make_tools()
        m = tools.get_model("2204 Mod", raw=True, descriptions=False)
        self.assertIn("raw_min", m["params"][0])
        self.assertNotIn("description", m["params"][0])


class TestDspUsage(unittest.TestCase):
    def test_get_dsp_usage_sums_blocks(self):
        tools, _ = make_tools()  # default buffer has a 2204 Mod (dsp 11.2) at path0 pos1
        res = tools.get_dsp_usage()
        self.assertTrue(res["ok"], res)
        self.assertAlmostEqual(res["total_estimate"], 11.2)
        self.assertTrue(any(b["model"] == "2204 Mod" for b in res["heaviest_blocks"]))

    def test_current_patch_reports_dsp(self):
        tools, _ = make_tools()
        res = tools.get_current_patch()
        self.assertIn("dsp_estimate_total", res)


class TestToneTools(unittest.TestCase):
    def test_tone_recipe_query_and_pairings(self):
        tools, _ = make_tools()
        res = tools.tone_recipe("metal")
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(res["count"], 1)
        self.assertTrue(res["chain_conventions"])
        # Amp steps get cab pairings attached.
        has_cabs = any(
            "recommended_cabs" in step
            for rec in res["recipes"]
            for step in rec["chain"]
        )
        self.assertTrue(has_cabs)

    def test_tone_recipe_unknown_lists_available(self):
        tools, _ = make_tools()
        res = tools.tone_recipe("no-such-genre")
        self.assertEqual(res["count"], 0)
        self.assertIn("available", res)

    def test_tone_adjust(self):
        tools, _ = make_tools()
        self.assertEqual(tools.tone_adjust("brighter")["goal"], "brighter")
        bad = tools.tone_adjust("zorp")
        self.assertFalse(bad["ok"])
        self.assertIn("available_goals", bad)


class TestCheckpoints(unittest.TestCase):
    def test_checkpoint_capture_and_list(self):
        tools, sess = make_tools()
        res = tools.checkpoint("before tweak")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["label"], "before tweak")
        self.assertIn("get_edit_buffer_blob", sess.call_names())
        listed = tools.list_checkpoints()
        self.assertEqual(listed["count"], 1)
        self.assertEqual(listed["checkpoints"][0]["label"], "before tweak")

    def test_restore_requires_confirm(self):
        tools, _ = make_tools()
        tools.checkpoint("a")
        gated = tools.restore()
        self.assertFalse(gated["ok"])
        self.assertTrue(gated["requires_confirmation"])

    def test_restore_roundtrips_and_verifies(self):
        import importlib.util

        if importlib.util.find_spec("msgpack") is None:
            self.skipTest("msgpack not installed")
        tools, sess = make_tools()
        tools.checkpoint("orig")
        # simulate live edits after the checkpoint: change the block's model id.
        sess._edit_buffer["sfg_"]["flow"][0]["blks"][0]["mdls"][0]["id__"] = 999
        res = tools.restore(confirm=True)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["verified"], res)
        self.assertIn("restore_signal_chain", sess.call_names())
        # buffer reverted to the checkpoint's 2204 Mod (628), not the edited 999.
        self.assertEqual(sess._edit_buffer["sfg_"]["flow"][0]["blks"][0]["mdls"][0]["id__"], 628)

    def test_restore_by_label(self):
        import importlib.util

        if importlib.util.find_spec("msgpack") is None:
            self.skipTest("msgpack not installed")
        tools, sess = make_tools()
        tools.checkpoint("one")  # 2204 Mod (628)
        sess._edit_buffer["sfg_"]["flow"][0]["blks"][0]["mdls"][0]["id__"] = 111
        tools.checkpoint("two")
        sess._edit_buffer["sfg_"]["flow"][0]["blks"][0]["mdls"][0]["id__"] = 222
        res = tools.restore(label="one", confirm=True)
        self.assertTrue(res["ok"], res)
        self.assertEqual(sess._edit_buffer["sfg_"]["flow"][0]["blks"][0]["mdls"][0]["id__"], 628)

    def test_restore_without_checkpoints(self):
        tools, _ = make_tools()
        res = tools.restore(confirm=True)
        self.assertFalse(res["ok"])

    def test_load_preset_clears_checkpoints(self):
        tools, _ = make_tools()
        tools.checkpoint("x")
        tools.load_preset("Insomnia", force=True)
        self.assertEqual(tools.list_checkpoints()["count"], 0)


class _FakeWithBlankSlot(FakeSession):
    def get_container_contents(self, cid):
        items = list(super().get_container_contents(cid))
        if int(cid) == 477:
            items.append({"posi": 12, "cid_": 491, "rcid": 490, "name": "New Preset"})
        return items


class TestSaveAs(unittest.TestCase):
    def test_refuses_to_overwrite_nonblank_without_overwrite(self):
        tools, _ = make_tools()
        res = tools.save_preset_as(target="Insomnia", confirm=True)
        self.assertFalse(res["ok"])
        self.assertTrue(res["requires_overwrite"])

    def test_requires_confirmation(self):
        tools, _ = make_tools()
        res = tools.save_preset_as(target="Insomnia", overwrite=True)
        self.assertFalse(res["ok"])
        self.assertTrue(res["requires_confirmation"])

    def test_save_as_to_other_slot_keeps_active_dirty(self):
        sess = FakeSession(edited=True)
        tools, _ = make_tools(sess)
        res = tools.save_preset_as(target="Insomnia", name="My Tone", overwrite=True, confirm=True)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["saved_as"])
        self.assertTrue(res["active_preset_still_edited"])
        self.assertEqual(res["name"], "My Tone")
        # Saved to a non-active slot: edited flag preserved, clear_edited False.
        save_call = sess.find_call("save_preset_with_cid")
        self.assertFalse(save_call[2]["clear_edited"])
        self.assertTrue(sess._edited)
        self.assertIsNotNone(sess.find_call("rename_content"))

    def test_save_as_over_active_slot_clears_edited(self):
        sess = FakeSession(edited=True)
        tools, _ = make_tools(sess)
        # "Last Resort" is the active preset in the fake.
        res = tools.save_preset_as(target="Last Resort", overwrite=True, confirm=True)
        self.assertTrue(res["ok"], res)
        save_call = sess.find_call("save_preset_with_cid")
        self.assertTrue(save_call[2]["clear_edited"])
        self.assertFalse(sess._edited)

    def test_auto_picks_first_blank_slot(self):
        sess = _FakeWithBlankSlot()
        tools, _ = make_tools(sess)
        res = tools.save_preset_as(target=None, name="Fresh", confirm=True)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["content_id"], 491)
        self.assertTrue(res["saved_as"])

    def test_no_blank_slot_reports_clearly(self):
        tools, _ = make_tools()  # default fake has no blank slots
        res = tools.save_preset_as(target=None, confirm=True)
        self.assertFalse(res["ok"])
        self.assertIn("empty", res["error"].lower())


class TestServerWiring(unittest.TestCase):
    """Guards the trimmed-description / help-resource setup in server.py."""

    def _tool_names(self):
        import asyncio

        from helix_mcp.server import build_server

        tools, _ = make_tools()
        tool_list = asyncio.run(build_server(tools).list_tools())
        return tool_list

    def test_help_keys_are_real_tools(self):
        from helix_mcp.server import TOOL_HELP

        names = {t.name for t in self._tool_names()}
        unknown = set(TOOL_HELP) - names
        self.assertEqual(unknown, set(), f"TOOL_HELP keys with no matching tool: {unknown}")
        for key, text in TOOL_HELP.items():
            self.assertTrue(text.strip(), f"empty help text for {key}")

    def test_every_tool_has_a_description(self):
        for t in self._tool_names():
            self.assertTrue((t.description or "").strip(), f"{t.name} has no description")


class TestConnectionLoss(unittest.TestCase):
    """Hard socket errors must return a structured result and drop the session."""

    def test_oserror_in_read_path_reports_connection_lost(self):
        class DyingSession(FakeSession):
            def get_edit_buffer_state(self):
                raise ConnectionResetError("socket died")

        tools, _ = make_tools(DyingSession())
        tools.conn.get_session()  # establish the cached session
        self.assertTrue(tools.conn.is_connected)
        res = tools.get_current_patch()
        self.assertFalse(res["ok"])
        self.assertTrue(res.get("connection_lost"), res)
        self.assertTrue(res.get("not_connected"), res)
        # The dead session was dropped so the next call reconnects lazily.
        self.assertFalse(tools.conn.is_connected)

    def test_oserror_in_run_path_reports_connection_lost(self):
        class DyingSession(FakeSession):
            def set_block_enable(self, *args, **kwargs):
                raise BrokenPipeError("gone")

        tools, _ = make_tools(DyingSession())
        res = tools.set_block_enable(0, 1, True)
        self.assertFalse(res["ok"])
        self.assertTrue(res.get("connection_lost"), res)
        self.assertFalse(tools.conn.is_connected)


class TestCheckpointPresetGuard(unittest.TestCase):
    def _switching_session(self):
        class SwitchingSession(FakeSession):
            active_cid = 490

            def get_active_preset_content_id(self):
                return self.active_cid

        return SwitchingSession()

    def test_restore_refuses_when_active_preset_changed(self):
        import importlib.util

        if importlib.util.find_spec("msgpack") is None:
            self.skipTest("msgpack not installed")
        sess = self._switching_session()
        tools, _ = make_tools(sess)
        tools.checkpoint("orig")
        sess.active_cid = 999  # preset switched on the hardware, unseen by the MCP
        res = tools.restore(confirm=True)
        self.assertFalse(res["ok"])
        self.assertTrue(res.get("preset_mismatch"), res)
        self.assertEqual(res["checkpoint_cid"], 490)
        self.assertEqual(res["active_cid"], 999)
        # force=true overrides the guard.
        res2 = tools.restore(confirm=True, force=True)
        self.assertTrue(res2["ok"], res2)

    def test_restore_allows_same_preset(self):
        import importlib.util

        if importlib.util.find_spec("msgpack") is None:
            self.skipTest("msgpack not installed")
        tools, _ = make_tools()
        tools.checkpoint("orig")
        res = tools.restore(confirm=True)
        self.assertTrue(res["ok"], res)

    def test_checkpoint_cap_evicts_oldest(self):
        tools, _ = make_tools()
        for i in range(HelixTools.MAX_CHECKPOINTS):
            self.assertTrue(tools.checkpoint(f"c{i}")["ok"])
        res = tools.checkpoint("newest")
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["checkpoint_count"], HelixTools.MAX_CHECKPOINTS)
        self.assertEqual(res["evicted_oldest"], "c0")
        labels = [c["label"] for c in tools.list_checkpoints()["checkpoints"]]
        self.assertNotIn("c0", labels)
        self.assertIn("newest", labels)


class TestResolutionEdgeCases(unittest.TestCase):
    def test_browse_setlist_unknown_int_errors(self):
        tools, _ = make_tools()
        res = tools.browse_setlist(setlist=99999)  # neither a cid nor an index
        self.assertFalse(res["ok"])
        self.assertIn("No setlist matches", res["error"])

    def test_get_current_patch_max_params_zero_hides_params(self):
        tools, _ = make_tools()
        res = tools.get_current_patch(max_params=0)
        self.assertTrue(res["ok"], res)
        for path in res["paths"]:
            for block in path["blocks"]:
                self.assertNotIn("params", block)

    def test_save_as_gate_names_current_slot_contents(self):
        tools, _ = make_tools(_FakeWithBlankSlot())
        res = tools.save_preset_as()  # auto-pick, no confirm
        self.assertFalse(res["ok"])
        self.assertTrue(res["requires_confirmation"])
        self.assertTrue(res.get("auto_picked"), res)
        self.assertIn("auto-picked slot", res["error"])
        self.assertIn("New Preset", res["error"])


if __name__ == "__main__":
    unittest.main()
