#!/usr/bin/env python3
"""Cliente MCP leve (stdlib) para controlar o chrome-devtools-mcp via --autoConnect."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any


class McpClientError(RuntimeError):
    """Erro de comunicacao ou execucao de ferramenta no servidor MCP."""


class ChromeDevToolsMcpClient:
    """Cliente JSON-RPC 2.0 sobre stdio para chrome-devtools-mcp."""

    def __init__(self, auto_connect: bool = True) -> None:
        self.auto_connect = auto_connect
        self._proc: subprocess.Popen[str] | None = None
        self._req_id = 0

    def __enter__(self) -> "ChromeDevToolsMcpClient":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def start(self) -> None:
        npx_bin = shutil.which("npx.cmd") or shutil.which("npx")
        if not npx_bin:
            raise McpClientError("Executavel 'npx' nao encontrado no PATH.")

        cmd = [npx_bin, "-y", "chrome-devtools-mcp@latest"]
        if self.auto_connect:
            cmd.append("--autoConnect")

        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )

        self._request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "deal-hunting-test-runner", "version": "0.1.0"},
            },
        )
        self._notify("notifications/initialized", {})

    def close(self) -> None:
        if self._proc is None:
            return
        try:
            if self._proc.stdin and not self._proc.stdin.closed:
                self._proc.stdin.close()
            self._proc.wait(timeout=5)
        except Exception:
            self._proc.kill()
        finally:
            self._proc = None

    def _send(self, payload: dict[str, Any]) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise McpClientError("Processo MCP nao esta iniciado.")
        self._proc.stdin.write(json.dumps(payload) + "\n")
        self._proc.stdin.flush()

    def _notify(self, method: str, params: dict[str, Any]) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if self._proc is None or self._proc.stdout is None:
            raise McpClientError("Processo MCP nao esta iniciado.")
        self._req_id += 1
        req_id = self._req_id
        self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})

        while True:
            line = self._proc.stdout.readline()
            if line == "":
                stderr_tail = ""
                if self._proc.stderr is not None:
                    stderr_tail = self._proc.stderr.read().strip()
                raise McpClientError(
                    f"Servidor MCP encerrou inesperadamente durante '{method}'. {stderr_tail}"
                )
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue

            if msg.get("id") == req_id:
                if "error" in msg:
                    raise McpClientError(f"Erro MCP em '{method}': {msg['error']}")
                return msg.get("result", {})

    def list_tools(self) -> list[str]:
        res = self._request("tools/list", {})
        return [t["name"] for t in res.get("tools", []) if "name" in t]

    def call_tool(self, name: str, arguments: dict[str, Any]) -> str:
        res = self._request("tools/call", {"name": name, "arguments": arguments})
        if res.get("isError"):
            text = self._extract_text(res)
            raise McpClientError(f"Falha na ferramenta '{name}': {text}")
        return self._extract_text(res)

    @staticmethod
    def _extract_text(res: dict[str, Any]) -> str:
        parts = [
            item.get("text", "")
            for item in res.get("content", [])
            if item.get("type") == "text"
        ]
        return "\n".join(parts).strip()

    def new_page(self, url: str) -> int:
        text = self.call_tool("new_page", {"url": url})
        selected = re.search(r"^\s*(\d+):.*\[selected\]", text, flags=re.MULTILINE)
        if selected:
            return int(selected.group(1))
        matches = re.findall(r"^\s*(\d+):", text, flags=re.MULTILINE)
        if matches:
            return int(matches[-1])
        raise McpClientError(f"Nao foi possivel identificar pageId em new_page:\n{text}")

    def navigate_page(self, page_id: int, url: str) -> str:
        return self.call_tool("navigate_page", {"pageId": page_id, "type": "url", "url": url})

    def evaluate_script(
        self, page_id: int, function_src: str, wait_for_stable_dom: bool = True
    ) -> dict[str, Any]:
        text = self.call_tool(
            "evaluate_script",
            {
                "pageId": page_id,
                "format": "function",
                "function": function_src,
                "waitForStableDom": wait_for_stable_dom,
            },
        )
        match = re.search(r"```json\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
        if match:
            return json.loads(match.group(1))
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            return json.loads(text[start : end + 1])
        raise McpClientError(f"Retorno inesperado de evaluate_script:\n{text[:400]}")

    def close_page(self, page_id: int) -> None:
        self.call_tool("close_page", {"pageId": page_id})


def load_extract_script(repo_root: Path) -> str:
    return (repo_root / "scripts" / "extract_poly_cards.js").read_text(encoding="utf-8")
