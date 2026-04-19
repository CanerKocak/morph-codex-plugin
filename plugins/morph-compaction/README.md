# morph-compaction

Codex plugin for Morph-backed session compaction.

## Summary

- manual helper for Morph compaction
- threshold-gated `Stop` hook compaction at turn end
- `SessionStart` restore for resumed sessions

## Limits

- does not replace Codex built-in `/compact`
- does not hook a stock pre-compaction event
