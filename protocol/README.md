# Protocol Contract

`commands.yaml` is the shared contract for verified Helix Stadium editor
protocol commands. It is intentionally small and human-readable for now.

Use it to keep the Python library, MCP server, mobile TypeScript client, and
protocol docs aligned on:

- OSC addresses and typetags;
- expected response addresses;
- status acknowledgement semantics;
- known command safety notes; and
- live verification status.

This file is not yet used to generate bindings. The first goal is to stop
command knowledge from drifting across `helix/session.py`,
`mobile/src/protocol/helixClient.ts`, and `docs/TECHNICAL_DETAILS.md`. Once the
contract has settled, add validators or generated constants around it.

When adding a command, include:

- where it was observed or verified;
- whether it mutates the live edit buffer or stored preset data;
- what proves success (`/status`, `/success`, read-back polling, or device push);
- whether it needs live-device confirmation before being exposed publicly.
