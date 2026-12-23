"""poecoach.exe: the command line, and the PoB worker when the app starts it (calc/engine.py)."""

import sys

if sys.argv[1:2] == ["--pob-worker"]:
    from poecoach.calc.worker.worker import main

    raise SystemExit(main(sys.argv[2:]))

from poecoach.cli.main import main

raise SystemExit(main())
