#!/usr/bin/env python3
"""OpenCode headless benchmark suite for HarnessAnalysis.

Measures install-adjacent runtime behaviour on Linux using an isolated profile
and a deterministic local mock model provider. Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import platform
import re
import resource
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))


def rel_path(p: Path) -> str:
    """Path relative to ROOT when possible, otherwise absolute (for storage)."""
    try:
        return str(p.resolve().relative_to(ROOT.resolve()))
    except ValueError:
        return str(p.resolve())


from mock_provider import MockProvider  # noqa: E402

SCENARIOS = [
    ("cold_simple", "[bench:simple] Reply with exactly PONG", False),
    ("warm_simple", "[bench:simple] Reply with exactly PONG", False),
    (
        "tool_loop",
        '[bench:tool] Create mock_output.txt with content "hello from mock", '
        "read it back, then reply exactly TOOL_OK.",
        False,
    ),
    ("stream_512", "[bench:stream:512] Stream the token tok exactly 512 times.", False),
    ("delay_250", "[bench:delay:250] Reply with exactly PONG", False),
    (
        "continue_1",
        "[bench:continue:1] Remember the word ALPHA. Reply exactly ALPHA.",
        False,
    ),
    (
        "continue_2",
        "[bench:continue:2] Reply with the remembered word followed by BETA.",
        True,
    ),
]


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def one_line(text: str, limit: int = 200) -> str:
    return " ".join(str(text).split())[:limit]


def norm_version(text: str) -> str:
    match = re.search(r"v?(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?)", text or "")
    return match.group(1) if match else (text or "").strip()


def _reader(stream: Any, sink: list[bytes]) -> None:
    try:
        while True:
            chunk = stream.read(4096)
            if not chunk:
                break
            sink.append(chunk)
    except Exception:
        pass


def _proc_table() -> dict[int, int]:
    table: dict[int, int] = {}
    try:
        entries = os.listdir("/proc")
    except OSError:
        return table
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            data = Path(f"/proc/{entry}/stat").read_text(encoding="latin1")
            close = data.rfind(")")
            rest = data[close + 2 :].split()
            table[int(entry)] = int(rest[1])
        except Exception:
            continue
    return table


def proc_tree_rss_kb(root_pid: int) -> tuple[int, int]:
    table = _proc_table()
    if root_pid not in table:
        return 0, 0
    targets = {root_pid}
    changed = True
    while changed:
        changed = False
        for pid, ppid in table.items():
            if pid not in targets and ppid in targets:
                targets.add(pid)
                changed = True
    total_kb = 0
    counted = 0
    for pid in targets:
        try:
            for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    total_kb += int(line.split()[1])
                    counted += 1
                    break
        except Exception:
            continue
    return total_kb, counted


def read_proc_status_kb(pid: int, fields: tuple[str, ...]) -> dict[str, int]:
    out: dict[str, int] = {}
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            for field in fields:
                if line.startswith(field + ":"):
                    out[field.lower()] = int(line.split()[1])
    except Exception:
        pass
    return out


def run_command(
    cmd: list[str], env: dict[str, str], cwd: Path, timeout: float = 90.0
) -> dict[str, Any]:
    """Run a child in its own process group and collect exact wait4 rusage."""
    start_mono = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
        start_new_session=True,
    )
    stdout_chunks: list[bytes] = []
    stderr_chunks: list[bytes] = []
    reader_out = threading.Thread(
        target=_reader, args=(proc.stdout, stdout_chunks), daemon=True
    )
    reader_err = threading.Thread(
        target=_reader, args=(proc.stderr, stderr_chunks), daemon=True
    )
    reader_out.start()
    reader_err.start()

    sample_stop = threading.Event()
    rss_samples: list[tuple[int, int]] = []

    def sample_loop() -> None:
        while not sample_stop.is_set():
            rss, count = proc_tree_rss_kb(proc.pid)
            if rss > 0:
                rss_samples.append((rss, count))
            sample_stop.wait(0.02)

    sampler = threading.Thread(target=sample_loop, daemon=True)
    sampler.start()

    timed_out = False
    status: int | None = None
    usage: Any = None
    deadline = start_mono + timeout

    while True:
        try:
            wpid, wstatus, wusage = os.wait4(proc.pid, os.WNOHANG)
        except ChildProcessError:
            status = 0
            break
        if wpid == proc.pid:
            status = wstatus
            usage = wusage
            break
        if time.monotonic() > deadline:
            timed_out = True
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            grace_end = time.monotonic() + 0.5
            while time.monotonic() < grace_end and status is None:
                try:
                    wpid, wstatus, wusage = os.wait4(proc.pid, os.WNOHANG)
                except ChildProcessError:
                    status = 0
                    break
                if wpid == proc.pid:
                    status = wstatus
                    usage = wusage
                    break
                time.sleep(0.01)
            if status is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    _, status, usage = os.wait4(proc.pid, 0)
                except ChildProcessError:
                    status = 0
            break
        time.sleep(0.004)

    end_mono = time.monotonic()
    sample_stop.set()
    sampler.join(timeout=1)
    reader_out.join(timeout=2)
    reader_err.join(timeout=2)
    for stream in (proc.stdout, proc.stderr):
        try:
            stream.close()
        except Exception:
            pass

    returncode = os.waitstatus_to_exitcode(status if status is not None else 0)
    proc.returncode = returncode

    stdout_b = b"".join(stdout_chunks)
    stderr_b = b"".join(stderr_chunks)
    rusage: dict[str, Any] = {}
    if usage is not None:
        rusage = {
            "user_ms": round(usage.ru_utime * 1000.0, 2),
            "system_ms": round(usage.ru_stime * 1000.0, 2),
            "cpu_total_ms": round((usage.ru_utime + usage.ru_stime) * 1000.0, 2),
            "maxrss_kb": int(usage.ru_maxrss),
            "minflt": int(usage.ru_minflt),
            "majflt": int(usage.ru_majflt),
            "nvcsw": int(usage.ru_nvcsw),
            "nivcsw": int(usage.ru_nivcsw),
            "inblock": int(usage.ru_inblock),
            "oublock": int(usage.ru_oublock),
        }
    tree_peak_kb = max((s[0] for s in rss_samples), default=0)
    tree_peak_procs = max((s[1] for s in rss_samples), default=0)
    rusage_max = int(rusage.get("maxrss_kb", 0))
    peak_rss_kb = max(rusage_max, tree_peak_kb)

    return {
        "cmd": cmd,
        "start_mono": start_mono,
        "end_mono": end_mono,
        "wall_ms": round((end_mono - start_mono) * 1000.0, 2),
        "returncode": returncode,
        "exit_code": returncode,
        "timed_out": timed_out,
        "stdout": stdout_b.decode("utf-8", "replace"),
        "stderr": stderr_b.decode("utf-8", "replace"),
        "stdout_bytes": len(stdout_b),
        "stderr_bytes": len(stderr_b),
        "rusage": rusage,
        "tree_peak_rss_kb": int(tree_peak_kb),
        "tree_peak_procs": int(tree_peak_procs),
        "peak_rss_kb": int(peak_rss_kb),
        "peak_rss_mb": round(peak_rss_kb / 1024.0, 2),
        "rss_samples": len(rss_samples),
    }


def _walk_files(base: Path) -> list[tuple[str, int]]:
    files: list[tuple[str, int]] = []
    if not base.exists():
        return files
    for root, dirs, names in os.walk(base):
        dirs[:] = [
            d for d in dirs if not os.path.islink(os.path.join(root, d))
        ]
        for name in names:
            path = Path(root) / name
            try:
                st = path.lstat()
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                files.append((str(path.relative_to(base)), int(st.st_size)))
    return files


def disk_snapshot(home: Path, workspace: Path, include_files: bool = False) -> dict[str, Any]:
    home_files = _walk_files(home)
    workspace_files = _walk_files(workspace)
    data_prefix = ".local/share/opencode/"
    cache_prefix = ".cache/opencode/"
    config_prefix = ".config/opencode/"
    state_prefix = ".local/state/opencode/"

    def sum_prefix(prefix: str) -> int:
        return sum(size for rel, size in home_files if rel.startswith(prefix))

    def sum_matching(pred: Callable[[str], bool]) -> int:
        return sum(size for rel, size in home_files if pred(rel))

    data_rel = [f for f in home_files if f[0].startswith(data_prefix)]
    db_bytes = sum(
        size
        for rel, size in data_rel
        if any(
            Path(rel).name.startswith(prefix)
            for prefix in ("opencode.db", "database.db")
        )
    )
    log_bytes = sum(
        size
        for rel, size in data_rel
        if "/log/" in rel or rel.endswith(".log")
    )
    out = {
        "profile_total_bytes": sum(size for _, size in home_files),
        "data_bytes": sum_prefix(data_prefix),
        "db_bytes": db_bytes,
        "log_bytes": log_bytes,
        "cache_bytes": sum_prefix(cache_prefix),
        "config_bytes": sum_prefix(config_prefix),
        "state_bytes": sum_prefix(state_prefix),
        "workspace_bytes": sum(size for _, size in workspace_files),
        "profile_files": len(home_files),
        "workspace_files": len(workspace_files),
    }
    if include_files:
        files_sorted = sorted(home_files, key=lambda item: item[1], reverse=True)
        out["top_profile_files"] = [
            {"path": rel, "bytes": size} for rel, size in files_sorted[:20]
        ]
        out["workspace_file_list"] = [
            {"path": rel, "bytes": size} for rel, size in sorted(workspace_files)
        ]
    return out


def isolated_env(home: Path, work: Path) -> dict[str, str]:
    tmp = work / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local/share"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "XDG_STATE_HOME": str(home / ".local/state"),
        "TMPDIR": str(tmp),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TERM": "dumb",
        "NO_COLOR": "1",
        "MOCK_API_KEY": "bench-key",
        "SHELL": "/bin/bash",
    }
    for key in ("USER", "LOGNAME"):
        if key in os.environ:
            env[key] = os.environ[key]
    return env


def write_project_config(workspace: Path, base_url: str) -> None:
    config = {
        "$schema": "https://opencode.ai/config.json",
        "model": "mock/mock-model",
        "providers": {
            "mock": {
                "name": "HarnessAnalysis Mock",
                "env": ["MOCK_API_KEY"],
                "package": "@opencode/ai/providers/openai-compatible",
                "settings": {"baseURL": base_url},
                "models": {
                    "mock-model": {
                        "name": "Mock Model",
                        "limit": {"context": 32000, "output": 4096},
                    }
                },
            }
        },
    }
    (workspace / "opencode.jsonc").write_text(
        json.dumps(config, indent=2) + "\n", encoding="utf-8"
    )


def parse_events(stdout: str) -> dict[str, Any]:
    lines = 0
    malformed = 0
    events: list[dict[str, Any]] = []
    for line in stdout.splitlines():
        if not line.strip():
            continue
        lines += 1
        try:
            event = json.loads(line)
        except Exception:
            malformed += 1
            continue
        if isinstance(event, dict):
            events.append(event)
        else:
            malformed += 1

    types: Counter[str] = Counter()
    texts: list[str] = []
    tools: list[dict[str, Any]] = []
    session_ids: list[str] = []
    timestamps: list[float] = []
    usage = {
        "input_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "cost": 0.0,
    }
    step_reasons: list[str] = []
    steps = 0
    for event in events:
        etype = event.get("type")
        types[str(etype)] += 1
        ts = event.get("timestamp")
        if isinstance(ts, (int, float)):
            timestamps.append(float(ts))
        sid = event.get("sessionID")
        if isinstance(sid, str) and sid not in session_ids:
            session_ids.append(sid)
        part = event.get("part") if isinstance(event.get("part"), dict) else {}
        if etype == "text":
            texts.append(str(part.get("text", "")))
        if etype == "step_finish":
            steps += 1
            reason = part.get("reason")
            if reason is not None:
                step_reasons.append(str(reason))
            tokens = part.get("tokens") if isinstance(part.get("tokens"), dict) else {}
            cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
            usage["input_tokens"] += int(tokens.get("input", 0) or 0)
            usage["output_tokens"] += int(tokens.get("output", 0) or 0)
            usage["reasoning_tokens"] += int(tokens.get("reasoning", 0) or 0)
            usage["cache_read_tokens"] += int(cache.get("read", 0) or 0)
            usage["cache_write_tokens"] += int(cache.get("write", 0) or 0)
            cost = part.get("cost", 0) or 0
            if isinstance(cost, (int, float)):
                usage["cost"] += float(cost)
        is_tool_event = etype == "tool_use" or (
            etype == "tool" or part.get("type") == "tool"
        )
        if is_tool_event and (part.get("tool") or event.get("tool")):
            state = part.get("state") if isinstance(part.get("state"), dict) else {}
            timing = state.get("time") if isinstance(state.get("time"), dict) else {}
            start = timing.get("start")
            end = timing.get("end")
            duration = (
                round(float(end) - float(start), 2)
                if isinstance(start, (int, float)) and isinstance(end, (int, float))
                else None
            )
            output = state.get("output")
            tools.append(
                {
                    "tool": part.get("tool") or event.get("tool"),
                    "status": state.get("status"),
                    "duration_ms": duration,
                    "input": state.get("input"),
                    "output_preview": one_line(str(output), 220),
                }
            )
    full_text = "".join(texts)
    parsed_usage = {
        key: (round(value, 8) if key == "cost" else value)
        for key, value in usage.items()
    }
    return {
        "lines": lines,
        "malformed_lines": malformed,
        "event_total": len(events),
        "event_types": dict(types),
        "steps": steps,
        "step_reasons": step_reasons,
        "texts": texts,
        "full_text": full_text,
        "session_ids": session_ids,
        "event_span_ms": round(max(timestamps) - min(timestamps), 2)
        if len(timestamps) >= 2
        else 0.0,
        "usage": parsed_usage,
        "tools": tools,
    }


def request_trace(records: list[dict[str, Any]], start_mono: float) -> list[dict[str, Any]]:
    trace: list[dict[str, Any]] = []
    for idx, rec in enumerate(records, 1):
        t_mono = rec.get("t_mono", start_mono)
        t_end = rec.get("t_end_mono", t_mono)
        first_byte = rec.get("t_first_byte_mono", t_mono)
        trace.append(
            {
                "n": idx,
                "kind": rec.get("kind"),
                "scenario": rec.get("scenario"),
                "offset_ms": round((t_mono - start_mono) * 1000.0, 2),
                "duration_ms": round((t_end - t_mono) * 1000.0, 2),
                "ttfb_ms": round((first_byte - t_mono) * 1000.0, 2),
                "body_bytes": rec.get("raw_bytes"),
                "messages": rec.get("msg_count"),
                "roles": rec.get("roles"),
                "tool_results": rec.get("tool_result_count"),
                "tools_sent": len(rec.get("tools_sent") or []),
                "stream": rec.get("stream"),
                "out_bytes": rec.get("out_bytes"),
                "stream_chunks": rec.get("stream_chunks"),
                "prompt_tokens_est": int((rec.get("raw_bytes") or 0) / 4),
                "out_tokens": rec.get("out_tokens"),
                "tool_call": rec.get("tool_call"),
                "injected_delay_ms": rec.get("injected_delay_ms", 0),
                "assistant_contains_alpha": rec.get("assistant_contains_alpha"),
                "request_model": rec.get("request_model"),
                "scenario_tag": rec.get("prompt_tag"),
            }
        )
    return trace


def run_opencode_scenario(
    name: str,
    prompt: str,
    use_continue: bool,
    *,
    binary: str,
    env: dict[str, str],
    workspace: Path,
    home: Path,
    mock: MockProvider,
    timeout: float,
    raw_dir: Path,
) -> dict[str, Any]:
    before_records = len(mock.snapshot())
    disk_before = disk_snapshot(home, workspace)
    if name == "tool_loop":
        target = workspace / "mock_output.txt"
        if target.exists():
            target.unlink()
    cmd = [binary, "run", "--standalone", "--format", "json", "--auto"]
    if use_continue:
        cmd.append("--continue")
    cmd.append(prompt)
    result = run_command(cmd, env, workspace, timeout=timeout)
    records = mock.snapshot()[before_records:]
    trace = request_trace(records, result["start_mono"])
    event_data = parse_events(result["stdout"])
    disk_after = disk_snapshot(home, workspace)

    (raw_dir / f"{name}.stdout.jsonl").write_text(result["stdout"], encoding="utf-8")
    (raw_dir / f"{name}.stderr.log").write_text(result["stderr"], encoding="utf-8")
    (raw_dir / f"{name}.requests.jsonl").write_text(
        "".join(json.dumps(rec, ensure_ascii=False) + "\n" for rec in records),
        encoding="utf-8",
    )

    texts = event_data["texts"]
    full_text = event_data["full_text"]
    last_text = texts[-1] if texts else ""
    strip_candidates = {full_text.strip(), last_text.strip()}

    verify_passed = False
    verify_detail = ""
    extra: dict[str, Any] = {}
    if name in ("cold_simple", "warm_simple", "delay_250"):
        verify_passed = "PONG" in strip_candidates
        verify_detail = f"reply={'PONG' if verify_passed else one_line(full_text, 80)!r}"
    elif name == "tool_loop":
        target = workspace / "mock_output.txt"
        file_text = target.read_text(encoding="utf-8") if target.exists() else None
        tool_names = [t.get("tool") for t in event_data["tools"]]
        tool_statuses = [t.get("status") for t in event_data["tools"]]
        text_ok = "TOOL_OK" in strip_candidates
        file_ok = file_text == "hello from mock\n"
        tools_ok = tool_names == ["write", "read"] and all(
            s == "completed" for s in tool_statuses
        )
        verify_passed = text_ok and file_ok and tools_ok
        extra["file_exists"] = target.exists()
        extra["file_bytes"] = len(file_text.encode()) if file_text is not None else None
        extra["file_content_ok"] = file_ok
        extra["tool_sequence_ok"] = tools_ok
        verify_detail = (
            f"reply={'TOOL_OK' if text_ok else one_line(full_text, 60)!r}, "
            f"file={'ok' if file_ok else 'BAD'}, tools={tool_names}"
        )
    elif name == "stream_512":
        expected = ("tok " * 512).strip()
        verify_passed = expected in strip_candidates
        extra["expected_chars"] = len(expected)
        extra["received_chars"] = len(full_text.strip())
        verify_detail = (
            f"tokens={event_data['usage']['output_tokens']}, "
            f"chars={extra['received_chars']}, match={verify_passed}"
        )
    elif name == "continue_1":
        verify_passed = "ALPHA" in strip_candidates
        verify_detail = f"reply={'ALPHA' if verify_passed else one_line(full_text, 80)!r}"
    elif name == "continue_2":
        verify_passed = "ALPHA BETA" in strip_candidates
        main_records = [r for r in records if r.get("kind") == "main"]
        context_ok = bool(
            main_records
            and main_records[-1].get("assistant_contains_alpha")
            and main_records[-1].get("tool_result_count", 0) == 0
        )
        verify_passed = verify_passed and context_ok
        extra["history_carried_alpha"] = context_ok
        extra["request_roles"] = main_records[-1].get("roles") if main_records else []
        verify_detail = (
            f"reply={'ALPHA BETA' if 'ALPHA BETA' in strip_candidates else one_line(full_text, 50)!r}, "
            f"history_ok={context_ok}"
        )

    title_records = [r for r in records if r.get("kind") == "title"]
    main_records = [r for r in records if r.get("kind") == "main"]
    first_request_ms = (
        min(r["t_mono"] for r in records) - result["start_mono"]
    ) * 1000.0 if records else None
    first_main_ms = (
        min(r["t_mono"] for r in main_records) - result["start_mono"]
    ) * 1000.0 if main_records else None
    mock_usage_prompt = sum(int(r.get("usage_prompt_tokens", 0)) for r in records)
    mock_usage_completion = sum(int(r.get("usage_completion_tokens", 0)) for r in records)

    output = {
        "name": name,
        "prompt": prompt,
        "continue_flag": use_continue,
        "command": " ".join(cmd[:-1] + ["<prompt>"]),
        "exit_code": result["returncode"],
        "timed_out": result["timed_out"],
        "verified": bool(verify_passed),
        "verify_detail": verify_detail,
        "wall_ms": result["wall_ms"],
        "first_request_ms": round(first_request_ms, 2) if first_request_ms is not None else None,
        "first_main_request_ms": round(first_main_ms, 2) if first_main_ms is not None else None,
        "event_span_ms": event_data["event_span_ms"],
        "llm_requests": len(records),
        "title_requests": len(title_records),
        "main_requests": len(main_records),
        "mock_body_bytes": sum(int(r.get("raw_bytes", 0)) for r in records),
        "mock_response_bytes": sum(int(r.get("out_bytes", 0)) for r in records),
        "mock_prompt_tokens_est": mock_usage_prompt,
        "mock_out_tokens": mock_usage_completion,
        "usage": event_data["usage"],
        "events": {
            "lines": event_data["lines"],
            "malformed_lines": event_data["malformed_lines"],
            "total": event_data["event_total"],
            "types": event_data["event_types"],
            "steps": event_data["steps"],
            "step_reasons": event_data["step_reasons"],
        },
        "tools": event_data["tools"],
        "session_ids": event_data["session_ids"],
        "text_preview": one_line(full_text, 240),
        "stdout_bytes": result["stdout_bytes"],
        "stderr_bytes": result["stderr_bytes"],
        "stderr_preview": one_line(result["stderr"], 300),
        "rusage": result["rusage"],
        "tree_peak_rss_kb": result["tree_peak_rss_kb"],
        "tree_peak_procs": result["tree_peak_procs"],
        "peak_rss_kb": result["peak_rss_kb"],
        "peak_rss_mb": result["peak_rss_mb"],
        "requests": trace,
        "disk_before": {
            k: disk_before[k]
            for k in ("profile_total_bytes", "data_bytes", "db_bytes", "log_bytes", "workspace_bytes")
        },
        "disk_after": {
            k: disk_after[k]
            for k in ("profile_total_bytes", "data_bytes", "db_bytes", "log_bytes", "workspace_bytes")
        },
        "extra": extra,
        "raw_stdout_file": rel_path(raw_dir / f"{name}.stdout.jsonl"),
        "raw_requests_file": rel_path(raw_dir / f"{name}.requests.jsonl"),
    }
    return output


def free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def bench_serve(
    binary: str,
    env: dict[str, str],
    workspace: Path,
    timeout: float = 20.0,
) -> dict[str, Any]:
    port = free_port()
    cmd = [binary, "serve", "--hostname", "127.0.0.1", "--port", str(port)]
    start = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        cwd=str(workspace),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
        start_new_session=True,
    )
    out_chunks: list[bytes] = []
    err_chunks: list[bytes] = []
    threading.Thread(target=_reader, args=(proc.stdout, out_chunks), daemon=True).start()
    threading.Thread(target=_reader, args=(proc.stderr, err_chunks), daemon=True).start()
    url = f"http://127.0.0.1:{port}/api/info"
    startup_ms: float | None = None
    http_status: int | None = None
    info_text = ""
    rss_samples: list[int] = []
    status_before_stop: dict[str, int] = {}
    early_exit = False
    auth_header: str | None = None
    deadline = start + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            early_exit = True
            break
        if auth_header is None:
            # The spawned server prints a one-time password on stdout; the API
            # expects HTTP Basic auth with username "opencode".
            buffered = b"".join(out_chunks).decode("utf-8", "replace")
            match = re.search(r"server password\s+(\S+)", buffered)
            if match:
                token = base64.b64encode(
                    f"opencode:{match.group(1)}".encode()
                ).decode("ascii")
                auth_header = f"Basic {token}"
        if auth_header is not None:
            try:
                request = urllib.request.Request(
                    url, headers={"Authorization": auth_header}
                )
                with urllib.request.urlopen(request, timeout=0.3) as resp:
                    http_status = resp.status
                    info_text = resp.read(65536).decode("utf-8", "replace")
                    startup_ms = (time.monotonic() - start) * 1000.0
                    break
            except Exception:
                pass
        time.sleep(0.02)

    if startup_ms is not None and proc.poll() is None:
        time.sleep(0.05)
        status_before_stop = read_proc_status_kb(proc.pid, ("VmRSS", "VmHWM"))
        for _ in range(3):
            rss, _count = proc_tree_rss_kb(proc.pid)
            if rss > 0:
                rss_samples.append(rss)
            time.sleep(0.03)

    terminated_cleanly = False
    exit_code: int | None = None
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        stop_deadline = time.monotonic() + 5.0
        while time.monotonic() < stop_deadline:
            if proc.poll() is not None:
                terminated_cleanly = True
                break
            time.sleep(0.02)
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
    exit_code = proc.returncode
    for stream in (proc.stdout, proc.stderr):
        try:
            stream.close()
        except Exception:
            pass
    stdout_text = b"".join(out_chunks).decode("utf-8", "replace")
    stderr_text = b"".join(err_chunks).decode("utf-8", "replace")
    info_obj: Any = None
    try:
        info_obj = json.loads(info_text)
    except Exception:
        pass
    info_keys = list(info_obj.keys()) if isinstance(info_obj, dict) else []
    rss_kb = status_before_stop.get("vmrss", 0)
    hwm_kb = status_before_stop.get("vmhwm", 0)
    tree_peak = max(rss_samples, default=0)
    peak_kb = max(rss_kb, hwm_kb, tree_peak)
    return {
        "command": f"{binary} serve --hostname 127.0.0.1 --port {port}",
        "port": port,
        "url": url,
        "startup_ms": round(startup_ms, 2) if startup_ms is not None else None,
        "ready": startup_ms is not None,
        "early_exit": early_exit,
        "http_status": http_status,
        "api_info_preview": info_text[:1800],
        "api_info_keys": info_keys,
        "rss_kb": rss_kb,
        "hwm_kb": hwm_kb,
        "tree_peak_rss_kb": tree_peak,
        "peak_rss_kb": peak_kb,
        "peak_rss_mb": round(peak_kb / 1024.0, 2),
        "terminated_cleanly": terminated_cleanly,
        "exit_code": exit_code,
        "stdout_preview": one_line(
            re.sub(r"(server password\s+)\S+", r"\1<redacted>", stdout_text), 300
        ),
        "stderr_preview": one_line(stderr_text, 400),
    }


def bench_cli(binary: str, env: dict[str, str], workspace: Path, raw_dir: Path) -> list[dict[str, Any]]:
    specs = [
        ("version", ["--version"]),
        ("help", ["--help"]),
        ("models", ["--standalone", "models"]),
        ("debug_paths", ["debug", "paths"]),
        ("stats_json", ["--standalone", "stats", "--json"]),
    ]
    results: list[dict[str, Any]] = []
    for name, args in specs:
        cmd = [binary] + args
        res = run_command(cmd, env, workspace, timeout=30.0)
        (raw_dir / f"cli_{name}.stdout.log").write_text(res["stdout"], encoding="utf-8")
        (raw_dir / f"cli_{name}.stderr.log").write_text(res["stderr"], encoding="utf-8")
        stdout = res["stdout"]
        verified = None
        if name == "version":
            verified = res["returncode"] == 0 and bool(norm_version(stdout))
        elif name == "models":
            verified = "mock/mock-model" in stdout
        results.append(
            {
                "name": name,
                "command": " ".join(args),
                "exit_code": res["returncode"],
                "timed_out": res["timed_out"],
                "wall_ms": res["wall_ms"],
                "stdout_bytes": res["stdout_bytes"],
                "stderr_bytes": res["stderr_bytes"],
                "stdout_preview": one_line(stdout, 260),
                "stderr_preview": one_line(res["stderr"], 200),
                "verified": verified,
                "rusage": res["rusage"],
                "peak_rss_kb": res["peak_rss_kb"],
                "peak_rss_mb": res["peak_rss_mb"],
            }
        )
    return results


def system_info(work: Path) -> dict[str, Any]:
    cpu_model = ""
    try:
        for line in Path("/proc/cpuinfo").read_text(errors="replace").splitlines():
            if line.lower().startswith(("model name", "hardware", "processor\t")):
                parts = line.split(":", 1)
                value = parts[1].strip() if len(parts) > 1 else ""
                if value and (not cpu_model or "model name" in line.lower()):
                    cpu_model = value
                if line.lower().startswith("model name"):
                    break
    except Exception:
        pass
    if not cpu_model:
        cpu_model = platform.processor() or "unknown"
    mem_total = 0
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                mem_total = int(line.split()[1]) * 1024
                break
    except Exception:
        pass
    os_name = platform.platform()
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                os_name = line.split("=", 1)[1].strip().strip('"')
                break
    except Exception:
        pass
    disk = shutil.disk_usage(work)
    return {
        "os": os_name,
        "kernel": platform.release(),
        "arch": platform.machine(),
        "cpu_model": cpu_model,
        "cpu_count": os.cpu_count(),
        "memory_total_bytes": mem_total,
        "python": platform.python_version(),
        "filesystem_total_bytes": disk.total,
        "filesystem_free_bytes": disk.free,
    }


def github_meta() -> dict[str, Any]:
    env = os.environ
    server = env.get("GITHUB_SERVER_URL", "https://github.com")
    repo = env.get("GITHUB_REPOSITORY", "ribauderie/HarnessAnalysis")
    run_id = env.get("GITHUB_RUN_ID")
    run_url = f"{server}/{repo}/actions/runs/{run_id}" if run_id else None
    sha = env.get("GITHUB_SHA")
    return {
        "origin": "github-actions" if env.get("GITHUB_ACTIONS") == "true" else "local",
        "repository": repo,
        "run_id": run_id,
        "run_number": env.get("GITHUB_RUN_NUMBER"),
        "run_attempt": env.get("GITHUB_RUN_ATTEMPT"),
        "run_url": run_url,
        "workflow": env.get("GITHUB_WORKFLOW"),
        "event": env.get("GITHUB_EVENT_NAME", "local"),
        "ref": env.get("GITHUB_REF_NAME"),
        "sha": sha,
        "commit_url": f"{server}/{repo}/commit/{sha}" if sha else None,
        "runner_name": env.get("RUNNER_NAME"),
        "runner_os": env.get("RUNNER_OS"),
        "runner_arch": env.get("RUNNER_ARCH"),
        "runner_temp": env.get("RUNNER_TEMP"),
        "runner_image": env.get("ImageOS") or env.get("RUNNER_IMAGE"),
        "runner_image_version": env.get("ImageVersion"),
        "actor": env.get("GITHUB_ACTOR"),
        "workflow_url": f"{server}/{repo}/actions/workflows/opencode.yml",
        "repo_url": f"{server}/{repo}",
    }


def find_binary(cli_arg: str | None, out_dir: Path) -> str:
    candidates: list[str] = []
    if cli_arg:
        candidates.append(cli_arg)
    if os.environ.get("OPENCODE_BIN"):
        candidates.append(os.environ["OPENCODE_BIN"])
    install_file = out_dir / "install.json"
    if install_file.exists():
        try:
            data = json.loads(install_file.read_text())
            if data.get("binary_path"):
                candidates.append(str(data["binary_path"]))
        except Exception:
            pass
    which = shutil.which("opencode")
    if which:
        candidates.append(which)
    for candidate in candidates:
        path = Path(candidate)
        if path.exists() and os.access(path, os.X_OK):
            return str(path.resolve() if path.is_symlink() else path)
    raise SystemExit("opencode binary not found; pass --binary or run install.sh first")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default=None)
    parser.add_argument("--out", default=str(ROOT / "results/opencode"))
    parser.add_argument("--timeout", type=float, default=90.0)
    parser.add_argument("--stream-tokens", type=int, default=512, help="unused; scenarios use 512")
    args = parser.parse_args()

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    binary = find_binary(args.binary, out_dir)
    gen_start = utc_now()
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    raw_dir = out_dir / "raw" / stamp
    raw_dir.mkdir(parents=True, exist_ok=True)

    base_tmp = Path("/tmp/opencode")
    if not base_tmp.exists():
        base_tmp = Path(tempfile.gettempdir())
    base_tmp.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="harnessanalysis-opencode-", dir=str(base_tmp)))
    workspace = work / "workspace"
    home = work / "home"
    workspace.mkdir(parents=True, exist_ok=True)
    home.mkdir(parents=True, exist_ok=True)
    env = isolated_env(home, work)

    mock = MockProvider(port=0, log_path=str(raw_dir / "mock_requests.jsonl")).start()
    write_project_config(workspace, mock.url)

    install_info: dict[str, Any] | None = None
    install_path = out_dir / "install.json"
    if install_path.exists():
        try:
            install_info = json.loads(install_path.read_text())
        except Exception:
            install_info = None

    scenarios: list[dict[str, Any]] = []
    scenario_errors: list[str] = []
    try:
        for name, prompt, use_continue in SCENARIOS:
            try:
                result = run_opencode_scenario(
                    name,
                    prompt,
                    use_continue,
                    binary=binary,
                    env=env,
                    workspace=workspace,
                    home=home,
                    mock=mock,
                    timeout=args.timeout,
                    raw_dir=raw_dir,
                )
            except Exception as exc:
                scenario_errors.append(f"{name}: {exc}")
                result = {
                    "name": name,
                    "prompt": prompt,
                    "continue_flag": use_continue,
                    "exit_code": None,
                    "timed_out": False,
                    "verified": False,
                    "verify_detail": f"exception: {exc}",
                    "error": "".join(traceback.format_exception_only(type(exc), exc)).strip(),
                    "wall_ms": None,
                    "requests": [],
                    "tools": [],
                    "usage": {},
                    "events": {},
                    "rusage": {},
                }
            scenarios.append(result)
            print(
                f"[scenario] {name}: exit={result.get('exit_code')} "
                f"wall={result.get('wall_ms')}ms verified={result.get('verified')} "
                f"reqs={result.get('llm_requests')}",
                flush=True,
            )

        # Session continuity check across continue_1 -> continue_2.
        continuation: dict[str, Any] = {"checked": False}
        s1 = next((s for s in scenarios if s.get("name") == "continue_1"), None)
        s2 = next((s for s in scenarios if s.get("name") == "continue_2"), None)
        if s1 and s2:
            ids1 = s1.get("session_ids") or []
            ids2 = s2.get("session_ids") or []
            same_session = bool(ids1 and ids2 and ids1[-1] == ids2[-1])
            continuation = {
                "checked": True,
                "continue_1_session": ids1[-1] if ids1 else None,
                "continue_2_session": ids2[-1] if ids2 else None,
                "same_session": same_session,
                "history_carried_alpha": bool(s2.get("extra", {}).get("history_carried_alpha")),
            }
            if not same_session and s2.get("verified"):
                # The mock context check plus reply is the behavioural proof.
                continuation["note"] = "session IDs differ; verified by mock context inspection"

        try:
            serve_result = bench_serve(binary, env, workspace, timeout=20.0)
        except Exception as exc:
            serve_result = {"ready": False, "error": str(exc)}
        print(
            f"[serve] ready={serve_result.get('ready')} startup={serve_result.get('startup_ms')}ms "
            f"rss={serve_result.get('peak_rss_mb')}MB",
            flush=True,
        )

        try:
            cli_results = bench_cli(binary, env, workspace, raw_dir)
        except Exception as exc:
            cli_results = []
            scenario_errors.append(f"cli: {exc}")
        print(
            "[cli] " + ", ".join(
                f"{c.get('name')}={c.get('wall_ms')}ms" for c in cli_results
            ),
            flush=True,
        )

        final_disk = disk_snapshot(home, workspace, include_files=True)
        version_cli = next(
            (c for c in cli_results if c.get("name") == "version"), None
        )
        version = (
            install_info.get("version") if install_info and install_info.get("version") else None
        ) or norm_version(version_cli.get("stdout_preview", "") if version_cli else "")
        binary_path = Path(binary)
        binary_size = binary_path.stat().st_size if binary_path.exists() else None
        binary_sha = None
        if binary_path.exists():
            digest = hashlib.sha256()
            with open(binary_path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                    digest.update(chunk)
            binary_sha = digest.hexdigest()

        scenario_by_name = {s.get("name"): s for s in scenarios}
        cold = scenario_by_name.get("cold_simple") or {}
        warm = scenario_by_name.get("warm_simple") or {}
        tool = scenario_by_name.get("tool_loop") or {}
        stream = scenario_by_name.get("stream_512") or {}
        delay = scenario_by_name.get("delay_250") or {}
        stream_tokens = (
            (stream.get("usage") or {}).get("output_tokens")
            or (stream.get("extra") or {}).get("expected_chars", 0)
        )
        event_span = stream.get("event_span_ms") or 0
        stream_tokens_per_s = (
            round(float(stream.get("usage", {}).get("output_tokens", 0)) / (event_span / 1000.0), 2)
            if event_span and stream.get("usage", {}).get("output_tokens")
            else None
        )
        stream_chars = int((stream.get("extra") or {}).get("received_chars") or 0)
        stream_chars_per_s = (
            round(stream_chars / (event_span / 1000.0), 2) if event_span and stream_chars else None
        )
        main_durations = [
            r.get("duration_ms", 0)
            for r in (stream.get("requests") or [])
            if r.get("kind") == "main"
        ]
        stream_mock_ms = main_durations[0] if main_durations else None
        stream_tokens_per_s_mock = (
            round(float(stream.get("usage", {}).get("output_tokens", 0)) / (stream_mock_ms / 1000.0), 2)
            if stream_mock_ms and stream.get("usage", {}).get("output_tokens")
            else None
        )
        delay_delta_ms = (
            round(float(delay.get("wall_ms") or 0) - float(warm.get("wall_ms") or 0), 2)
            if delay.get("wall_ms") is not None and warm.get("wall_ms") is not None
            else None
        )
        peak_rss_kb = max(
            [int(s.get("peak_rss_kb", 0) or 0) for s in scenarios] or [0]
        )
        passed = sum(1 for s in scenarios if s.get("verified"))
        all_ok = passed == len(scenarios) and len(scenarios) == len(SCENARIOS)

        highlights = {
            "scenarios_total": len(SCENARIOS),
            "scenarios_passed": passed,
            "all_ok": all_ok,
            "cold_wall_ms": cold.get("wall_ms"),
            "warm_wall_ms": warm.get("wall_ms"),
            "warm_minus_cold_ms": round(float(cold.get("wall_ms") or 0) - float(warm.get("wall_ms") or 0), 2)
            if cold.get("wall_ms") is not None and warm.get("wall_ms") is not None
            else None,
            "tool_loop_wall_ms": tool.get("wall_ms"),
            "tool_loop_tools": len(tool.get("tools") or []),
            "tool_loop_llm_requests": tool.get("llm_requests"),
            "tool_loop_tool_ms": sum(
                float(t.get("duration_ms") or 0) for t in (tool.get("tools") or [])
            ),
            "stream_tokens": stream_tokens,
            "stream_wall_ms": stream.get("wall_ms"),
            "stream_event_span_ms": event_span,
            "stream_tokens_per_s": stream_tokens_per_s,
            "stream_chars_per_s": stream_chars_per_s,
            "stream_mock_request_ms": stream_mock_ms,
            "stream_tokens_per_s_mock_clock": stream_tokens_per_s_mock,
            "delay_250_wall_ms": delay.get("wall_ms"),
            "delay_delta_vs_warm_ms": delay_delta_ms,
            "peak_rss_kb": peak_rss_kb,
            "peak_rss_mb": round(peak_rss_kb / 1024.0, 2),
            "serve_startup_ms": serve_result.get("startup_ms"),
            "serve_peak_rss_mb": serve_result.get("peak_rss_mb"),
            "profile_total_bytes": final_disk["profile_total_bytes"],
            "db_bytes": final_disk["db_bytes"],
            "data_bytes": final_disk["data_bytes"],
            "log_bytes": final_disk["log_bytes"],
            "install_total_seconds": install_info.get("total_seconds") if install_info else None,
            "install_exec_ms": install_info.get("install_exec_ms") if install_info else None,
            "binary_bytes": binary_size,
            "binary_mb": round(binary_size / (1024 * 1024.0), 3) if binary_size else None,
        }

        latest = {
            "schema": 1,
            "harness": "opencode",
            "generated_at": utc_now(),
            "started_at": gen_start,
            "version": version,
            "binary": {
                "path": binary,
                "realpath": str(binary_path.resolve()) if binary_path.exists() else binary,
                "bytes": binary_size,
                "mb": round(binary_size / (1024 * 1024.0), 3) if binary_size else None,
                "sha256": binary_sha,
            },
            "measurement": {
                "mode": "standalone",
                "format": "json",
                "auto_approve": True,
                "isolated_profile": True,
                "mock_provider": "harness-analysis local OpenAI-compatible mock",
                "scenario_count": len(SCENARIOS),
                "timeout_seconds": args.timeout,
                "python": platform.python_version(),
                "platform": platform.platform(),
            },
            "github": github_meta(),
            "system": system_info(work),
            "install": install_info,
            "scenarios": scenarios,
            "scenario_errors": scenario_errors,
            "continuation": continuation,
            "serve": serve_result,
            "cli": cli_results,
            "disk": final_disk,
            "highlights": highlights,
            "raw_dir": rel_path(raw_dir),
            "workdir": str(work),
        }

        latest_path = out_dir / "latest.json"
        latest_path.write_text(
            json.dumps(latest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

        history_entry = {
            "timestamp": latest["generated_at"],
            "origin": latest["github"]["origin"],
            "run_id": latest["github"]["run_id"],
            "run_number": latest["github"]["run_number"],
            "run_url": latest["github"]["run_url"],
            "event": latest["github"]["event"],
            "sha": latest["github"]["sha"],
            "runner_name": latest["github"]["runner_name"],
            "runner_image": latest["github"]["runner_image"],
            "os": latest["system"]["os"],
            "arch": latest["system"]["arch"],
            "version": version,
            "binary_sha256": binary_sha,
            "binary_bytes": binary_size,
            "install_total_seconds": highlights["install_total_seconds"],
            "cold_wall_ms": highlights["cold_wall_ms"],
            "warm_wall_ms": highlights["warm_wall_ms"],
            "tool_loop_wall_ms": highlights["tool_loop_wall_ms"],
            "stream_tokens": highlights["stream_tokens"],
            "stream_tokens_per_s": highlights["stream_tokens_per_s"],
            "serve_startup_ms": highlights["serve_startup_ms"],
            "peak_rss_mb": highlights["peak_rss_mb"],
            "profile_total_bytes": highlights["profile_total_bytes"],
            "db_bytes": highlights["db_bytes"],
            "scenarios_passed": passed,
            "scenarios_total": len(scenarios),
            "all_ok": all_ok,
        }
        history_path = out_dir / "history.jsonl"
        with open(history_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(history_entry, ensure_ascii=False) + "\n")

        print(
            f"[summary] passed={passed}/{len(scenarios)} cold={highlights['cold_wall_ms']}ms "
            f"warm={highlights['warm_wall_ms']}ms serve={highlights['serve_startup_ms']}ms "
            f"stream={highlights['stream_tokens_per_s']} tok/s "
            f"profile={highlights['profile_total_bytes']}B",
            flush=True,
        )
        return 0 if all_ok else 1
    finally:
        try:
            mock.stop()
        except Exception:
            pass
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
