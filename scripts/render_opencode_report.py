#!/usr/bin/env python3
"""Render OPENCODE.md from the collected OpenCode benchmark results."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def esc(value: Any) -> str:
    if value is None:
        return "—"
    return str(value).replace("|", "\\|").replace("\n", " ")


def table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    for row in rows:
        lines.append("| " + " | ".join(esc(cell) for cell in row) + " |")
    return "\n".join(lines)


def fmt_int(value: Any) -> str:
    if value is None:
        return "—"
    try:
        return f"{int(round(float(value))):,}"
    except (TypeError, ValueError):
        return esc(value)


def fmt_ms(value: Any) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return esc(value)
    if abs(number) >= 1000:
        return f"{number:,.0f}"
    if abs(number) >= 100:
        return f"{number:,.1f}"
    return f"{number:,.1f}"


def fmt_sec(value: Any) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):.2f} s"
    except (TypeError, ValueError):
        return esc(value)


def fmt_bytes(value: Any) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return esc(value)
    if number < 1024:
        return f"{number:,.0f} B"
    if number < 1024 ** 2:
        return f"{number / 1024:,.1f} KiB"
    if number < 1024 ** 3:
        return f"{number / 1024 ** 2:,.2f} MiB"
    return f"{number / 1024 ** 3:,.2f} GiB"


def fmt_num(value: Any, digits: int = 1) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):,.{digits}f}"
    except (TypeError, ValueError):
        return esc(value)


def short_sha(value: Any) -> str:
    if not value:
        return "—"
    return f"`{str(value)[:12]}`"


def short_roles(roles: Any) -> str:
    if not isinstance(roles, list):
        return "—"
    initials = {"system": "s", "user": "u", "assistant": "a", "tool": "t"}
    return "".join(initials.get(str(r), "?") for r in roles)


def ts_label(value: Any) -> str:
    if not value:
        return "—"
    return str(value).replace("T", " ").replace("Z", " UTC")


def run_link(meta: dict[str, Any]) -> str:
    url = meta.get("run_url")
    if url:
        number = meta.get("run_number") or meta.get("run_id")
        return f"[run #{esc(number)}]({url})"
    return "local run"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--latest", default=str(ROOT / "results/opencode/latest.json"))
    parser.add_argument("--history", default=str(ROOT / "results/opencode/history.jsonl"))
    parser.add_argument("--out", default=str(ROOT / "OPENCODE.md"))
    args = parser.parse_args()

    latest_path = Path(args.latest)
    latest = json.loads(latest_path.read_text(encoding="utf-8"))
    history: list[dict[str, Any]] = []
    history_path = Path(args.history)
    if history_path.exists():
        for line in history_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except Exception:
                continue
            if isinstance(entry, dict):
                history.append(entry)

    scenarios: list[dict[str, Any]] = latest.get("scenarios") or []
    by_name = {s.get("name"): s for s in scenarios}
    g = latest.get("github") or {}
    sysinfo = latest.get("system") or {}
    install = latest.get("install") or {}
    serve = latest.get("serve") or {}
    cli = latest.get("cli") or []
    disk = latest.get("disk") or {}
    highlights = latest.get("highlights") or {}
    continuation = latest.get("continuation") or {}
    generation = latest.get("measurement") or {}
    version = latest.get("version") or "unknown"
    passed = int(highlights.get("scenarios_passed", sum(1 for s in scenarios if s.get("verified"))))
    total = int(highlights.get("scenarios_total", len(scenarios)))
    all_ok = bool(highlights.get("all_ok", passed == total and total > 0))
    binary = latest.get("binary") or {}
    generated = latest.get("generated_at") or ""
    status_text = "PASS" if all_ok else "FAIL"

    L: list[str] = []
    add = L.append

    add("# OpenCode — harness benchmark report")
    add("")
    add(
        f"**Status: {status_text}** ({passed}/{total} scenarios verified) · "
        f"**OpenCode {esc(version)}** · **{esc(sysinfo.get('os', 'unknown OS'))}** · "
        f"**{esc(sysinfo.get('arch', 'unknown arch'))}** · "
        f"**{run_link(g)}**"
    )
    add("")
    add(
        "Generated automatically by [`scripts/render_opencode_report.py`]"
        "(scripts/render_opencode_report.py) from "
        "[`results/opencode/latest.json`](results/opencode/latest.json). "
        f"Run timestamp: `{esc(generated)}` · origin: `{esc(g.get('origin'))}` · "
        f"event: `{esc(g.get('event'))}`."
    )
    add("")
    add(
        "This benchmark measures the **harness itself** — installation cost, process "
        "startup, request anatomy, tool-call round trips, streaming throughput, session "
        "continuation, server startup, CLI latency, memory, and disk footprint — against a "
        "deterministic local OpenAI-compatible mock provider. Model quality is out of scope."
    )
    add("")

    # ------------------------------------------------------------------ at a glance
    add("## At a glance")
    add("")
    install_note = "official installer"
    if install:
        install_note = (
            f"download {fmt_num(install.get('download_wall_ms'))} ms + "
            f"install {fmt_num(install.get('install_exec_ms'))} ms"
        )
        install_value = fmt_sec(install.get("total_seconds"))
    else:
        install_value = "— (no install.json)"
    cold = by_name.get("cold_simple") or {}
    warm = by_name.get("warm_simple") or {}
    tool = by_name.get("tool_loop") or {}
    stream = by_name.get("stream_512") or {}
    delay = by_name.get("delay_250") or {}
    tool_ms = sum(float(t.get("duration_ms") or 0) for t in (tool.get("tools") or []))
    glance_rows = [
        [
            "Installer end-to-end",
            install_value,
            install_note,
        ],
        [
            "Installed binary",
            f"{fmt_num(binary.get('mb'), 2)} MB",
            f"sha256 {short_sha(binary.get('sha256') or install.get('sha256'))}",
        ],
        [
            "Cold `opencode run`",
            f"{fmt_ms(cold.get('wall_ms'))} ms",
            f"fresh profile · {cold.get('llm_requests', '—')} LLM requests · exit {cold.get('exit_code', '—')}",
        ],
        [
            "Warm `opencode run`",
            f"{fmt_ms(warm.get('wall_ms'))} ms",
            "same profile, new session",
        ],
        [
            "Tool loop",
            f"{fmt_ms(tool.get('wall_ms'))} ms",
            f"{len(tool.get('tools') or [])} tool calls ({fmt_ms(tool_ms)} ms in tools) · "
            f"{tool.get('main_requests', '—')} main LLM turns",
        ],
        [
            "Streaming 512 tokens",
            f"{fmt_num(highlights.get('stream_tokens_per_s'))} tok/s",
            f"event span {fmt_ms(stream.get('event_span_ms'))} ms · "
            f"{fmt_num(highlights.get('stream_chars_per_s'))} chars/s",
        ],
        [
            "Injected 250 ms model delay",
            f"{fmt_ms(delay.get('wall_ms'))} ms wall",
            f"delta vs warm simple: {fmt_num(highlights.get('delay_delta_vs_warm_ms'))} ms",
        ],
        [
            "`opencode serve` startup",
            f"{fmt_ms(serve.get('startup_ms'))} ms",
            f"to HTTP 200 `/api/info` · {fmt_num(serve.get('peak_rss_mb'))} MB RSS",
        ],
        [
            "Peak child RSS",
            f"{fmt_num(highlights.get('peak_rss_mb'))} MB",
            "max of wait4 `ru_maxrss` and sampled process tree",
        ],
        [
            "Profile footprint",
            fmt_bytes(highlights.get('profile_total_bytes')),
            f"data {fmt_bytes(highlights.get('data_bytes'))} · "
            f"DB {fmt_bytes(highlights.get('db_bytes'))} · "
            f"logs {fmt_bytes(highlights.get('log_bytes'))}",
        ],
    ]
    add(table(["Metric", "Value", "Notes"], glance_rows))
    add("")

    # ------------------------------------------------------------------ environment
    add("## Environment")
    add("")
    env_rows = [
        ["GitHub Actions", "yes" if g.get("origin") == "github-actions" else "no (local run)"],
        ["Workflow run", f"{run_link(g)} — {esc(g.get('workflow') or '—')}"],
        ["Event / ref", f"{esc(g.get('event'))} / {esc(g.get('ref') or '—')}"],
        ["Commit", short_sha(g.get("sha")) if g.get("sha") else "—"],
        ["Repository", f"[{esc(g.get('repository'))}]({g.get('repo_url')})" if g.get("repo_url") else esc(g.get("repository"))],
        ["Runner", f"{esc(g.get('runner_name') or 'local host')} · {esc(g.get('runner_image') or '—')} "
                   f"{esc(g.get('runner_image_version') or '')}".strip()],
        ["Runner OS / arch", f"{esc(g.get('runner_os') or '—')} / {esc(g.get('runner_arch') or '—')}"],
        ["Operating system", f"{esc(sysinfo.get('os'))} ({esc(sysinfo.get('kernel'))})"],
        ["Architecture", esc(sysinfo.get("arch"))],
        ["CPU", f"{esc(sysinfo.get('cpu_model'))} · {esc(sysinfo.get('cpu_count'))} logical CPUs"],
        ["Memory", fmt_bytes(sysinfo.get("memory_total_bytes"))],
        ["Disk (sandbox filesystem)", f"{fmt_bytes(sysinfo.get('filesystem_free_bytes'))} free of "
                                     f"{fmt_bytes(sysinfo.get('filesystem_total_bytes'))}"],
        ["Python", esc(generation.get("python") or sysinfo.get("python"))],
        ["OpenCode version", esc(version)],
        ["Binary", f"`{esc(binary.get('realpath') or binary.get('path'))}` · "
                   f"{fmt_num(binary.get('mb'), 2)} MB · sha256 {short_sha(binary.get('sha256'))}"],
        ["Headless invocation", "`opencode run --standalone --format json --auto`"],
        ["Isolated profile", "yes — temp HOME and XDG dirs, global config/plugins/auth excluded"],
    ]
    add(table(["Field", "Value"], env_rows))
    add("")

    # ------------------------------------------------------------------ install
    add("## Install measurement")
    add("")
    if install:
        inst_rows = [
            ["Installer URL", f"`{esc(install.get('installer', {}).get('url'))}`"],
            ["Script download", f"HTTP {install.get('installer', {}).get('http_code')} · "
                                f"{fmt_bytes(install.get('installer', {}).get('script_bytes'))} · "
                                f"{fmt_ms(install.get('installer', {}).get('download_ms'))} ms "
                                f"(curl total; connect {fmt_ms(install.get('installer', {}).get('connect_ms'))} ms, "
                                f"TTFB {fmt_ms(install.get('installer', {}).get('starttransfer_ms'))} ms)"],
            ["Download wall time", f"{fmt_ms(install.get('download_wall_ms'))} ms"],
            ["Installer execution", f"{fmt_ms(install.get('install_exec_ms'))} ms"],
            ["Total install", f"{fmt_ms(install.get('total_ms'))} ms ({fmt_sec(install.get('total_seconds'))})"],
            ["Version reported", f"`{esc(install.get('version'))}` (`{esc(install.get('version_raw'))}`)"],
            ["Binary path", f"`{esc(install.get('binary_path'))}` → `{esc(install.get('binary_realpath'))}`"],
            ["Binary size", f"{fmt_int(install.get('binary_bytes'))} bytes ({fmt_num(install.get('binary_mb'), 3)} MB)"],
            ["SHA-256", f"`{esc(install.get('sha256'))}`"],
            ["Installer log", f"{fmt_int(install.get('installer_log_bytes'))} bytes (tail below)"],
        ]
        add(table(["Install metric", "Value"], inst_rows))
        add("")
        tail = install.get("installer_log_tail") or []
        if tail:
            add("<details><summary>Installer log tail</summary>")
            add("")
            add("```text")
            for line in tail:
                add(str(line))
            add("```")
            add("")
            add("</details>")
            add("")
    else:
        add("No `results/opencode/install.json` was found for this run. Run "
            "[`benchmarks/opencode/install.sh`](benchmarks/opencode/install.sh) first.")
        add("")

    # ------------------------------------------------------------------ scenarios
    add("## Headless `opencode run` scenarios")
    add("")
    scenario_rows: list[list[Any]] = []
    for s in scenarios:
        usage = s.get("usage") or {}
        trace = s.get("requests") or []
        first = s.get("first_request_ms")
        first_main = s.get("first_main_request_ms")
        if first is not None and first_main is not None:
            first_cell = f"{fmt_ms(first)} / {fmt_ms(first_main)}"
        else:
            first_cell = "—"
        scenario_rows.append(
            [
                f"`{esc(s.get('name'))}`",
                s.get("exit_code"),
                "yes" if s.get("verified") else "NO",
                fmt_ms(s.get("wall_ms")),
                first_cell,
                f"{s.get('llm_requests', len(trace))} / {s.get('title_requests', '—')} / "
                f"{s.get('main_requests', '—')}",
                f"{fmt_int(usage.get('input_tokens'))} / {fmt_int(usage.get('output_tokens'))}",
                len(s.get("tools") or []),
                fmt_num(s.get("peak_rss_mb")),
                fmt_ms(s.get("event_span_ms")),
            ]
        )
    add(table(
        [
            "Scenario", "Exit", "Verified", "Wall (ms)", "First req / first main (ms)",
            "LLM reqs (all/title/main)", "Tokens in / out", "Tools", "Peak RSS (MB)",
            "Event span (ms)",
        ],
        scenario_rows,
    ))
    add("")
    add("Verification details:")
    add("")
    for s in scenarios:
        add(f"- `{esc(s.get('name'))}` — {esc(s.get('verify_detail'))}")
        if s.get("error"):
            add(f"  - error: `{esc(s.get('error'))}`")
    if continuation.get("checked"):
        if continuation.get("same_session"):
            sess = "same session ID"
        else:
            sess = "session ID comparison inconclusive"
        add(
            f"- Session continuation: {sess}; mock context carried `ALPHA`="
            f"{continuation.get('history_carried_alpha')}"
        )
    add("")
    add(
        "`Wall` is parent wall-clock from spawn to `wait4` reap, including the private "
        "standalone server startup, title-generation call, main call, and streamed output. "
        "`Tokens in/out` are sums reported by OpenCode from mock usage chunks; prompt tokens "
        "are an estimate (`request body bytes / 4`), not tokenizer-exact. `Event span` is "
        "the spread of OpenCode JSON event timestamps."
    )
    add("")

    # ------------------------------------------------------------------ request traces
    add("### Request anatomy")
    add("")
    add(
        "Every fresh headless session produces a title-generation request and one or more "
        "main agent requests. Tool turns replay the full transcript each call."
    )
    add("")
    for trace_name in ("cold_simple", "tool_loop", "continue_2"):
        s = by_name.get(trace_name)
        if not s or not s.get("requests"):
            continue
        add(f"**`{trace_name}`** — {len(s['requests'])} recorded request(s)")
        add("")
        rows: list[list[Any]] = []
        for req in s["requests"]:
            note_bits = []
            if req.get("scenario_tag"):
                note_bits.append(str(req.get("scenario_tag")))
            if req.get("tool_call"):
                note_bits.append(f"tool→{req.get('tool_call')}")
            if req.get("assistant_contains_alpha"):
                note_bits.append("history has ALPHA")
            if req.get("injected_delay_ms"):
                note_bits.append(f"sleep {req.get('injected_delay_ms')} ms")
            rows.append(
                [
                    req.get("n"),
                    req.get("kind"),
                    fmt_ms(req.get("offset_ms")),
                    fmt_ms(req.get("duration_ms")),
                    fmt_ms(req.get("ttfb_ms")),
                    fmt_int(req.get("body_bytes")),
                    f"{req.get('messages', '—')} ({short_roles(req.get('roles'))})",
                    req.get("tool_results"),
                    req.get("tools_sent"),
                    "yes" if req.get("stream") else "no",
                    req.get("stream_chunks"),
                    fmt_int(req.get("out_tokens")),
                    " · ".join(note_bits) or "—",
                ]
            )
        add(table(
            [
                "Req", "Kind", "Offset (ms)", "Duration (ms)", "TTFB (ms)", "Body (B)",
                "Msgs (roles)", "Tool results", "Tools offered", "Stream", "SSE events",
                "Out tok", "Notes",
            ],
            rows,
        ))
        add("")

    # ------------------------------------------------------------------ tools
    add("## Tool execution")
    add("")
    tool_rows: list[list[Any]] = []
    for s in scenarios:
        for t in s.get("tools") or []:
            tool_rows.append(
                [
                    f"`{esc(s.get('name'))}`",
                    f"`{esc(t.get('tool'))}`",
                    esc(t.get("status")),
                    fmt_ms(t.get("duration_ms")),
                    "`" + esc(json.dumps(t.get("input"), ensure_ascii=False))[:180] + "`",
                    esc(t.get("output_preview")),
                ]
            )
    if tool_rows:
        add(table(["Scenario", "Tool", "Status", "Duration (ms)", "Input", "Output preview"], tool_rows))
    else:
        add("No tool-use events were recorded in this run.")
    tool_extra = tool.get("extra") or {}
    if tool_extra:
        add("")
        add(
            f"File assertion: `mock_output.txt` exists={tool_extra.get('file_exists')}, "
            f"bytes={tool_extra.get('file_bytes')}, content_ok={tool_extra.get('file_content_ok')}; "
            f"tool sequence ok={tool_extra.get('tool_sequence_ok')}."
        )
    add("")

    # ------------------------------------------------------------------ token accounting
    add("## Token accounting")
    add("")
    token_rows: list[list[Any]] = []
    for s in scenarios:
        usage = s.get("usage") or {}
        token_rows.append(
            [
                f"`{esc(s.get('name'))}`",
                fmt_int(usage.get("input_tokens")),
                fmt_int(usage.get("output_tokens")),
                fmt_int(usage.get("reasoning_tokens")),
                f"{fmt_int(usage.get('cache_read_tokens'))} / {fmt_int(usage.get('cache_write_tokens'))}",
                fmt_num(usage.get("cost"), 4),
                fmt_int(s.get("mock_prompt_tokens_est")),
                fmt_int(s.get("mock_out_tokens")),
                fmt_int(s.get("mock_body_bytes")),
                fmt_int(s.get("mock_response_bytes")),
            ]
        )
    add(table(
        [
            "Scenario", "Input tok", "Output tok", "Reasoning tok", "Cache read / write",
            "Cost", "Mock prompt tok", "Mock completion tok", "Request body (B)",
            "Response body (B)",
        ],
        token_rows,
    ))
    add("")
    add(
        "`Input tok` / `Output tok` come from OpenCode's `step_finish` token accounting "
        "(mock-scripted usage). `Mock prompt tok` and `Mock completion tok` are the raw "
        "usage chunks sent by the provider. Mock prices are zero, so reported cost is 0."
    )
    add("")

    # ------------------------------------------------------------------ streaming & latency
    add("## Streaming and latency")
    add("")
    stream_usage = (stream.get("usage") or {})
    stream_requests = [r for r in (stream.get("requests") or []) if r.get("kind") == "main"]
    stream_main = stream_requests[0] if stream_requests else {}
    delay_requests = [r for r in (delay.get("requests") or []) if r.get("kind") == "main"]
    delay_main = delay_requests[0] if delay_requests else {}
    add(table(
        ["Measurement", "Stream (512 tokens)", "Injected 250 ms delay"],
        [
            ["Wall (ms)", fmt_ms(stream.get("wall_ms")), fmt_ms(delay.get("wall_ms"))],
            ["Event span (ms)", fmt_ms(stream.get("event_span_ms")), fmt_ms(delay.get("event_span_ms"))],
            ["First request (ms)", fmt_ms(stream.get("first_request_ms")), fmt_ms(delay.get("first_request_ms"))],
            ["Main request duration, mock side (ms)", fmt_ms(stream_main.get("duration_ms")),
             fmt_ms(delay_main.get("duration_ms"))],
            ["Output tokens", fmt_int(stream_usage.get("output_tokens")), fmt_int((delay.get("usage") or {}).get("output_tokens"))],
            ["Tokens/s (event clock)", fmt_num(highlights.get("stream_tokens_per_s"), 1), "—"],
            ["Tokens/s (mock request clock)", fmt_num(highlights.get("stream_tokens_per_s_mock_clock"), 1), "—"],
            ["Chars/s (event clock)", fmt_num(highlights.get("stream_chars_per_s"), 1), "—"],
            ["Mock response bytes", fmt_int(stream.get("mock_response_bytes")), fmt_int(delay.get("mock_response_bytes"))],
            ["Injected sleep (ms)", "—", fmt_int(delay_main.get("injected_delay_ms"))],
        ],
    ))
    add("")
    add(
        f"Latency sanity check: `delay_250` wall minus `warm_simple` wall = "
        f"{fmt_num(highlights.get('delay_delta_vs_warm_ms'))} ms for an injected 250 ms "
        "provider sleep; the remainder is run-to-run noise."
    )
    add("")

    # ------------------------------------------------------------------ CLI
    add("## CLI command latency")
    add("")
    if cli:
        cli_rows: list[list[Any]] = []
        for c in cli:
            cli_rows.append(
                [
                    f"`opencode {esc(c.get('command'))}`",
                    c.get("exit_code"),
                    fmt_ms(c.get("wall_ms")),
                    fmt_num(c.get("peak_rss_mb")),
                    fmt_int(c.get("stdout_bytes")),
                    "yes" if c.get("verified") else ("n/a" if c.get("verified") is None else "NO"),
                    esc(c.get("stdout_preview")),
                ]
            )
        add(table(
            ["Command", "Exit", "Wall (ms)", "Peak RSS (MB)", "stdout (B)", "Verified", "stdout preview"],
            cli_rows,
        ))
    else:
        add("No CLI command measurements were recorded.")
    add("")

    # ------------------------------------------------------------------ serve
    add("## `opencode serve` API")
    add("")
    if serve:
        serve_rows = [
            ["Command", f"`{esc(serve.get('command'))}`"],
            ["Ready", "yes" if serve.get("ready") else "NO"],
            ["Startup to HTTP 200 `/api/info`", f"{fmt_ms(serve.get('startup_ms'))} ms"],
            ["HTTP status", serve.get("http_status")],
            ["RSS while serving", f"{fmt_num(serve.get('peak_rss_mb'))} MB "
                                  f"(VmRSS {fmt_int(serve.get('rss_kb'))} KiB, VmHWM {fmt_int(serve.get('hwm_kb'))} KiB, "
                                  f"tree sampled {fmt_int(serve.get('tree_peak_rss_kb'))} KiB)"],
            ["Terminated cleanly (SIGTERM)", "yes" if serve.get("terminated_cleanly") else "no"],
            ["Exit code after shutdown", serve.get("exit_code")],
            ["API info keys", ", ".join(f"`{esc(k)}`" for k in (serve.get("api_info_keys") or [])) or "—"],
        ]
        if serve.get("error"):
            serve_rows.append(["Error", f"`{esc(serve.get('error'))}`"])
        add(table(["Serve metric", "Value"], serve_rows))
        add("")
        if serve.get("api_info_preview"):
            add("`GET /api/info` response (truncated to 1,800 chars):")
            add("")
            add("```json")
            add(str(serve.get("api_info_preview")))
            add("```")
            add("")
        if serve.get("stderr_preview") or serve.get("stdout_preview"):
            add(
                f"Process logs: stdout `{esc(serve.get('stdout_preview'))}` · "
                f"stderr `{esc(serve.get('stderr_preview'))}`"
            )
            add("")
    else:
        add("The serve benchmark did not produce a result.")
        add("")

    # ------------------------------------------------------------------ disk
    add("## Disk footprint")
    add("")
    total_profile = disk.get("profile_total_bytes") or 0
    disk_rows: list[list[Any]] = []
    for label, key in [
        ("Profile total", "profile_total_bytes"),
        ("Data dir", "data_bytes"),
        ("Database files", "db_bytes"),
        ("Logs", "log_bytes"),
        ("Cache dir", "cache_bytes"),
        ("Config dir", "config_bytes"),
        ("State dir", "state_bytes"),
        ("Workspace", "workspace_bytes"),
    ]:
        value = disk.get(key) or 0
        share = f"{100.0 * value / total_profile:.1f}%" if total_profile and key != "workspace_bytes" else "—"
        disk_rows.append([label, fmt_int(value), fmt_bytes(value), share])
    add(table(["Component", "Bytes", "Human", "Share of profile"], disk_rows))
    add("")
    add(
        f"Sandbox profile file count: {fmt_int(disk.get('profile_files'))}; "
        f"workspace file count: {fmt_int(disk.get('workspace_files'))}. "
        "Paths are inside the temporary isolated HOME and are deleted after the run."
    )
    add("")
    top_files = disk.get("top_profile_files") or []
    if top_files:
        add("Largest files in the isolated profile:")
        add("")
        add(table(
            ["Relative path", "Bytes", "KiB"],
            [
                [f"`{esc(f.get('path'))}`", fmt_int(f.get("bytes")),
                 fmt_num(float(f.get("bytes") or 0) / 1024.0, 1)]
                for f in top_files[:12]
            ],
        ))
        add("")

    # ------------------------------------------------------------------ history
    add("## Run history")
    add("")
    current_key = (latest.get("generated_at"), g.get("run_id"))
    history_rows: list[list[Any]] = []
    if history:
        for h in history:
            link = (
                f"[run #{esc(h.get('run_number') or h.get('run_id'))}]({h.get('run_url')})"
                if h.get("run_url")
                else "local"
            )
            marker = " ← this report" if (h.get("timestamp"), h.get("run_id")) == current_key else ""
            history_rows.append(
                [
                    ts_label(h.get("timestamp")),
                    f"{link}{marker}",
                    f"`{esc(h.get('version') or '—')}`",
                    f"{esc(h.get('runner_name') or 'local')} / {esc(h.get('arch') or '—')}",
                    fmt_ms(h.get("cold_wall_ms")),
                    fmt_ms(h.get("warm_wall_ms")),
                    fmt_ms(h.get("tool_loop_wall_ms")),
                    fmt_num(h.get("stream_tokens_per_s")),
                    fmt_ms(h.get("serve_startup_ms")),
                    fmt_num(h.get("peak_rss_mb")),
                    f"{h.get('scenarios_passed', '—')}/{h.get('scenarios_total', '—')}",
                ]
            )
    else:
        history_rows.append(
            [
                ts_label(latest.get("generated_at")),
                run_link(g),
                f"`{esc(version)}`",
                f"{esc(g.get('runner_name') or 'local')} / {esc(sysinfo.get('arch'))}",
                fmt_ms(cold.get("wall_ms")),
                fmt_ms(warm.get("wall_ms")),
                fmt_ms(tool.get("wall_ms")),
                fmt_num(highlights.get("stream_tokens_per_s")),
                fmt_ms(serve.get("startup_ms")),
                fmt_num(highlights.get("peak_rss_mb")),
                f"{passed}/{total}",
            ]
        )
    add(table(
        [
            "Generated (UTC)", "Run", "OpenCode", "Runner / arch", "Cold (ms)", "Warm (ms)",
            "Tool loop (ms)", "Stream (tok/s)", "Serve startup (ms)", "Peak RSS (MB)",
            "Scenarios",
        ],
        history_rows,
    ))
    add("")
    add(
        "History grows once per benchmark run via "
        "[`results/opencode/history.jsonl`](results/opencode/history.jsonl); the workflow "
        "commits the new entry and regenerated report."
    )
    add("")

    # ------------------------------------------------------------------ methodology
    add("## Methodology and limits")
    add("")
    add(
        "- **Mock provider, no model variance.** A deterministic localhost "
        "OpenAI-compatible server (`benchmarks/opencode/mock_provider.py`) scripts replies, "
        "tool calls, and SSE token chunks. The project config points a custom provider "
        "`mock/mock-model` at it through `@opencode/ai/providers/openai-compatible`; a dummy "
        "`MOCK_API_KEY` satisfies the provider env requirement."
    )
    add(
        "- **Isolated profile.** Each run uses a fresh temporary `HOME`, "
        "`XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME`, `XDG_STATE_HOME`, and "
        "`TMPDIR`, so global plugins, skills, MCP servers, and stored auth do not affect "
        "results or appear in the report."
    )
    add(
        "- **Process accounting.** Every child is spawned in its own session and reaped with "
        "`os.wait4`, yielding exact wall time, user/system CPU, `ru_maxrss`, page faults, "
        "and context switches. A sampler also walks the process tree every 20 ms; reported "
        "peak RSS is the larger of `ru_maxrss` and sampled tree RSS."
    )
    add(
        "- **Headless-only.** Scenarios use non-interactive `opencode run --standalone "
        "--format json --auto`; TUI startup and interactive key handling are not measured. "
        "`--standalone` runs a private server per invocation, so shared background-service "
        "startup is intentionally excluded."
    )
    add(
        "- **Tool loop.** The mock requests `write` then `read` on `mock_output.txt`; the "
        "suite asserts the file content equals `hello from mock\\n`, both tool events "
        "complete, and the final reply is `TOOL_OK`."
    )
    add(
        "- **Session continuity.** `continue_2` uses `--continue`; the mock only replies "
        "`ALPHA BETA` if the request transcript already carries the previous assistant "
        "message containing `ALPHA`. The suite also compares OpenCode session IDs."
    )
    add(
        "- **Streaming numbers.** SSE chunks carry `tok ` 512 times. Throughput uses the "
        "OpenCode event-timestamp span and the mock's server-side main-request duration; "
        "both include harness transport/parse overhead and are not a real network or GPU "
        "benchmark."
    )
    add(
        "- **Hardware sensitivity.** Absolute timings depend on the runner's CPU, kernel, "
        "and load. GitHub-hosted `ubuntu-latest` runner generations change over time; use "
        "this report for protocol/overhead shape and trend comparison, not as a universal "
        "speed ranking."
    )
    add(
        "- **No external model calls.** Tests run against localhost only; no paid API keys "
        "are needed and no prompt data leaves the runner."
    )
    add("")

    # ------------------------------------------------------------------ links
    add("## Links and raw data")
    add("")
    links = [
        ("Latest results JSON", "results/opencode/latest.json"),
        ("Run history JSONL", "results/opencode/history.jsonl"),
        ("Install metrics JSON", "results/opencode/install.json"),
        ("Measure script", "benchmarks/opencode/measure.py"),
        ("Mock provider", "benchmarks/opencode/mock_provider.py"),
        ("Install script", "benchmarks/opencode/install.sh"),
        ("Report renderer", "scripts/render_opencode_report.py"),
        ("Workflow", ".github/workflows/opencode.yml"),
        ("Project README", "README.md"),
    ]
    for label, rel in links:
        add(f"- [{label}]({rel})")
    if g.get("run_url"):
        add(f"- [This GitHub Actions run]({g.get('run_url')})")
    if g.get("workflow_url"):
        add(f"- [Workflow runs]({g.get('workflow_url')})")
    raw_dir = latest.get("raw_dir")
    if raw_dir:
        add(
            f"- Raw per-scenario events and mock request logs: `{esc(raw_dir)}/` "
            "(uploaded as a workflow artifact, not committed)"
        )
    add("")
    add("---")
    add("")
    add(
        f"*Generated {ts_label(generated)} by `scripts/render_opencode_report.py` "
        f"for [HarnessAnalysis]({g.get('repo_url') or 'https://github.com/ribauderie/HarnessAnalysis'}).*"
    )
    add("")

    Path(args.out).write_text("\n".join(L), encoding="utf-8")
    print(f"wrote {args.out} ({len(L)} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
