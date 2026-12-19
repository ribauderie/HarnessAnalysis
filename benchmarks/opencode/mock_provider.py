#!/usr/bin/env python3
"""Deterministic OpenAI-compatible mock provider for harness benchmarks.

Runs in-process inside measure.py (or standalone for debugging). Every request
is recorded with timing and protocol details so harness overhead can be
separated from model latency.
"""
from __future__ import annotations

import argparse
import json
import re
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

MODEL_ID = "mock-model"
TAG_RE = re.compile(r"\[bench:([a-z_]+)(?::([^\]]+))?\]")


def flatten_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict)
        )
    return ""


def system_text(messages: list[dict[str, Any]]) -> str:
    return "\n".join(
        flatten_content(m.get("content")) for m in messages if m.get("role") == "system"
    )


def last_user_text(messages: list[dict[str, Any]]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            return flatten_content(m.get("content"))
    return ""


def latest_user_tag(messages: list[dict[str, Any]]) -> tuple[str, str | None] | None:
    for m in reversed(messages):
        if m.get("role") != "user":
            continue
        match = TAG_RE.search(flatten_content(m.get("content")))
        if match:
            return match.group(1), match.group(2)
    return None


class MockProvider:
    """Threaded localhost server that emits scripted, deterministic responses."""

    def __init__(self, port: int = 0, log_path: str | None = None) -> None:
        self.records: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self.log_path = log_path
        provider = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                return

            def _json(self, obj: Any, code: int = 200) -> None:
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Mock-Provider", "harness-analysis")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                if self.path.rstrip("/").endswith("/models"):
                    self._json(
                        {
                            "object": "list",
                            "data": [
                                {
                                    "id": MODEL_ID,
                                    "object": "model",
                                    "created": 0,
                                    "owned_by": "harness-analysis-mock",
                                }
                            ],
                        }
                    )
                    return
                self._json({"ok": True, "provider": "harness-analysis-mock"})

            def do_POST(self) -> None:
                if not self.path.rstrip("/").endswith("/chat/completions"):
                    self._json({"error": "not found"}, code=404)
                    return
                t_mono = time.monotonic()
                t_unix = time.time()
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw) if raw else {}
                except Exception:
                    body = {}
                if not isinstance(body, dict):
                    body = {}
                provider._handle_completion(self, body, raw, t_mono, t_unix)

        ThreadingHTTPServer.allow_reuse_address = True
        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def start(self) -> "MockProvider":
        self._thread = threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.05},
            name="mock-provider",
            daemon=True,
        )
        self._thread.start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=2)

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.records]

    # -- request recording -------------------------------------------------
    def _record(self, rec: dict[str, Any]) -> None:
        with self._lock:
            rec["index"] = len(self.records)
            self.records.append(rec)
            if self.log_path:
                with open(self.log_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    @staticmethod
    def _usage(rec: dict[str, Any], out_tokens: int) -> dict[str, Any]:
        prompt_tokens = int(rec.get("raw_bytes", 0) / 4)
        return {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": out_tokens,
            "total_tokens": prompt_tokens + out_tokens,
        }

    @staticmethod
    def _chunk(
        response_id: str,
        model: str,
        delta: dict[str, Any],
        finish_reason: str | None = None,
    ) -> dict[str, Any]:
        return {
            "id": response_id,
            "object": "chat.completion.chunk",
            "created": int(time.time()),
            "model": model,
            "choices": [
                {"index": 0, "delta": delta, "finish_reason": finish_reason}
            ],
        }

    def _send_json_completion(
        self,
        handler: BaseHTTPRequestHandler,
        body: dict[str, Any],
        rec: dict[str, Any],
        text: str,
        out_tokens: int,
        t_mono: float,
    ) -> None:
        model = body.get("model", MODEL_ID)
        response_id = f"chatcmpl-mock-{time.monotonic_ns()}"
        usage = self._usage(rec, out_tokens)
        data = {
            "id": response_id,
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": text},
                    "finish_reason": "stop",
                }
            ],
            "usage": usage,
        }
        payload = json.dumps(data).encode()
        rec.update(
            {
                "t_first_byte_mono": time.monotonic(),
                "t_end_mono": time.monotonic(),
                "out_bytes": len(payload),
                "stream_chunks": 0,
                "out_tokens": out_tokens,
                "usage_prompt_tokens": usage["prompt_tokens"],
                "usage_completion_tokens": usage["completion_tokens"],
            }
        )
        handler._json(data)
        rec["t_end_mono"] = time.monotonic()
        self._record(rec)

    def _stream_text(
        self,
        handler: BaseHTTPRequestHandler,
        body: dict[str, Any],
        rec: dict[str, Any],
        text: str,
        chunks: list[str] | None = None,
        out_tokens: int | None = None,
    ) -> None:
        delay_ms = rec.get("injected_delay_ms", 0)
        if delay_ms:
            time.sleep(delay_ms / 1000.0)
        model = body.get("model", MODEL_ID)
        response_id = f"chatcmpl-mock-{time.monotonic_ns()}"
        parts = list(chunks) if chunks is not None else [text]
        if out_tokens is None:
            out_tokens = max(1, len(parts))
        usage = self._usage(rec, out_tokens)
        events_sent = 0
        out_bytes = 0

        if not body.get("stream"):
            self._send_json_completion(handler, body, rec, text, out_tokens, rec["t_mono"])
            return

        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.send_header("Cache-Control", "no-cache")
        handler.send_header("Connection", "close")
        handler.send_header("X-Mock-Provider", "harness-analysis")
        handler.end_headers()

        def send(obj: dict[str, Any]) -> None:
            nonlocal events_sent, out_bytes
            payload = ("data: " + json.dumps(obj) + "\n\n").encode()
            handler.wfile.write(payload)
            handler.wfile.flush()
            events_sent += 1
            out_bytes += len(payload)

        first = parts[0] if parts else ""
        rec["t_first_byte_mono"] = time.monotonic()
        send(
            self._chunk(
                response_id,
                model,
                {"role": "assistant", "content": first},
            )
        )
        for part in parts[1:]:
            send(self._chunk(response_id, model, {"content": part}))
        send(self._chunk(response_id, model, {}, finish_reason="stop"))
        stream_options = body.get("stream_options") or {}
        if stream_options.get("include_usage", True):
            send(
                {
                    "id": response_id,
                    "object": "chat.completion.chunk",
                    "created": int(time.time()),
                    "model": model,
                    "choices": [],
                    "usage": usage,
                }
            )
        handler.wfile.write(b"data: [DONE]\n\n")
        handler.wfile.flush()
        handler.close_connection = True
        rec.update(
            {
                "t_end_mono": time.monotonic(),
                "out_bytes": out_bytes,
                "stream_chunks": events_sent,
                "out_tokens": out_tokens,
                "usage_prompt_tokens": usage["prompt_tokens"],
                "usage_completion_tokens": usage["completion_tokens"],
            }
        )
        self._record(rec)

    def _stream_tool(
        self,
        handler: BaseHTTPRequestHandler,
        body: dict[str, Any],
        rec: dict[str, Any],
        name: str,
        arguments: str,
        call_id: str,
    ) -> None:
        model = body.get("model", MODEL_ID)
        response_id = f"chatcmpl-mock-{time.monotonic_ns()}"
        usage = self._usage(rec, 8)
        events_sent = 0
        out_bytes = 0
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.send_header("Cache-Control", "no-cache")
        handler.send_header("Connection", "close")
        handler.send_header("X-Mock-Provider", "harness-analysis")
        handler.end_headers()

        def send(obj: dict[str, Any]) -> None:
            nonlocal events_sent, out_bytes
            payload = ("data: " + json.dumps(obj) + "\n\n").encode()
            handler.wfile.write(payload)
            handler.wfile.flush()
            events_sent += 1
            out_bytes += len(payload)

        rec["t_first_byte_mono"] = time.monotonic()
        send(
            self._chunk(
                response_id,
                model,
                {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": call_id,
                            "type": "function",
                            "function": {"name": name, "arguments": ""},
                        }
                    ],
                },
            )
        )
        send(
            self._chunk(
                response_id,
                model,
                {
                    "tool_calls": [
                        {"index": 0, "function": {"arguments": arguments}}
                    ]
                },
            )
        )
        send(self._chunk(response_id, model, {}, finish_reason="tool_calls"))
        send(
            {
                "id": response_id,
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": model,
                "choices": [],
                "usage": usage,
            }
        )
        handler.wfile.write(b"data: [DONE]\n\n")
        handler.wfile.flush()
        handler.close_connection = True
        rec.update(
            {
                "t_end_mono": time.monotonic(),
                "out_bytes": out_bytes,
                "stream_chunks": events_sent,
                "out_tokens": 8,
                "usage_prompt_tokens": usage["prompt_tokens"],
                "usage_completion_tokens": 8,
                "tool_call": name,
            }
        )
        self._record(rec)

    def _handle_completion(
        self,
        handler: BaseHTTPRequestHandler,
        body: dict[str, Any],
        raw: bytes,
        t_mono: float,
        t_unix: float,
    ) -> None:
        messages = body.get("messages") if isinstance(body.get("messages"), list) else []
        messages = [m for m in messages if isinstance(m, dict)]
        sys_text = system_text(messages)
        tools = body.get("tools") if isinstance(body.get("tools"), list) else []
        tool_results = [m for m in messages if m.get("role") == "tool"]
        user_text = last_user_text(messages)
        tag = latest_user_tag(messages)
        is_title = "You name conversations" in sys_text
        kind = "title" if is_title else ("main" if tools else "other")
        assistant_texts = "\n".join(
            flatten_content(m.get("content"))
            for m in messages
            if m.get("role") == "assistant"
        )
        rec: dict[str, Any] = {
            "t_mono": t_mono,
            "t_unix": t_unix,
            "path": handler.path,
            "kind": kind,
            "scenario": "title" if is_title else "other",
            "prompt_tag": f"[bench:{tag[0]}{':' + tag[1] if tag[1] else ''}]" if tag else None,
            "raw_bytes": len(raw),
            "stream": bool(body.get("stream")),
            "msg_count": len(messages),
            "roles": [m.get("role") for m in messages],
            "tool_result_count": len(tool_results),
            "tools_sent": [
                str(t.get("function", {}).get("name", ""))
                for t in tools
                if isinstance(t, dict) and isinstance(t.get("function"), dict)
            ],
            "stream_options": body.get("stream_options"),
            "max_completion_tokens": body.get("max_completion_tokens"),
            "request_model": body.get("model"),
            "assistant_contains_alpha": "ALPHA" in assistant_texts,
            "user_text_preview": user_text[:160],
        }

        if is_title:
            self._stream_text(
                handler, body, rec, "Bench session", out_tokens=2
            )
            return

        name, arg = tag if tag else ("default", None)
        model = body.get("model", MODEL_ID)

        if kind != "main":
            rec["scenario"] = "other"
            self._stream_text(handler, body, rec, "OK", out_tokens=1)
            return

        if name == "tool":
            rec["scenario"] = "tool"
            if len(tool_results) == 0:
                arguments = json.dumps(
                    {"path": "mock_output.txt", "content": "hello from mock\n"}
                )
                self._stream_tool(
                    handler, body, rec, "write", arguments, "call_mock_write_1"
                )
            elif len(tool_results) == 1:
                arguments = json.dumps({"path": "mock_output.txt"})
                self._stream_tool(
                    handler, body, rec, "read", arguments, "call_mock_read_1"
                )
            else:
                self._stream_text(handler, body, rec, "TOOL_OK", out_tokens=1)
            return

        if name == "stream":
            try:
                count = int(arg or "128")
            except ValueError:
                count = 128
            count = max(1, min(count, 4096))
            rec["scenario"] = f"stream_{count}"
            chunks = ["tok "] * count
            self._stream_text(
                handler, body, rec, "".join(chunks), chunks=chunks, out_tokens=count
            )
            return

        if name == "delay":
            try:
                delay_ms = int(arg or "250")
            except ValueError:
                delay_ms = 250
            delay_ms = max(0, min(delay_ms, 30000))
            rec["scenario"] = f"delay_{delay_ms}"
            rec["injected_delay_ms"] = delay_ms
            self._stream_text(handler, body, rec, "PONG", out_tokens=1)
            return

        if name == "continue":
            step = str(arg or "1")
            if step == "2":
                rec["scenario"] = "continue_2"
                text = "ALPHA BETA" if rec["assistant_contains_alpha"] else "MISSING_ALPHA"
                self._stream_text(handler, body, rec, text, out_tokens=2)
            else:
                rec["scenario"] = "continue_1"
                self._stream_text(handler, body, rec, "ALPHA", out_tokens=1)
            return

        if name == "simple":
            rec["scenario"] = "simple"
            self._stream_text(handler, body, rec, "PONG", chunks=["PO", "NG"], out_tokens=1)
            return

        rec["scenario"] = "default"
        self._stream_text(handler, body, rec, "OK", out_tokens=1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--log", default=None)
    args = parser.parse_args()
    provider = MockProvider(port=args.port, log_path=args.log).start()
    print(
        json.dumps({"ready": True, "port": provider.port, "url": provider.url}),
        flush=True,
    )

    def stop(_signum: int, _frame: Any) -> None:
        threading.Thread(target=provider.stop, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        provider.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
