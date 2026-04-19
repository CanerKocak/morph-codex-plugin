#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

DEFAULT_API_URL = "https://api.morphllm.com"
DEFAULT_RATIO = 0.3
DEFAULT_PRESERVE_RECENT = 1
DEFAULT_TIMEOUT_SECONDS = 60.0
DEFAULT_THRESHOLD_TOKENS = 100_000
DEFAULT_RECOMPACT_DELTA_TOKENS = 15_000
DEFAULT_AUTO_RESTORE_PREFIX = (
    "Morph compaction summary restored for this resumed Codex session. "
    "Use it as continuation context.\n\n"
)
DEFAULT_QUERY = (
    "Compact this Codex coding session for continuation while preserving active "
    "constraints, decisions, and recent working context."
)
MAX_ARGUMENT_CHARS = 500
MAX_OUTPUT_CHARS = 10_000


@dataclass(frozen=True)
class MorphMessage:
    role: str
    content: str


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Compact a Codex session file through Morph's /v1/compact endpoint.",
    )
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--latest-session", action="store_true")
    scope.add_argument("--session-file", type=Path)
    scope.add_argument("--hook-stop", action="store_true")
    scope.add_argument("--hook-session-start", action="store_true")
    parser.add_argument("--output-file", type=Path)
    parser.add_argument("--query")
    parser.add_argument(
        "--ratio",
        type=float,
        default=float(os.environ.get("MORPH_COMPACT_RATIO", DEFAULT_RATIO)),
    )
    parser.add_argument(
        "--preserve-recent",
        type=int,
        default=int(os.environ.get("MORPH_COMPACT_PRESERVE_RECENT", DEFAULT_PRESERVE_RECENT)),
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=float(os.environ.get("MORPH_COMPACT_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)),
    )
    parser.add_argument(
        "--threshold-tokens",
        type=int,
        default=int(
            os.environ.get("MORPH_COMPACT_THRESHOLD_TOKENS", DEFAULT_THRESHOLD_TOKENS)
        ),
    )
    parser.add_argument(
        "--recompact-delta-tokens",
        type=int,
        default=int(
            os.environ.get(
                "MORPH_COMPACT_RECOMPACT_DELTA_TOKENS",
                DEFAULT_RECOMPACT_DELTA_TOKENS,
            )
        ),
    )
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args(argv)


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser()


def find_latest_session_file(sessions_dir: Path) -> Path:
    candidates = [
        path
        for pattern in ("*.jsonl", "*.json")
        for path in sessions_dir.rglob(pattern)
        if path.is_file()
    ]
    if not candidates:
        raise FileNotFoundError(f"no Codex session files found under {sessions_dir}")
    return max(candidates, key=lambda path: path.stat().st_mtime)


def output_path_for(session_file: Path, explicit_output: Path | None) -> Path:
    if explicit_output is not None:
        return explicit_output.expanduser()
    return codex_home() / "morph-compactions" / f"{session_file.stem}.md"


def cache_path_for_session(session_id: str) -> Path:
    return codex_home() / "morph-compactions" / "cache" / f"{session_id}.json"


def extract_text_blocks(items: Iterable[object]) -> str:
    texts: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        if isinstance(text, str) and text.strip():
            texts.append(text.strip())
    return "\n".join(texts).strip()


def truncate(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[:limit]


def assistant_tag(kind: str, content: str) -> MorphMessage:
    return MorphMessage(role="assistant", content=f"[type={kind}]\n{content}".strip())


def parse_message_payload(payload: dict[str, object]) -> MorphMessage | None:
    role = payload.get("role")
    content = payload.get("content")
    if not isinstance(content, list):
        return None
    text = extract_text_blocks(content)
    if not text:
        return None
    if role == "user":
        return MorphMessage(role="user", content=text)
    if role in {"system", "developer"}:
        return None
    return MorphMessage(role="assistant", content=text)


def parse_response_payload(payload: dict[str, object]) -> MorphMessage | None:
    item_type = payload.get("type")
    if item_type == "message":
        return parse_message_payload(payload)
    if item_type == "function_call":
        name = payload.get("name", "unknown")
        arguments = payload.get("arguments", "")
        return assistant_tag(
            "function_call",
            f"[name={name}]\n{truncate(str(arguments), MAX_ARGUMENT_CHARS)}",
        )
    if item_type == "function_call_output":
        call_id = payload.get("call_id", "unknown")
        output = payload.get("output", "")
        return assistant_tag(
            "function_call_output",
            f"[call_id={call_id}]\n{truncate(str(output), MAX_OUTPUT_CHARS)}",
        )
    if item_type == "reasoning":
        summary = payload.get("summary")
        if isinstance(summary, list):
            text = extract_text_blocks(summary)
            if text:
                return assistant_tag("reasoning", text)
    return None


def parse_json_session(data: dict[str, object]) -> list[MorphMessage]:
    messages: list[MorphMessage] = []
    items = data.get("items")
    if not isinstance(items, list):
        return messages
    for item in items:
        if isinstance(item, dict):
            parsed = parse_response_payload(item)
            if parsed is not None:
                messages.append(parsed)
    return messages


def parse_jsonl_session(path: Path) -> list[MorphMessage]:
    messages: list[MorphMessage] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        record = json.loads(line)
        if not isinstance(record, dict):
            continue
        if record.get("type") != "response_item":
            continue
        payload = record.get("payload")
        if isinstance(payload, dict):
            parsed = parse_response_payload(payload)
            if parsed is not None:
                messages.append(parsed)
    return messages


def parse_session_file(path: Path) -> list[MorphMessage]:
    if path.suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"unexpected JSON session shape in {path}")
        return parse_json_session(data)
    if path.suffix == ".jsonl":
        return parse_jsonl_session(path)
    raise ValueError(f"unsupported session file type: {path}")


def build_request(messages: list[MorphMessage], args: argparse.Namespace) -> dict[str, object]:
    query = (
        (args.query or "").strip()
        or next(
            (message.content for message in reversed(messages) if message.role == "user"),
            DEFAULT_QUERY,
        )
    )
    return {
        "model": "morph-compactor",
        "messages": [{"role": message.role, "content": message.content} for message in messages],
        "query": query,
        "compression_ratio": args.ratio,
        "preserve_recent": args.preserve_recent,
        "compress_system_messages": False,
        "include_line_ranges": True,
        "include_markers": True,
    }


def estimate_tokens(messages: list[MorphMessage]) -> int:
    estimated = 0
    for message in messages:
        estimated += (len(message.role) + len(message.content) + 3) // 4
    return estimated


def compact_via_morph(request_body: dict[str, object], timeout: float) -> dict[str, object]:
    api_key = os.environ.get("MORPH_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("MORPH_API_KEY is required")
    base_url = (
        os.environ.get("MORPH_COMPACT_API_URL")
        or os.environ.get("MORPH_API_URL")
        or DEFAULT_API_URL
    ).rstrip("/")
    request = urllib.request.Request(
        url=f"{base_url}/v1/compact",
        data=json.dumps(request_body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "morph-compaction-codex/0.1",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Morph compact failed with {exc.code}: {truncate(body, 1000)}") from exc


def extract_summary(response_data: dict[str, object]) -> str:
    output = response_data.get("output")
    if isinstance(output, str) and output.strip():
        return output.strip()
    messages = response_data.get("messages")
    if not isinstance(messages, list):
        raise RuntimeError("Morph response did not contain output or messages")
    lines: list[str] = []
    for item in messages:
        if not isinstance(item, dict):
            continue
        role = item.get("role", "")
        content = str(item.get("content", "")).strip()
        if not content:
            continue
        prefix = f"[{role}]\n" if role else ""
        lines.append(f"{prefix}{content}".strip())
    if not lines:
        raise RuntimeError("Morph response did not contain summary text")
    return "\n\n".join(lines)


def write_summary(path: Path, summary: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(timezone.utc).isoformat()
    path.write_text(
        f"# Morph Compaction\n\nGenerated: {generated_at}\n\n{summary}\n",
        encoding="utf-8",
    )


def write_cache(
    *,
    session_id: str,
    turn_id: str | None,
    session_file: Path,
    output_file: Path,
    summary: str,
    estimated_tokens: int,
) -> None:
    cache_path = cache_path_for_session(session_id)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "session_id": session_id,
                "turn_id": turn_id,
                "session_file": str(session_file),
                "output_file": str(output_file),
                "summary": summary,
                "estimated_tokens": estimated_tokens,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def read_hook_payload() -> dict[str, object]:
    raw = sys.stdin.read().strip()
    if not raw:
        raise RuntimeError("hook payload is empty")
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise RuntimeError("hook payload must be a JSON object")
    return payload


def print_session_start_context(summary: str) -> None:
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": f"{DEFAULT_AUTO_RESTORE_PREFIX}{summary.strip()}",
                }
            }
        )
    )


def read_cache(session_id: str) -> dict[str, object] | None:
    cache_path = cache_path_for_session(session_id)
    if not cache_path.is_file():
        return None
    cache = json.loads(cache_path.read_text(encoding="utf-8"))
    return cache if isinstance(cache, dict) else None


def should_compact_on_stop(
    *,
    estimated_tokens: int,
    threshold_tokens: int,
    recompact_delta_tokens: int,
    cache: dict[str, object] | None,
) -> bool:
    if estimated_tokens < threshold_tokens:
        return False
    if cache is None:
        return True
    cached_tokens = cache.get("estimated_tokens")
    if not isinstance(cached_tokens, int):
        return True
    return estimated_tokens >= cached_tokens + recompact_delta_tokens


def run_hook_stop(args: argparse.Namespace) -> int:
    try:
        payload = read_hook_payload()
        session_id = str(payload.get("session_id", "")).strip()
        turn_id = str(payload.get("turn_id", "")).strip() or None
        transcript_path = str(payload.get("transcript_path", "")).strip()
        if not session_id or not transcript_path:
            return 0
        if not os.environ.get("MORPH_API_KEY", "").strip():
            return 0
        session_file = Path(transcript_path).expanduser()
        if not session_file.is_file():
            return 0
        messages = parse_session_file(session_file)
        if not messages:
            return 0
        estimated_tokens = estimate_tokens(messages)
        cache = read_cache(session_id)
        if not should_compact_on_stop(
            estimated_tokens=estimated_tokens,
            threshold_tokens=args.threshold_tokens,
            recompact_delta_tokens=args.recompact_delta_tokens,
            cache=cache,
        ):
            return 0
        response_data = compact_via_morph(build_request(messages, args), args.timeout)
        summary = extract_summary(response_data)
        output_file = output_path_for(session_file, args.output_file)
        write_summary(output_file, summary)
        write_cache(
            session_id=session_id,
            turn_id=turn_id,
            session_file=session_file,
            output_file=output_file,
            summary=summary,
            estimated_tokens=estimated_tokens,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"morph_compact.py hook-stop: {exc}", file=sys.stderr)
    return 0


def run_hook_session_start() -> int:
    try:
        payload = read_hook_payload()
        session_id = str(payload.get("session_id", "")).strip()
        if not session_id:
            return 0
        cache = read_cache(session_id)
        if cache is None:
            return 0
        summary = cache.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            return 0
        print_session_start_context(summary)
    except Exception as exc:  # noqa: BLE001
        print(f"morph_compact.py hook-session-start: {exc}", file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if args.hook_stop:
        return run_hook_stop(args)
    if args.hook_session_start:
        return run_hook_session_start()

    session_file = (
        args.session_file.expanduser()
        if args.session_file is not None
        else find_latest_session_file(codex_home() / "sessions")
    )
    messages = parse_session_file(session_file)
    if not messages:
        raise RuntimeError(f"no compactable messages found in {session_file}")

    request_body = build_request(messages, args)
    output_file = output_path_for(session_file, args.output_file)

    if args.dry_run:
        print(
            json.dumps(
                {
                    "mode": "dry-run",
                    "session_file": str(session_file),
                    "output_file": str(output_file),
                    "message_count": len(messages),
                    "estimated_tokens": estimate_tokens(messages),
                    "threshold_tokens": args.threshold_tokens,
                    "query": request_body["query"],
                    "request_fields": sorted(request_body.keys()),
                },
                indent=2,
            )
        )
        return 0

    response_data = compact_via_morph(request_body, args.timeout)
    summary = extract_summary(response_data)
    write_summary(output_file, summary)
    print(
        json.dumps(
            {
                "mode": "compact",
                "session_file": str(session_file),
                "output_file": str(output_file),
                "message_count": len(messages),
                "summary_chars": len(summary),
                "usage": response_data.get("usage", {}),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Exception as exc:  # noqa: BLE001
        print(f"morph_compact.py: {exc}", file=sys.stderr)
        raise SystemExit(1)
