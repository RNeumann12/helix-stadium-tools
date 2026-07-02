# Documentation Index

Start here when you are not sure which document owns a topic.

## Use the Project

- [Root README](../README.md): MCP server overview, install, client registration,
  tool list, safety notes, and project disclaimer.
- [MCP server README](../mcp/README.md): full MCP tool reference and calling
  conventions.
- [Agent integration guide](../mcp/AGENTS.md): concise guidance for AI agents
  that call the MCP tools.
- [Mobile README](../mobile/README.md): Expo app setup, native builds, and
  current mobile feature set.

## Develop and Verify

- [Development and verification](DEVELOPMENT.md): local setup and offline checks
  for Python, MCP, and mobile work.
- [Library API](LIBRARY_API.md): public Python `helix` API.
- [CLI reference](CLI_REFERENCE.md): command-line tooling in `scripts/`.
- [Improvement design](IMPROVEMENT_DESIGN.md): living architecture roadmap and
  sequencing.
- [Improvement backlog](../IMPROVEMENTS.md): tactical MCP/server feature backlog.

## Protocol Research

- [Technical details](TECHNICAL_DETAILS.md): observed ZMTP/OSC protocol behavior,
  command notes, content/preset flows, Matrix Mixer findings, and capture
  gotchas.
- [USB transport notes](USB_TRANSPORT_NOTES.md): USB probing notes.
- [Protocol contract](../protocol/commands.yaml): shared command-shape contract
  for verified OSC routes and status semantics.

## Generated Data

- `generated/helix-models/`: extracted model data used by scripts and mobile data
  generation.
- `generated/helix-gpt-knowledge/`: generated Markdown/PDF knowledge artifacts.
- `scripts/generate_canonical_catalog.py`: exports the current catalog into a
  schema-versioned structured JSON file.
