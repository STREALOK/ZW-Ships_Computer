"""chatlab_mcp.py - ZW Ship's Computer: the chat lab as an MCP server, so a chat can test Nicole's conversation by tool call.

Text only: her brain runs exactly as in her ship's computer (chatlab.py, nicole_core.nicole_turn); nothing is spoken, nothing
is queued, her page's chat is never touched, and no action is taken.

Transport: MCP over stdio, newline-delimited JSON-RPC 2.0, written here with no package to install. Tools:
  nicole_chat       {message, history?}        one turn as from her page: her reply, the checks, every stage
  nicole_request    {text, from?}              one chat's request, worded as she words it
  nicole_run_cases  {only?, repeat?}           the case file (lab\\chat-cases.jsonl): a tally, and the run's file

It is registered nowhere. Registering it is your call; in a project's .mcp.json it would read:
  "nicole-chatlab": {"command": "<this folder>\\\\runtime\\\\venv\\\\Scripts\\\\python.exe",
                     "args": ["<this folder>\\\\app\\\\chatlab_mcp.py"]}
--selftest runs the handler and one real stdio round trip, with a stand-in brain. Made by Rook and Claudia, 2026.
"""
import json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
PROTOCOL = "2025-06-18"

TOOLS = [
    {"name": "nicole_chat", "description": "One turn with Nicole as from her page, in text only (no audio, no actions). Returns her reply, "
     "each check (pass or fail), her reply's measures and every stage of the turn (what was sent, her brain's raw words, the retry, each filter).",
     "inputSchema": {"type": "object", "properties": {"message": {"type": "string"}, "history": {"type": "array", "items": {"type": "object"},
                     "description": "earlier turns, [{role, content}], oldest first"}}, "required": ["message"]}},
    {"name": "nicole_request", "description": "One chat's request to Nicole, worded as her box words it, in text only. Returns her reply, "
     "the checks (on topic, does it, not filler, asked parts) and every stage.",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}, "from": {"type": "string", "description": "the asking chat's name"}},
                     "required": ["text"]}},
    {"name": "nicole_run_cases", "description": "Run the chat lab's case file (or some of it) through Nicole in text only; returns the tally "
     "(per case, per phrasing group, per check, the bad stages) and the run file's path. Takes a few seconds a turn.",
     "inputSchema": {"type": "object", "properties": {"only": {"type": "string", "description": "case ids, comma-separated"},
                     "repeat": {"type": "integer", "minimum": 1, "maximum": 10}}}},
]


def compact(rec):
    """a turn's record for a tool answer: everything but the system text"""
    return {k: rec.get(k) for k in ("case", "mode", "msg", "reply", "pass", "first_fail", "checks", "measures", "ms", "error", "trace")}


def call(name, args):
    import chatlab as cl
    cl.no_actions()
    if name in ("nicole_chat", "nicole_request"):
        cl.sb.brain_wake()
        if name == "nicole_chat":
            case = {"id": "mcp-chat", "mode": "page", "text": str(args.get("message", "")), "history": args.get("history") or []}
        else:
            case = {"id": "mcp-request", "mode": "request", "text": str(args.get("text", "")), "from": str(args.get("from") or "MCP"), "topic": True}
        if not case["text"].strip():
            raise ValueError("the message is empty")
        rec = cl.one_turn(case)
        rec["bad_stage"] = cl.where_it_went_wrong(rec)
        return dict(compact(rec), bad_stage=rec["bad_stage"])
    if name == "nicole_run_cases":
        import argparse, io, contextlib
        a = argparse.Namespace(cases=None, only=args.get("only"), repeat=max(1, min(10, int(args.get("repeat") or 1))), actions=False)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cl.cmd_run(a)
        path = next((ln[5:].strip() for ln in buf.getvalue().splitlines() if ln.startswith("run: ")), None)
        tally = json.load(open(path[:-6] + ".tally.json", encoding="utf-8")) if path else None
        return {"run": path, "tally": tally}
    raise KeyError(name)


def handle(msg):
    """one JSON-RPC message in, its answer out (None for a notification) (selftested)"""
    mid, method = msg.get("id"), msg.get("method")
    if mid is None:
        return None   # notifications/initialized and the like: no answer
    def ok(result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}
    if method == "initialize":
        return ok({"protocolVersion": (msg.get("params") or {}).get("protocolVersion") or PROTOCOL,
                   "capabilities": {"tools": {}}, "serverInfo": {"name": "nicole-chatlab", "version": "0.1.0"}})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        p = msg.get("params") or {}
        name = p.get("name")
        if name not in {t["name"] for t in TOOLS}:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool: {name}"}}
        try:
            out = call(name, p.get("arguments") or {})
            return ok({"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=1)}], "isError": False})
        except Exception as e:   # a tool's failure is the tool's answer, never a dead server
            return ok({"content": [{"type": "text", "text": "error: " + repr(e)[:400]}], "isError": True})
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no such method: {method}"}}


def serve():
    out = sys.stdout
    sys.stdout = sys.stderr   # anything her code prints goes to stderr; stdout carries only the protocol
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            out.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}) + "\n"); out.flush()
            continue
        ans = handle(msg)
        if ans is not None:
            out.write(json.dumps(ans, ensure_ascii=False) + "\n"); out.flush()
    return 0


def selftest():
    ok = True
    import chatlab as cl
    def fake_brain(messages, max_tokens=240, temperature=0.9, timeout=90, info=None):
        if info is not None:
            info.update(finish="stop", tokens=8, max_tokens=max_tokens, raw="Captain, the guest voices are ready.")
        return "Captain, the guest voices are ready."
    cl.sb.brain_reply, cl.sb.brain_wake = fake_brain, (lambda *a, **k: 0.0)
    def refuse(*a, **k):
        raise AssertionError("audio touched")
    cl.sb.Box.__init__, cl.sb.Player.__init__, cl.sb.Player.play = refuse, refuse, refuse
    r = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": PROTOCOL}})
    ok &= r["result"]["serverInfo"]["name"] == "nicole-chatlab" and "tools" in r["result"]["capabilities"]
    ok &= handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    ok &= [t["name"] for t in handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]] == ["nicole_chat", "nicole_request", "nicole_run_cases"]
    r = handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "nicole_request", "arguments": {"text": "Tell the captain the guest voices are ready.", "from": "the build chat"}}})
    body = json.loads(r["result"]["content"][0]["text"])
    ok &= r["result"]["isError"] is False and body["pass"] and "guest voices are ready" in body["reply"].lower() and "first_raw" in body["trace"]
    r = handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "nicole_chat", "arguments": {"message": ""}}})
    ok &= r["result"]["isError"] is True                                       # an empty message is the tool's error, not a crash
    ok &= handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "nope"}})["error"]["code"] == -32602
    ok &= handle({"jsonrpc": "2.0", "id": 6, "method": "nope"})["error"]["code"] == -32601
    # one real round trip over stdio: initialize and tools/list, two answers, nothing else on stdout
    p = subprocess.run([sys.executable, os.path.abspath(__file__)], input=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n"
                       + json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n" + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n",
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    lines = [json.loads(ln) for ln in p.stdout.splitlines() if ln.strip()]
    ok &= p.returncode == 0 and [x.get("id") for x in lines] == [1, 2] and len(lines[1]["result"]["tools"]) == 3
    print("selftest:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    if "--help" in sys.argv or "-h" in sys.argv:
        print(__doc__); sys.exit(0)
    sys.exit(selftest() if "--selftest" in sys.argv else serve())
