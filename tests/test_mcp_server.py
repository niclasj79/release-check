"""End-to-end tests: spawn the MCP server over stdio and call every tool."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("relate")

ROOT = Path(__file__).resolve().parents[1]
CLEAN = str(ROOT / "demo" / "clean_release.rl")
FAILING = str(ROOT / "demo" / "failing_release.rl")


class Client:
    def __init__(self) -> None:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "release_check.mcp_server"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", env=env,
        )
        self.n = 0
        self.log: list[tuple[str, dict]] = []

    def send(self, method: str, params: dict | None = None, notify: bool = False):
        msg: dict = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self.n += 1
            msg["id"] = self.n
        self.log.append(("->", msg))
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        if notify:
            return None
        resp = json.loads(self.proc.stdout.readline())
        self.log.append(("<-", resp))
        return resp

    def call(self, name: str, **arguments):
        resp = self.send("tools/call", {"name": name, "arguments": arguments})
        result = resp["result"]
        return result["isError"], json.loads(result["content"][0]["text"]) if not result["isError"] else result["content"][0]["text"]

    def close(self) -> None:
        self.proc.stdin.close()
        self.proc.wait(timeout=10)


@pytest.fixture()
def client():
    c = Client()
    init = c.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "test", "version": "0"}})
    assert init["result"]["protocolVersion"] == "2025-06-18"
    c.send("notifications/initialized", notify=True)
    yield c
    c.close()


def _sha(p: str) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def test_tools_list_states_read_only_boundary(client):
    tools = client.send("tools/list")["result"]["tools"]
    assert [t["name"] for t in tools] == ["release_check", "explain", "what_if"]
    for t in tools:
        assert "READ-ONLY" in t["description"]
    assert "ALWAYS rolls back" in tools[2]["description"]


def test_release_check_clean_and_failing(client):
    err, clean = client.call("release_check", target=CLEAN)
    assert not err and clean["verdict"] == "GO" and clean["exit_code"] == 0
    assert set(clean["evidence_states"]) == set(clean["hazards"])
    err, bad = client.call("release_check", target=FAILING)
    assert not err and bad["verdict"] == "NO_GO" and bad["exit_code"] == 3
    assert sum(bad["hazards"].values()) > 0


def test_explain(client):
    err, out = client.call("explain", target=FAILING, entity_id="F-01")
    assert not err and out["node"]["id"] == "F-01"


def test_what_if_revoke_flips_clean_and_leaves_file_untouched(client):
    before = _sha(CLEAN)
    err, out = client.call("what_if", target=CLEAN, revoke_decision="D-03")
    assert not err
    assert out["verdict_before"] == "GO" and out["verdict_after"] == "NO_GO"
    assert out["rolled_back"] is True and out["file_unchanged"] is True
    assert out["file_sha256_before"] == out["file_sha256_after"] == before == _sha(CLEAN)
    # a second plain check still sees GO: the revoke did not persist
    err, again = client.call("release_check", target=CLEAN)
    assert again["verdict"] == "GO"


def test_errors_are_in_band_not_a_pass(client):
    err, text = client.call("release_check", target=str(ROOT / "demo" / "missing.rl"))
    assert err and "not found" in text
    err, text = client.call("what_if", target=CLEAN)
    assert err and "at least one mutation" in text
    resp = client.send("tools/call", {"name": "write_waiver", "arguments": {}})
    assert resp["error"]["code"] == -32602


def test_no_write_tools_exposed():
    from release_check.mcp_server import TOOLS
    assert {t["name"] for t in TOOLS} == {"release_check", "explain", "what_if"}
