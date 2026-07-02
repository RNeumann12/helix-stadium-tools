# Development and Verification

This project has three offline verification surfaces:

- the core Python protocol library in `helix/`;
- the MCP server in `mcp/`; and
- the native mobile app in `mobile/`.

Live-device testing is still required for protocol changes that touch unverified
hardware behavior, but the commands below should pass without a Helix Stadium.

## Python and MCP Setup

From the repository root:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -r requirements-dev.txt
python -m pip install -e ./mcp
```

Run the core library tests:

```bash
python -m unittest discover -s tests
```

Run the MCP tests:

```bash
python -m unittest discover -s mcp/tests -t mcp
```

Run the Python quality checks used by CI:

```bash
python -m ruff check
python -m pyright
```

## Mobile Setup

CI uses Node 22. If you use `nvm`, the mobile app includes `mobile/.nvmrc`:

```bash
cd mobile
nvm use
npm ci
```

Run the mobile checks:

```bash
npm run lint
npm run typecheck
npm test
```

## Suggested Local Checklist

For a broad offline check before a PR:

```bash
python -m ruff check
python -m pyright
python -m unittest discover -s tests
python -m unittest discover -s mcp/tests -t mcp

cd mobile
npm run lint
npm run typecheck
npm test
```

## Generated Catalog Data

The current MCP catalog still parses the generated Markdown knowledge files for
authoritative model and parameter IDs. To export that parsed catalog as
deterministic structured JSON:

```bash
python scripts/generate_canonical_catalog.py
```

By default this writes `generated/helix-catalog/catalog.json`. This is the
incremental path toward making structured catalog data the source of truth for
MCP, mobile, and generated Markdown.

## When Hardware Is Needed

Use a spare preset or setlist slot for live-device verification. Record:

- firmware version;
- editor app version if captures are involved;
- whether the test used a spare preset/setlist slot;
- exact commands or UI actions;
- whether behavior was read-back verified.

Do not ship public wrappers for unverified protocol routes. Keep them in scripts
or RFC notes until the success and failure modes are understood.
