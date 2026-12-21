# Environments and remote hosts

## Configure environments

Configuration is optional. Installed providers contribute the owning account's
`~/.codex` and `~/.claude` defaults even when their daemons are stopped. A provider
that is neither installed nor declared contributes no row or missing-provider
warning. Discovery never starts daemons; explicit native TUI entry may start
one according to the provider's configuration.

To label a default or add a prepared home, create
`~/.config/rofi-agent-plus/direct.toml` (or use `XDG_CONFIG_HOME`):

```toml
schema_version = 1

[[environments]]
provider = "codex"
home = "~/.codex"
label = "Default"

[[environments]]
provider = "codex"
home = "~/.codex-work"
label = "Work"
```

Extra Codex homes must already have a readable `config.toml`; extra Claude
configuration directories must already be usable. These rows identify native
homes, rather than Codex `--profile` overlays sharing the same home. Declare
remote homes on their owning host. See the [full example](../../examples/direct.toml).

Agent Plus starts both providers with their plain `agents` command. Native
Codex and Claude settings remain provider-owned; Agent Plus does not add
per-window animation settings or CLI overrides.

For compatibility during rollout, an existing `[desktop] motion` entry is
accepted only with the historical string values `inherit`, `normal` or
`reduced`, then ignored. Invalid or non-string values still make the
configuration invalid. Do not add this retired setting to new configurations.

For Claude's native default home, Agent Plus clears `CLAUDE_CONFIG_DIR` so
Claude uses `$HOME/.claude.json` for workspace trust and user MCP settings.
Setting the variable even to `$HOME/.claude` selects a different global config,
`$HOME/.claude/.claude.json`. Custom Claude homes retain an explicit
`CLAUDE_CONFIG_DIR`. Probes and native entry use the same environment policy;
it follows the child's absolute `HOME`, with explicit selection when that
default cannot be established.

## Remote prerequisites

Install/configure SSH Plus and expose its public Host Mesh command on the
launching desktop's PATH. Install the Agent Plus headless helper on each
participating remote host's noninteractive PATH. Declare additional native homes
on their owning host. Each remote TUI runs on its daemon's host.

Logical host catalogs are endpoint-specific and directional. Cached discovery
or a retained window never grants a new route. Agent Plus uses Host Mesh for
entry routing, independently of Observer/Tmux state delivery.

Optional **Open via Mosh** requires `mosh` on the desktop and `mosh-server`,
a POSIX `sh` and the same host helper on the remote PATH. Use a UTF-8 locale.
Mosh authenticates over SSH, then needs direct UDP access to the selected
server. A working SSH tunnel or jump host alone is insufficient. Try
`mosh HOST` with the same SSH alias to check the network path. No Agent Plus
configuration change is needed. If Mosh is unavailable, normal SSH still works.

[Architecture](../reference/architecture.md) defines environment and window identity;
[managed operations](../maintenance/operations.md) describes the owner's separately
pinned installation. A config/example edit does not change deployed pins.
