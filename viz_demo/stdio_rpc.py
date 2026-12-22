"""Minimal newline-delimited JSON-RPC stdio client for the optional RustGIS CLI."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass


@dataclass
class Content:
    type: str
    text: str = ""
    data: str = ""


@dataclass
class ToolResult:
    is_error: bool
    content: list


class StdioClient:
    def __init__(self, command, args, cwd=None):
        self.proc = subprocess.Popen(
            [command, *args], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, bufsize=1)
        self._id = 0

    def _rpc(self, method, params=None, notify=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self._id += 1
            msg["id"] = self._id
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        if notify:
            return None
        while True:
            line = self.proc.stdout.readline()
            if not line:
                err = self.proc.stderr.read()
                raise RuntimeError(f"stdio server closed: {err}")
            data = json.loads(line)
            if data.get("id") == self._id:
                if "error" in data:
                    raise RuntimeError(data["error"])
                return data.get("result")

    def initialize(self):
        self._rpc("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "georescue-viz", "version": "0.1"},
        })
        self._rpc("notifications/initialized", notify=True)

    def list_tools(self):
        res = self._rpc("tools/list", {}) or {}
        return [type("T", (), {"name": t.get("name")}) for t in res.get("tools", [])]

    def call_tool(self, name, arguments):
        res = self._rpc("tools/call", {"name": name, "arguments": arguments}) or {}
        content = []
        for c in res.get("content") or []:
            content.append(Content(type=c.get("type", "text"), text=c.get("text", ""), data=c.get("data", "")))
        return ToolResult(is_error=bool(res.get("isError")), content=content)

    def close(self):
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.terminate()
        self.proc.wait(timeout=10)
