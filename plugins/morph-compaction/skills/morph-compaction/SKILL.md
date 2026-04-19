---
name: morph-compaction
description: Compact Codex sessions through Morph with the bundled manual helper, threshold-gated turn-end compaction, and resumed-session restore.
---

# Morph Compaction

## When to Use

- The user wants to compact the current or most recent Codex session with Morph.
- The user is fine with a manual workflow or with threshold-gated compaction plus resumed-session restore.
- You need a saved summary file that can be read back into the conversation.

## When NOT to Use

- The user wants Codex's built-in `/compact` to be replaced transparently.
- The user wants a pre-compaction hook that stock Codex does not expose.
- `MORPH_API_KEY` is unavailable.

## Workflow

1. Confirm `MORPH_API_KEY` is available.
2. Run the bundled helper:

```bash
python3 {baseDir}/scripts/morph_compact.py --latest-session
```

3. Use the generated summary file as continuation context.
4. For a specific session:

```bash
python3 {baseDir}/scripts/morph_compact.py --session-file /abs/path/to/session.jsonl
```

5. For automatic behavior, install the plugin and enable Codex hooks. The `Stop` hook runs only when the transcript estimate crosses the configured threshold, and `SessionStart` only restores an existing cached summary.
