"""Stand-in for the PoB worker: same protocol, no engine. Run as `fake_worker.py MODE`.

MODE: ok | bootfail | slowboot | badload (load answers ok:false) |
dieonop (boots, then exits on any other request).
Requests: eval_item text "hang" never answers, "crash" exits,
"bad" answers {ok: false}; anything else succeeds. `load` remembers the xml length so tests can
see that a restarted worker got the build again.
"""

import json
import os
import sys
import time

from poecoach.calc.worker.worker import protect_stdout, serve

mode = sys.argv[1] if len(sys.argv) > 1 else "ok"
out = protect_stdout()
os.write(1, b"minionTypes: 0\n")  # engine noise before the first reply, as PoB does
state = {"xml_len": 0}


def handle(line: str) -> str:
    os.write(1, b"Loading passive tree...\n")  # noise during a request
    print("python-level noise")
    req = json.loads(line)
    op = req["op"]
    if op == "version":
        return json.dumps({"ok": True, "res": {"pob": "fake", "pid": os.getpid()}})
    if mode == "dieonop":
        os._exit(3)
    if op == "load":
        if mode == "badload":
            return json.dumps({"ok": False, "err": "replay refused"})
        if "slow" in req["xml"]:
            time.sleep(1)
        state["xml_len"] = len(req["xml"])
        return json.dumps({"ok": True, "res": {"Life": 100.0}})
    if op == "stats":
        return json.dumps({"ok": True, "res": {"Life": 100.0, "xml_len": state["xml_len"]}})
    text = req.get("text", "")
    if text == "hang":
        time.sleep(60)
    if text == "crash":
        os._exit(3)
    if text == "bad":
        return json.dumps({"ok": False, "err": "unknown item base"})
    if text == "illegal":
        return json.dumps({"ok": False, "err": "needs a one-hand weapon", "code": "illegal_slot"})
    return json.dumps({"ok": True, "res": {"delta": {"Life": 10.0}}})


if mode == "bootfail":
    out.write(b'{"ok": false, "err": "boot failed: no lua"}\n')
    sys.exit(1)
if mode == "slowboot":
    time.sleep(60)
out.write(handle('{"op":"version"}').encode() + b"\n")
serve(handle, sys.stdin.buffer, out)
