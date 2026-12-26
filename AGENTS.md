# Development boundaries
Work only within this repository and synthetic test directories. Do not open real generation, automatic billing, public listeners, credential handling, or live provider calls without a separately approved design and implementation. Preserve user workspace data; do not publish it. Use tests before changes, and label plans versus actual renders truthfully.

## Agent interface
For an existing Studio service, use the bounded JSON client `studio-agent.cmd capabilities` (or `python src/studio_agent.py capabilities`). See [Codex CLI integration](docs/CODEX-CLI.md) for device access, dry runs, write confirmation, and workflow exports. Do not launch a cloud render through this planning interface.
