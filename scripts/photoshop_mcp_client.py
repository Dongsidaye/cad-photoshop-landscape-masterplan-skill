#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path


def send(proc: subprocess.Popen, message: dict) -> None:
    proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
    proc.stdin.flush()


def receive(proc: subprocess.Popen, request_id: int, timeout: int):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        line = proc.stdout.readline()
        if not line:
            if proc.poll() is not None:
                raise RuntimeError("Photoshop MCP stopped before replying")
            time.sleep(0.05)
            continue
        message = json.loads(line)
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


def execute_script(script: Path, timeout: int = 90):
    proc = subprocess.Popen(
        ["npx.cmd", "-y", "@alisaitteke/photoshop-mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        bufsize=1,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
    )
    try:
        send(proc, {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "cad-landscape-color-plan-v2", "version": "2.0"},
            },
        })
        receive(proc, 1, timeout)
        send(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        send(proc, {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "photoshop_execute_script",
                "arguments": {"code": script.read_text(encoding="utf-8")},
            },
        })
        return receive(proc, 2, timeout)
    finally:
        terminate_tree(proc)


def main() -> None:
    parser = argparse.ArgumentParser(description="Execute one JSX file through the local Photoshop MCP bridge.")
    parser.add_argument("--script-file", required=True)
    parser.add_argument("--timeout", type=int, default=90)
    args = parser.parse_args()
    result = execute_script(Path(args.script_file).resolve(), args.timeout)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
