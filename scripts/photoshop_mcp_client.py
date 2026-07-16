#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path


def send(proc: subprocess.Popen, message: dict) -> None:
    proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
    proc.stdin.flush()


def receive(proc: subprocess.Popen, messages: queue.Queue, request_id: int, timeout: int, stderr_tail: list[str]):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        remaining = max(0.05, deadline - time.monotonic())
        try:
            message = messages.get(timeout=min(remaining, 0.5))
        except queue.Empty:
            if proc.poll() is not None:
                detail = "\n".join(stderr_tail[-20:])
                raise RuntimeError(f"Photoshop MCP stopped before replying\n{detail}")
            continue
        if message.get("id") == request_id:
            return message.get("result")
    raise TimeoutError(f"Timed out waiting for Photoshop MCP request {request_id}")


def terminate_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        proc.terminate()


class PhotoshopMcpSession:
    """Keep one MCP/Photoshop process alive for a complete multi-step PSD job."""

    def __init__(self, timeout: int = 90):
        self.timeout = timeout
        self.proc = subprocess.Popen(
            ["npx.cmd", "-y", "@alisaitteke/photoshop-mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
        )
        self.messages: queue.Queue = queue.Queue()
        self.stderr_tail: list[str] = []
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()
        self.request_id = 1
        send(self.proc, {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "cad-landscape-color-plan-v2", "version": "2.0"},
            },
        })
        receive(self.proc, self.messages, 1, timeout, self.stderr_tail)
        send(self.proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _read_stdout(self) -> None:
        for line in self.proc.stdout:
            try:
                self.messages.put(json.loads(line))
            except json.JSONDecodeError:
                self.stderr_tail.append(f"non-json stdout: {line.rstrip()}")

    def _read_stderr(self) -> None:
        for line in self.proc.stderr:
            self.stderr_tail.append(line.rstrip())
            if len(self.stderr_tail) > 200:
                del self.stderr_tail[:100]

    def execute(self, script: Path, timeout: int | None = None):
        self.request_id += 1
        request_id = self.request_id
        send(self.proc, {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {
                "name": "photoshop_execute_script",
                "arguments": {"code": script.read_text(encoding="utf-8")},
            },
        })
        return receive(self.proc, self.messages, request_id, timeout or self.timeout, self.stderr_tail)

    def close(self) -> None:
        terminate_tree(self.proc)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()


def execute_script(script: Path, timeout: int = 90):
    with PhotoshopMcpSession(timeout=timeout) as session:
        return session.execute(script, timeout=timeout)


def main() -> None:
    parser = argparse.ArgumentParser(description="Execute one JSX file through the local Photoshop MCP bridge.")
    parser.add_argument("--script-file", required=True)
    parser.add_argument("--timeout", type=int, default=90)
    args = parser.parse_args()
    result = execute_script(Path(args.script_file).resolve(), args.timeout)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
