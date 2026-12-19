# OpenCode — harness benchmark report

**Status: PASS** (7/7 scenarios verified) · **OpenCode 2.6.4** · **Ubuntu 26.04.1 LTS** · **aarch64** · **local run**

Generated automatically by [`scripts/render_opencode_report.py`](scripts/render_opencode_report.py) from [`results/opencode/latest.json`](results/opencode/latest.json). Run timestamp: `2026-12-19T15:42:55Z` · origin: `local` · event: `local`.

This benchmark measures the **harness itself** — installation cost, process startup, request anatomy, tool-call round trips, streaming throughput, session continuation, server startup, CLI latency, memory, and disk footprint — against a deterministic local OpenAI-compatible mock provider. Model quality is out of scope.

## At a glance

| Metric | Value | Notes |
|---|---|---|
| Installer end-to-end | 176.55 s | download 608.4 ms + install 175,944.6 ms |
| Installed binary | 251.74 MB | sha256 `a1cff60557f9` |
| Cold `opencode run` | 12,802 ms | fresh profile · 2 LLM requests · exit 0 |
| Warm `opencode run` | 9,761 ms | same profile, new session |
| Tool loop | 5,924 ms | 2 tool calls (102.0 ms in tools) · 3 main LLM turns |
| Streaming 512 tokens | 1,882.3 tok/s | event span 272.0 ms · 7,525.7 chars/s |
| Injected 250 ms model delay | 5,280 ms wall | delta vs warm simple: -4,480.6 ms |
| `opencode serve` startup | 1,174 ms | to HTTP 200 `/api/info` · 132.7 MB RSS |
| Peak child RSS | 495.9 MB | max of wait4 `ru_maxrss` and sampled process tree |
| Profile footprint | 1.32 MiB | data 1.32 MiB · DB 1.26 MiB · logs 56.6 KiB |

## Environment

| Field | Value |
|---|---|
| GitHub Actions | no (local run) |
| Workflow run | local run — — |
| Event / ref | local / — |
| Commit | — |
| Repository | [ribauderie/HarnessAnalysis](https://github.com/ribauderie/HarnessAnalysis) |
| Runner | local host · — |
| Runner OS / arch | — / — |
| Operating system | Ubuntu 26.04.1 LTS (6.17.0-PRoot-Distro) |
| Architecture | aarch64 |
| CPU | 0 · 8 logical CPUs |
| Memory | 7.49 GiB |
| Disk (sandbox filesystem) | 158.85 GiB free of 223.92 GiB |
| Python | 3.14.4 |
| OpenCode version | 2.6.4 |
| Binary | `/tmp/opencode-install-home/.opencode/bin/opencode` · 251.74 MB · sha256 `a1cff60557f9` |
| Headless invocation | `opencode run --standalone --format json --auto` |
| Isolated profile | yes — temp HOME and XDG dirs, global config/plugins/auth excluded |

## Install measurement

| Install metric | Value |
|---|---|
| Installer URL | `https://opencode.ai/install` |
| Script download | HTTP 200 · 18.5 KiB · 356.3 ms (curl total; connect 157.7 ms, TTFB 332.8 ms) |
| Download wall time | 608.4 ms |
| Installer execution | 175,945 ms |
| Total install | 176,553 ms (176.55 s) |
| Version reported | `2.6.4` (`opencode v2.6.4`) |
| Binary path | `/tmp/opencode-install-home/.opencode/bin/opencode` → `/tmp/opencode-install-home/.opencode/bin/opencode` |
| Binary size | 263,965,688 bytes (251.737 MB) |
| SHA-256 | `a1cff60557f9e7d24bf25be40f791d8ce7f588a741b18fe30878dca33558ace0` |
| Installer log | 119,979 bytes (tail below) |

<details><summary>Installer log tail</summary>

```text
Installed version: 2.4.5.
Installing opencode version: 2.6.4
#=#=#
##O#-#
▄
█▀▀█ █▀▀█ █▀▀█ █▀▀▄ █▀▀▀ █▀▀█ █▀▀█ █▀▀█
█░░█ █░░█ █▀▀▀ █░░█ █░░░ █░░█ █░░█ █▀▀▀
▀▀▀▀ █▀▀▀ ▀▀▀▀ ▀  ▀ ▀▀▀▀ ▀▀▀▀ ▀▀▀▀ ▀▀▀▀
OpenCode includes free models, to start:
cd <project>  # Open directory
opencode      # Run command
For more information visit https://opencode.ai/docs
```

</details>

## Headless `opencode run` scenarios

| Scenario | Exit | Verified | Wall (ms) | First req / first main (ms) | LLM reqs (all/title/main) | Tokens in / out | Tools | Peak RSS (MB) | Event span (ms) |
|---|---|---|---|---|---|---|---|---|---|
| `cold_simple` | 0 | yes | 12,802 | 10,830 / 11,841 | 2 / 1 / 1 | 6,633 / 1 | 0 | 495.9 | 56.0 |
| `warm_simple` | 0 | yes | 9,761 | 9,039 / 9,216 | 2 / 1 / 1 | 6,633 / 1 | 0 | 345.1 | 45.0 |
| `tool_loop` | 0 | yes | 5,924 | 5,040 / 5,159 | 4 / 1 / 3 | 20,180 / 17 | 2 | 376.3 | 361.0 |
| `stream_512` | 0 | yes | 5,228 | 4,396 / 4,510 | 2 / 1 / 1 | 6,638 / 512 | 0 | 368.5 | 272.0 |
| `delay_250` | 0 | yes | 5,280 | 4,438 / 4,571 | 2 / 1 / 1 | 6,634 / 1 | 0 | 363.1 | 45.0 |
| `continue_1` | 0 | yes | 5,030 | 4,472 / 4,580 | 2 / 1 / 1 | 6,639 / 1 | 0 | 358.1 | 40.0 |
| `continue_2` | 0 | yes | 4,916 | 4,362 / 4,362 | 1 / 0 / 1 | 6,673 / 2 | 0 | 359.5 | 52.0 |

Verification details:

- `cold_simple` — reply='PONG'
- `warm_simple` — reply='PONG'
- `tool_loop` — reply='TOOL_OK', file=ok, tools=['write', 'read']
- `stream_512` — tokens=512, chars=2047, match=True
- `delay_250` — reply='PONG'
- `continue_1` — reply='ALPHA'
- `continue_2` — reply='ALPHA BETA', history_ok=True
- Session continuation: same session ID; mock context carried `ALPHA`=True

`Wall` is parent wall-clock from spawn to `wait4` reap, including the private standalone server startup, title-generation call, main call, and streamed output. `Tokens in/out` are sums reported by OpenCode from mock usage chunks; prompt tokens are an estimate (`request body bytes / 4`), not tokenizer-exact. `Event span` is the spread of OpenCode JSON event timestamps.

### Request anatomy

Every fresh headless session produces a title-generation request and one or more main agent requests. Tool turns replay the full transcript each call.

**`cold_simple`** — 2 recorded request(s)

| Req | Kind | Offset (ms) | Duration (ms) | TTFB (ms) | Body (B) | Msgs (roles) | Tool results | Tools offered | Stream | SSE events | Out tok | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | title | 10,830 | 17.1 | 10.1 | 2,145 | 2 (su) | 0 | 0 | yes | 3 | 2 | [bench:simple] |
| 2 | main | 11,841 | 11.6 | 2.0 | 26,533 | 2 (su) | 0 | 12 | yes | 4 | 1 | [bench:simple] |

**`tool_loop`** — 4 recorded request(s)

| Req | Kind | Offset (ms) | Duration (ms) | TTFB (ms) | Body (B) | Msgs (roles) | Tool results | Tools offered | Stream | SSE events | Out tok | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | title | 5,040 | 2.8 | 0.9 | 2,218 | 2 (su) | 0 | 0 | yes | 3 | 2 | [bench:tool] |
| 2 | main | 5,159 | 13.7 | 2.5 | 26,606 | 2 (su) | 0 | 12 | yes | 4 | 8 | [bench:tool] · tool→write |
| 3 | main | 5,360 | 7.4 | 1.9 | 26,916 | 4 (suat) | 1 | 12 | yes | 4 | 8 | [bench:tool] · tool→read |
| 4 | main | 5,511 | 5.4 | 4.0 | 27,202 | 6 (suatat) | 2 | 12 | yes | 3 | 1 | [bench:tool] |

**`continue_2`** — 1 recorded request(s)

| Req | Kind | Offset (ms) | Duration (ms) | TTFB (ms) | Body (B) | Msgs (roles) | Tool results | Tools offered | Stream | SSE events | Out tok | Notes |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | main | 4,362 | 4.2 | 1.9 | 26,694 | 4 (suau) | 0 | 12 | yes | 3 | 2 | [bench:continue:2] · history has ALPHA |

## Tool execution

| Scenario | Tool | Status | Duration (ms) | Input | Output preview |
|---|---|---|---|---|---|
| `tool_loop` | `write` | completed | 54.0 | `{"path": "mock_output.txt", "content": "hello from mock\n"}` | Created file successfully: mock_output.txt |
| `tool_loop` | `read` | completed | 48.0 | `{"path": "mock_output.txt"}` | Read file mock_output.txt, lines 1-1 1: hello from mock |

File assertion: `mock_output.txt` exists=True, bytes=16, content_ok=True; tool sequence ok=True.

## Token accounting

| Scenario | Input tok | Output tok | Reasoning tok | Cache read / write | Cost | Mock prompt tok | Mock completion tok | Request body (B) | Response body (B) |
|---|---|---|---|---|---|---|---|---|---|
| `cold_simple` | 6,633 | 1 | 0 | 0 / 0 | 0.0000 | 7,169 | 3 | 28,678 | 1,501 |
| `warm_simple` | 6,633 | 1 | 0 | 0 / 0 | 0.0000 | 7,169 | 3 | 28,678 | 1,501 |
| `tool_loop` | 20,180 | 17 | 0 | 0 / 0 | 0.0000 | 20,734 | 19 | 82,942 | 3,411 |
| `stream_512` | 6,638 | 512 | 0 | 0 / 0 | 0.0000 | 7,179 | 514 | 28,718 | 107,587 |
| `delay_250` | 6,634 | 1 | 0 | 0 / 0 | 0.0000 | 7,171 | 3 | 28,684 | 1,297 |
| `continue_1` | 6,639 | 1 | 0 | 0 / 0 | 0.0000 | 7,181 | 3 | 28,730 | 1,298 |
| `continue_2` | 6,673 | 2 | 0 | 0 / 0 | 0.0000 | 6,673 | 2 | 26,694 | 651 |

`Input tok` / `Output tok` come from OpenCode's `step_finish` token accounting (mock-scripted usage). `Mock prompt tok` and `Mock completion tok` are the raw usage chunks sent by the provider. Mock prices are zero, so reported cost is 0.

## Streaming and latency

| Measurement | Stream (512 tokens) | Injected 250 ms delay |
|---|---|---|
| Wall (ms) | 5,228 | 5,280 |
| Event span (ms) | 272.0 | 45.0 |
| First request (ms) | 4,396 | 4,438 |
| Main request duration, mock side (ms) | 284.0 | 255.6 |
| Output tokens | 512 | 1 |
| Tokens/s (event clock) | 1,882.3 | — |
| Tokens/s (mock request clock) | 1,802.8 | — |
| Chars/s (event clock) | 7,525.7 | — |
| Mock response bytes | 107,587 | 1,297 |
| Injected sleep (ms) | — | 250 |

Latency sanity check: `delay_250` wall minus `warm_simple` wall = -4,480.6 ms for an injected 250 ms provider sleep; the remainder is run-to-run noise.

## CLI command latency

| Command | Exit | Wall (ms) | Peak RSS (MB) | stdout (B) | Verified | stdout preview |
|---|---|---|---|---|---|---|
| `opencode --version` | 0 | 365.3 | 75.5 | 16 | yes | opencode v2.6.4 |
| `opencode --help` | 0 | 384.2 | 75.2 | 2,367 | n/a | DESCRIPTION OpenCode command line interface USAGE opencode <subcommand> [flags] [<directory>] ARGUMENTS directory string Directory to start OpenCode in (optional) FLAGS --standalone Run with a private server instead of the background service --server string Co |
| `opencode --standalone models` | 0 | 4,567 | 353.6 | 302 | yes | mock/mock-model opencode/big-pickle opencode/deepseek-v4.1-flash-free opencode/flint-v1.1-free opencode/hy4-flash-free opencode/iceman-free opencode/mimo-v2.6-flash-free opencode/muse-ember-1.1-free opencode/nemotron-3.5-lightning-free opencode/nemotron-3.5-su |
| `opencode debug paths` | 0 | 378.3 | 75.4 | 833 | n/a | home /tmp/opencode/harnessanalysis-opencode-l3j_5jef/home data /tmp/opencode/harnessanalysis-opencode-l3j_5jef/home/.local/share/opencode cache /tmp/opencode/harnessanalysis-opencode-l3j_5jef/home/.cache/opencode config /tmp/opencode/harnessanalysis-opencode-l |
| `opencode --standalone stats --json` | 0 | 1,794 | 218.4 | 1,191 | n/a | { "range": { "from": 1767225600000, "to": 1797694974781 }, "sessions": 6, "subagents": 0, "prompts": 7, "steps": 9, "tokens": { "input": 60030, "output": 535, "reasoning": 0, "cache": { "read": 0, "write": 0 } }, "cost": 0, "tools": { "mode": "detail", "totals |

## `opencode serve` API

| Serve metric | Value |
|---|---|
| Command | `/tmp/opencode-install-home/.opencode/bin/opencode serve --hostname 127.0.0.1 --port 41259` |
| Ready | yes |
| Startup to HTTP 200 `/api/info` | 1,174 ms |
| HTTP status | 200 |
| RSS while serving | 132.7 MB (VmRSS 132,156 KiB, VmHWM 135,840 KiB, tree sampled 130,508 KiB) |
| Terminated cleanly (SIGTERM) | yes |
| Exit code after shutdown | 143 |
| API info keys | `version`, `pid`, `hostname`, `urls`, `paths`, `capabilities` |

`GET /api/info` response (truncated to 1,800 chars):

```json
{"version":"2.6.4","pid":14866,"hostname":"localhost","urls":["http://127.0.0.1:41259"],"paths":{"tmp":"/tmp/opencode/harnessanalysis-opencode-l3j_5jef/tmp/opencode"},"capabilities":{"persistentPty":true}}
```

Process logs: stdout `server listening on http://127.0.0.1:41259 server password <redacted>` · stderr ``

## Disk footprint

| Component | Bytes | Human | Share of profile |
|---|---|---|---|
| Profile total | 1,380,957 | 1.32 MiB | 100.0% |
| Data dir | 1,380,957 | 1.32 MiB | 100.0% |
| Database files | 1,323,008 | 1.26 MiB | 95.8% |
| Logs | 57,949 | 56.6 KiB | 4.2% |
| Cache dir | 0 | 0 B | 0.0% |
| Config dir | 0 | 0 B | 0.0% |
| State dir | 0 | 0 B | 0.0% |
| Workspace | 543 | 543 B | — |

Sandbox profile file count: 2; workspace file count: 2. Paths are inside the temporary isolated HOME and are deleted after the run.

Largest files in the isolated profile:

| Relative path | Bytes | KiB |
|---|---|---|
| `.local/share/opencode/opencode.db` | 1,323,008 | 1,292.0 |
| `.local/share/opencode/log/opencode.log` | 57,949 | 56.6 |

## Run history

| Generated (UTC) | Run | OpenCode | Runner / arch | Cold (ms) | Warm (ms) | Tool loop (ms) | Stream (tok/s) | Serve startup (ms) | Peak RSS (MB) | Scenarios |
|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-19 15:42:55 UTC | local ← this report | `2.6.4` | local / aarch64 | 12,802 | 9,761 | 5,924 | 1,882.3 | 1,174 | 495.9 | 7/7 |

History grows once per benchmark run via [`results/opencode/history.jsonl`](results/opencode/history.jsonl); the workflow commits the new entry and regenerated report.

## Methodology and limits

- **Mock provider, no model variance.** A deterministic localhost OpenAI-compatible server (`benchmarks/opencode/mock_provider.py`) scripts replies, tool calls, and SSE token chunks. The project config points a custom provider `mock/mock-model` at it through `@opencode/ai/providers/openai-compatible`; a dummy `MOCK_API_KEY` satisfies the provider env requirement.
- **Isolated profile.** Each run uses a fresh temporary `HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_CACHE_HOME`, `XDG_STATE_HOME`, and `TMPDIR`, so global plugins, skills, MCP servers, and stored auth do not affect results or appear in the report.
- **Process accounting.** Every child is spawned in its own session and reaped with `os.wait4`, yielding exact wall time, user/system CPU, `ru_maxrss`, page faults, and context switches. A sampler also walks the process tree every 20 ms; reported peak RSS is the larger of `ru_maxrss` and sampled tree RSS.
- **Headless-only.** Scenarios use non-interactive `opencode run --standalone --format json --auto`; TUI startup and interactive key handling are not measured. `--standalone` runs a private server per invocation, so shared background-service startup is intentionally excluded.
- **Tool loop.** The mock requests `write` then `read` on `mock_output.txt`; the suite asserts the file content equals `hello from mock\n`, both tool events complete, and the final reply is `TOOL_OK`.
- **Session continuity.** `continue_2` uses `--continue`; the mock only replies `ALPHA BETA` if the request transcript already carries the previous assistant message containing `ALPHA`. The suite also compares OpenCode session IDs.
- **Streaming numbers.** SSE chunks carry `tok ` 512 times. Throughput uses the OpenCode event-timestamp span and the mock's server-side main-request duration; both include harness transport/parse overhead and are not a real network or GPU benchmark.
- **Hardware sensitivity.** Absolute timings depend on the runner's CPU, kernel, and load. GitHub-hosted `ubuntu-latest` runner generations change over time; use this report for protocol/overhead shape and trend comparison, not as a universal speed ranking.
- **No external model calls.** Tests run against localhost only; no paid API keys are needed and no prompt data leaves the runner.

## Links and raw data

- [Latest results JSON](results/opencode/latest.json)
- [Run history JSONL](results/opencode/history.jsonl)
- [Install metrics JSON](results/opencode/install.json)
- [Measure script](benchmarks/opencode/measure.py)
- [Mock provider](benchmarks/opencode/mock_provider.py)
- [Install script](benchmarks/opencode/install.sh)
- [Report renderer](scripts/render_opencode_report.py)
- [Workflow](.github/workflows/opencode.yml)
- [Project README](README.md)
- [Workflow runs](https://github.com/ribauderie/HarnessAnalysis/actions/workflows/opencode.yml)
- Raw per-scenario events and mock request logs: `results/opencode/raw/20261219T154156Z/` (uploaded as a workflow artifact, not committed)

---

*Generated 2026-12-19 15:42:55 UTC by `scripts/render_opencode_report.py` for [HarnessAnalysis](https://github.com/ribauderie/HarnessAnalysis).*
