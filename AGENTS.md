# Repository Guidelines

## Project Structure

- `helix/`: importable Python protocol library for ZMTP + OSC device control.
- `mcp/helix_mcp/`: MCP server facade and LLM-facing tool logic.
- `mobile/`: Expo native mobile companion app.
- `scripts/`: capture decoders, protocol probes, data generators, and CLI tools.
- `generated/`: generated model/catalog/knowledge artifacts.
- `protocol/`: shared command contract for verified protocol routes.
- `docs/`: human documentation. Start at `docs/README.md`.

## Development Commands

Install Python and MCP dependencies:

```bash
python -m pip install -r requirements-dev.txt
python -m pip install -e ./mcp
```

Run offline Python checks:

```bash
python -m ruff check
python -m pyright
python -m unittest discover -s tests
python -m unittest discover -s mcp/tests -t mcp
```

Run mobile checks after installing dependencies:

```bash
cd mobile
npm ci
npm run lint
npm run typecheck
npm test
```

CI uses Node 22; `mobile/.nvmrc` is provided.

## Coding Guidance

- Keep protocol changes small and read-back verified where possible.
- Prefer structured parsers and generated/validated data over ad hoc string
  manipulation.
- Do not bypass DSP, model-count, routing, or save/load safety limits.
- Keep mobile UI copy focused on user actions and outcomes; avoid protocol jargon
  unless needed for diagnostics.
- Add focused tests for protocol decoding, state transforms, generated data, and
  user-visible behavior.
- For generated JSON, keep output deterministic and avoid reordering keys without
  a reason.

## Live Hardware Work

Live-device tests are opt-in. Use a spare preset or setlist slot and record:

- firmware version;
- editor app version if captures are involved;
- exact command/UI steps;
- whether the result was read-back verified.

Unverified protocol routes should stay in scripts, RFC notes, or backlog items
until success and failure modes are understood.

## Key References

- `docs/DEVELOPMENT.md`: setup and verification workflow.
- `docs/TECHNICAL_DETAILS.md`: observed protocol behavior.
- `protocol/commands.yaml`: shared command contract.
- `docs/IMPROVEMENT_DESIGN.md`: living improvement roadmap.
- `IMPROVEMENTS.md`: tactical MCP/server backlog.
