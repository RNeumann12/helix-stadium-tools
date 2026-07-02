# Living Design Doc: Project Improvements

Status: **living draft**  
Last reviewed: 2026-06-26  
Owner: maintainers and contributors touching architecture, protocol, MCP, or mobile work

This document is the design-level companion to the tactical backlog in
[`IMPROVEMENTS.md`](../IMPROVEMENTS.md). Keep `IMPROVEMENTS.md` focused on concrete
tasks and device-verification notes. Keep this file focused on the shape of the
system: boundaries, sequencing, trade-offs, and the criteria for saying an
improvement is actually done.

## Purpose

Helix Stadium tooling now contains four related products:

- `helix/`: the Python protocol library for ZMTP + OSC device control.
- `mcp/helix_mcp/`: an MCP server that exposes safe, LLM-friendly tools over the
  Python library plus the checked-in model catalog.
- `mobile/`: an Expo native app with its own TypeScript protocol client and UI.
- `scripts/` + `generated/`: protocol research, capture decoding, and data
  generation for model catalogs and app assets.

The project is already useful and unusually well documented for a reverse-
engineered device integration. The next stage should reduce drift, make the
developer loop reproducible, and split high-change code into clearer ownership
areas without destabilizing live-device behavior.

## Current Baseline

Local checks run on 2026-06-26 from `E:\Projekte\Helix_Stadium_MCP\helix-stadium-tools`:

| Command | Result | Notes |
| --- | --- | --- |
| `python -m unittest discover -s tests` | PASS, 293 tests | Core Python protocol/library tests are healthy. |
| `python -m unittest discover -s mcp\tests -t mcp` | FAIL, 148 pass / 4 skip / 2 errors | Tool wiring tests import `mcp.server.fastmcp`, but the active environment does not have the MCP SDK importable. |
| `npm test` in `mobile/` | FAIL before tests run | `tsx` cannot be resolved; `node_modules` is not installed in this checkout. Node observed as v24.13.0, while CI pins Node 22. |

Repository observations:

- CI currently runs root Python tests and mobile tests, but its Python path filter
  does not include `mcp/**`, and it does not install/test the MCP package.
- `mobile/App.tsx` is about 5,800 lines and owns connection state, library
  browsing, signal-flow editing, parameter editing, tuner/performance state, and
  a large style sheet.
- `helix/session.py` and `mobile/src/protocol/helixClient.ts` both implement
  substantial protocol behavior. This is expected for Python and native mobile
  runtimes, but it creates drift risk.
- The MCP layer has a good separation pattern: `server.py` is mostly an adapter,
  while `tools.py` is testable without the MCP SDK. `tools.py` has grown large,
  but the boundary itself is sound.
- The canonical model/parameter knowledge is split between generated structured
  JSON and generated Markdown. The MCP catalog currently parses Markdown because
  that is where the wire IDs and parameter IDs are available.

## Design Principles

1. **Device safety beats cleverness.** Destructive operations stay confirm-gated,
   live edit-buffer writes remain read-back verified, and known device/editor
   limits are treated as authoritative.
2. **Offline first where possible.** Catalog search, tone knowledge, conversion,
   fixture tests, and docs generation should not require hardware.
3. **One protocol truth, multiple runtime bindings.** Python and TypeScript can
   keep separate clients, but command names, status handling, constants, and
   capture fixtures should come from one documented source of truth.
4. **Small refactors around live behavior.** Protocol code is hard-won. Prefer
   extraction with characterization tests over broad rewrites.
5. **Generated data must be reproducible.** Generated artifacts need a manifest
   that records inputs, generator version, firmware/editor source where known,
   and validation status.
6. **LLM-facing tools need tight contracts.** MCP tools should return structured,
   predictable envelopes and hide protocol details unless those details are
   required for troubleshooting.

## Improvement Tracks

### Track A: Reproducible Verification

Problem: A contributor can run the core Python tests, but MCP and mobile checks
depend on setup steps that are easy to miss. CI also misses MCP changes.

Near-term design:

- Add `mcp/**` to the CI Python path filter.
- In CI, install both packages before MCP tests:
  `python -m pip install -e .[dev]` and `python -m pip install -e ./mcp`.
- Run `python -m unittest discover -s mcp/tests -t mcp` as a first-class CI step.
- Add a local verification doc or script that names the exact commands:
  core Python tests, MCP tests, mobile `npm ci`, mobile lint/typecheck/test.
- Add a Node version file for the mobile app (`.nvmrc` or equivalent) matching CI.

Acceptance criteria:

- A fresh checkout can run every offline test by following one documented setup path.
- CI fails on broken MCP tool wiring.
- Mobile test failures mean test or code failure, not missing dependencies.

### Track B: Protocol Contract and Drift Control

Problem: Python and TypeScript clients duplicate command shapes, status handling,
FourCC/msgpack helpers, model/routing constants, and parts of path-copy behavior.
Duplication is not inherently wrong, but untracked divergence is risky.

Near-term design:

- Create a protocol contract file, for example `protocol/commands.yaml`, that
  records verified command addresses, typetags, response addresses, status
  semantics, and live-verification notes.
- Generate or validate Python/TypeScript constants from that file for command
  addresses, routing model IDs, snapshot colors, well-known content IDs, and
  clearable/copyable positions.
- Move shared capture fixtures into a versioned `fixtures/protocol/` area with a
  manifest: firmware version, editor version, device model, command under test,
  and whether the capture is synthetic or live.
- Add golden tests that decode representative OSC/ZMTP/msgpack payloads in both
  Python and TypeScript.

Acceptance criteria:

- Adding or changing a verified command updates one contract and both runtimes
  are checked against it.
- Capture-derived behavior has a fixture or a documented "needs live device"
  exception.

### Track C: Mobile App Decomposition

Problem: `mobile/App.tsx` is too large to reason about safely. It mixes screen
composition, transport calls, domain state, derived selectors, user preferences,
and styling in one file.

Recommended boundary:

- `src/screens/FlowScreen.tsx`: signal-flow view and block actions.
- `src/screens/LibraryScreen.tsx`: setlists, presets, rename/copy/add/remove.
- `src/screens/PerformanceScreen.tsx`: snapshots, matrix state, performance UI.
- `src/screens/TunerScreen.tsx`: tuner settings and remote tuner controls.
- `src/state/helixStore.ts` or reducer modules: connection state, active preset,
  edit buffer, snapshots, preferences, and optimistic edit tracking.
- `src/services/helixService.ts`: UI-oriented facade over `HelixClient`, with
  dirty guards and user-facing errors.
- `src/styles/` or component-local style modules: move screen-specific styles
  next to their screens.

Sequence:

1. Extract pure selectors and mapping helpers from `App.tsx` with tests.
2. Extract one low-risk screen at a time, starting with tuner or library before
   signal flow.
3. Introduce a reducer/store only after enough state has moved that prop drilling
   becomes the main problem.
4. Keep the visual layout stable while extracting. Behavior-preserving commits
   should be easy to review.

Acceptance criteria:

- `App.tsx` becomes composition and providers, not product logic.
- Core flows have targeted tests around selectors, protocol facade behavior, and
  dirty/save guards.
- Mobile UI changes can be reviewed screen-by-screen.

### Track D: MCP Tool Architecture

Problem: `mcp/helix_mcp/tools.py` has become a large domain object. It is still
testable, but edits to unrelated tool families happen in the same file and the
batch operation allow-list has to know everything.

Recommended boundary:

- Keep `HelixTools` as the public facade consumed by `server.py`.
- Move internal implementations into focused modules:
  `catalog_tools.py`, `edit_tools.py`, `preset_tools.py`, `snapshot_tools.py`,
  `routing_tools.py`, `global_tools.py`, and `checkpoint_tools.py`.
- Keep common helpers in one place: result envelopes, status error translation,
  position validation, row/slot mapping, and model/category validation.
- Make `apply_actions` dispatch against an explicit registry so batchable tools
  declare their own batch eligibility.

Acceptance criteria:

- Public MCP tool names and responses remain stable.
- Unit tests continue to drive tools through fake sessions.
- A new tool can be added without editing an unrelated 1,000+ line file.

### Track E: Catalog and Generated Data Pipeline

Problem: The MCP catalog parses generated Markdown because it contains the wire
IDs and parameter IDs needed for device control. Mobile consumes large generated
JSON files. This works, but the source-of-truth relationship is inverted: docs
are acting as data.

Status: **started**. `scripts/generate_canonical_catalog.py` now exports the
current parsed MCP catalog into a schema-versioned, deterministic JSON payload.
The runtime still reads through `ModelCatalog`; switching consumers to the
structured catalog remains open.

Recommended design:

- Promote a structured generated artifact to canonical catalog data, for example
  `generated/helix-catalog/catalog.json`, containing model IDs, model keys,
  categories, parameter IDs, raw/display ranges, enum labels, defaults, DSP
  estimates, based-on metadata, and app grouping metadata.
- Generate Markdown knowledge files and mobile JSON from that canonical catalog.
- Add schema validation and cross-checks:
  every recipe model exists, every recipe parameter exists, every mobile model
  has a supported category/icon, every MCP parameter conversion has raw bounds.
- Add a generation manifest with input file hashes and generator versions.

Acceptance criteria:

- MCP no longer needs to parse Markdown for authoritative data.
- Regeneration is deterministic and produces a clear diff.
- Mobile and MCP cannot silently disagree about model IDs or parameter IDs.

### Track F: Hardware Research Workflow

Problem: Some important capabilities require live-device reverse engineering:
controller assignments, expression pedal/footswitch routing, true DSP meter,
Remote Access PIN flow, and Matrix Mixer write behavior.

Recommended workflow:

- Track each research question as an RFC or backlog item with:
  hypothesis, capture plan, spare-preset safety plan, expected command stream,
  observed command stream, result, and next probe.
- Store sanitized captures or decoded excerpts when legally and practically safe.
- Add "verified on firmware/editor" metadata to docs for live-tested behavior.
- Keep unverified routes out of public tools until behavior and failure modes are
  understood.

Acceptance criteria:

- A maintainer can reproduce a protocol claim from docs plus fixture/capture notes.
- "Needs device" items have exact probe steps, not just a vague TODO.

### Track G: User Safety and Observability

Problem: The project controls real hardware and stored presets. Safety is already
part of the MCP design, but it should become a cross-product contract.

Recommended design:

- Define a shared destructive-operation policy:
  load preset with dirty buffer, save preset, save as, overwrite, clear all,
  copy path over occupied target, restore checkpoint.
- Align MCP and mobile user-facing behavior around that policy.
- Add structured operation logs in development builds: command, target, status,
  verification result, and user-facing error.
- Keep protocol identifiers out of normal mobile copy, but expose a diagnostic
  panel or export for troubleshooting.

Acceptance criteria:

- Users cannot accidentally overwrite or discard edits through common flows.
- Failures report the recovery action: retry, inspect current patch, save first,
  force discard, choose another slot, or reconnect.

### Track H: Documentation and Onboarding

Problem: Documentation is strong but spread across user README, MCP README,
technical details, library API, mobile README, `AGENTS.md`, and the backlog. Some
guidance is stale or scope-specific.

Recommended design:

- Add a docs index that routes readers by goal: use the MCP server, develop the
  Python library, work on mobile, refresh generated data, research protocol.
  **Started: `docs/README.md` now routes readers by goal.**
- Refresh root `AGENTS.md` to reflect the current multi-package repo and CI
  commands, or point it to more specific agent docs. **Done for `AGENTS.md` and
  mirrored in `CLAUDE.md`.**
- Document the dependency setup needed for all offline checks.
- Keep protocol details in `docs/TECHNICAL_DETAILS.md`; keep user-facing install
  docs free of wire-level detail.

Acceptance criteria:

- A new contributor can identify the correct setup and test commands in under
  five minutes.
- Docs distinguish "verified", "estimated", "experimental", and "needs device".

## Priority Roadmap

### First 1-2 weeks

- Fix CI coverage for `mcp/**` and run MCP tests in CI. **Started: CI now
  watches `mcp/**`, installs `./mcp`, and runs the MCP unit suite.**
- Add a local verification guide or script. **Started:
  `docs/DEVELOPMENT.md` documents Python, MCP, and mobile checks.**
- Add mobile Node version pin and document `npm ci` as prerequisite. **Started:
  `mobile/.nvmrc` pins Node 22 and the mobile docs use `npm ci`.**
- Create the protocol contract skeleton with the commands already documented in
  `docs/TECHNICAL_DETAILS.md`. **Started: `protocol/commands.yaml` captures
  verified command shapes, constants, safety notes, and unresolved routes.**
- Start mobile extraction with pure helpers/selectors from `App.tsx`. **Started:
  `mobile/src/utils/editorModel.ts` owns row/slot mapping, parameter state keys,
  defaults, clamping, block ordering, and label-key helpers with focused tests.**

### Next 1-2 months

- Split `mcp/helix_mcp/tools.py` behind the existing `HelixTools` facade.
- Move mobile connection/session behavior behind a service facade.
- Create canonical structured catalog output and validate generated mobile/MCP
  data against it. **Started: `scripts/generate_canonical_catalog.py` exports a
  schema-versioned catalog payload with tests for ordering and JSON stability.**
- Add golden decode tests for shared protocol fixtures.
- Expand tone knowledge with guard tests already present. **Started:
  `tone_knowledge.json` now covers 17 recipes plus broader pairings and
  adjustment goals.**

### Later

- Controller, footswitch, and expression-pedal assignment tools after protocol
  verification.
- Real DSP meter if firmware exposes one.
- Remote Access PIN flow.
- Durable diagnostics export for mobile and MCP.
- Optional: code-generated Python/TypeScript protocol bindings once the contract
  file has stabilized.

## Open Decisions

| Decision | Options | Current Lean |
| --- | --- | --- |
| Mobile state management | React reducer, Zustand, Redux Toolkit | Start with reducers/selectors; adopt a store only when extraction shows the need. |
| Protocol contract format | YAML, JSON Schema, Python data module | YAML for readability plus generated validators. |
| Canonical catalog format | Single JSON, multiple category JSON files, SQLite | Single schema-versioned JSON first; split only if size becomes painful. |
| MCP package installation in CI | Install root + `./mcp`, or use `uv` workspace flow | Install both editables first because it matches current README. |
| Fixture policy | Check in pcaps, decoded JSON, or synthetic payloads | Prefer decoded/synthetic fixtures; keep live pcaps only when sanitized and necessary. |

## Living Doc Maintenance

Update this document when:

- A track is completed or intentionally abandoned.
- A new architecture boundary is introduced.
- A live-device finding changes a design assumption.
- CI or setup commands change.
- Generated data sources or schema versions change.

For every substantial improvement, record:

- What changed.
- Why this shape was chosen.
- How it was verified offline.
- Whether live-device verification is required or complete.
- Which docs/backlog entries were updated.
