"""Stands in for an agent CLI. The first argument says how it behaves."""

import json
import os
import subprocess
import sys
import time


def out(text):
    sys.stdout.buffer.write(text.encode("utf-8"))
    sys.stdout.buffer.flush()


def main():
    mode, args = sys.argv[1], sys.argv[2:]
    if mode == "beat":  # the grandchild: shows that it is alive until it is killed
        while True:
            with open(args[0], "a") as f:
                f.write(".")
            time.sleep(0.05)
    if mode == "deaf":  # never reads its input
        out("ok")
        return 0
    stdin = sys.stdin.buffer.read().decode("utf-8")
    if mode == "stream":
        for piece in ("Fire ", "is ", "40% short é"):
            out(piece)
            time.sleep(0.3)
    elif mode == "report":
        out(
            json.dumps(
                {
                    "args": args,
                    "stdin": stdin,
                    "cwd": os.getcwd(),
                    "files": os.listdir("."),
                    "extra": os.environ.get("EXTRA"),
                    "system": open(args[1], encoding="utf-8").read()
                    if args[:1] == ["--system"]
                    else None,
                }
            )
        )
    elif mode == "replay":  # prints a recorded event stream
        with open(args[0], encoding="utf-8") as f:
            out(f.read())
        return int(args[1]) if len(args) > 1 else 0
    elif mode == "hang":
        out("thinking")
        time.sleep(60)
    elif mode in ("tree", "orphan"):
        subprocess.Popen([sys.executable, "-I", __file__, "beat", args[0]])
        while not os.path.exists(args[0]):
            time.sleep(0.02)
        out("started")
        if mode == "tree":
            time.sleep(60)
    elif mode == "fail":
        sys.stderr.write("\x1b[31mNot signed in.\x1b[0m key sk-test-1234567890abcdef\n")
        return 3
    elif mode == "silent":
        return 0
    elif mode == "huge":
        while True:
            out("x" * 65536)
    return 0


sys.exit(main())
