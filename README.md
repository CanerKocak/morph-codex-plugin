# morph-codex-plugin

Morph compaction plugin for Codex.

This repository provides a Codex plugin that:
- checks transcript size at the end of a turn and runs Morph compaction only after a threshold is crossed
- saves the resulting summary under `~/.codex/morph-compactions/`
- restores the cached summary when that same Codex session is resumed later

This plugin does not replace Codex's built-in `/compact`.

## Repository Layout

- `.agents/plugins/marketplace.json`: local marketplace manifest
- `plugins/morph-compaction/.codex-plugin/plugin.json`: plugin manifest
- `plugins/morph-compaction/hooks.json`: `Stop` and `SessionStart` hooks
- `plugins/morph-compaction/scripts/morph_compact.py`: Morph helper script
- `plugins/morph-compaction/skills/morph-compaction/SKILL.md`: plugin skill

## Requirements

- Codex with plugin support
- `python3`
- a valid `MORPH_API_KEY`

Optional environment variables:
- `MORPH_COMPACT_THRESHOLD_TOKENS` default: `100000`
- `MORPH_COMPACT_RECOMPACT_DELTA_TOKENS` default: `15000`

## Installation

### 1. Clone the repository

```bash
cd ~
git clone https://github.com/CanerKocak/morph-codex-plugin-clean.git
```

### 2. Set `MORPH_API_KEY`

If you use `zsh`:

```bash
echo 'export MORPH_API_KEY="your_key_here"' >> ~/.zshrc
source ~/.zshrc
```

Confirm it is present:

```bash
echo "$MORPH_API_KEY"
```

### 3. Enable Codex hooks

Add this to `~/.codex/config.toml`:

```toml
[features]
codex_hooks = true
```

If the file already has a `[features]` section, add only:

```toml
codex_hooks = true
```

### 4. Restart Codex

Quit Codex fully, then start it again.

### 5. Add the repository as a plugin marketplace

Run this from the parent directory of the repository:

```bash
cd ~
```

Then inside Codex:

```text
/plugins marketplace add ./morph-codex-plugin-clean
```

### 6. Install the plugin

Inside Codex:

```text
/plugins
```

Install `morph-compaction`.

If Codex shows a separate enable step, enable it as well.

### 7. Restart Codex again

Quit Codex fully and start it again so the plugin and hooks are loaded cleanly.

## Verification

### Verify the helper script

```bash
cd ~/morph-codex-plugin-clean
python3 plugins/morph-compaction/scripts/morph_compact.py --latest-session --dry-run
```

Expected result:
- JSON output
- a `session_file`
- a `message_count`
- no Python exception

### Verify a real compaction run

```bash
cd ~/morph-codex-plugin-clean
python3 plugins/morph-compaction/scripts/morph_compact.py --latest-session
```

Expected result:
- JSON output
- an `output_file`
- a summary written under `~/.codex/morph-compactions/`

### Verify automatic restore

Use Codex normally in a session, then stop it.

Expected after stop, if the transcript estimate is above threshold:
- a Markdown summary under `~/.codex/morph-compactions/`
- a cache file under `~/.codex/morph-compactions/cache/`

Resume that same session later.

Expected on resume:
- the cached Morph summary is injected back into startup context

## Troubleshooting

### `MORPH_API_KEY is required`

Codex or your shell does not have the environment variable.

Set `MORPH_API_KEY`, then restart Codex.

### The helper works but hooks do not

Check all of:
- `codex_hooks = true` is present in `~/.codex/config.toml`
- Codex was restarted after the config change
- the plugin is installed
- the plugin is enabled

If the hook still does nothing, your session may be below the compaction threshold.

For testing, set a low threshold first:

```bash
echo 'export MORPH_COMPACT_THRESHOLD_TOKENS="1000"' >> ~/.zshrc
source ~/.zshrc
```

Then restart Codex and test again.

### `/plugins marketplace add` fails

Make sure you run it from the parent directory of the repository, not from inside the repository itself.
