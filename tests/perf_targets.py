"""Numbers measured in the independence spikes (S1-S7) and the pass marks built on them.

Measured values are facts about the Jane_Lich fixture and PoB2 tree 1_0 on the user's PC;
targets are what later steps must meet. Notes: docs/research/07-independence-spikes.md.
"""

# -- Measured ------------------------------------------------------------------------------------

# S1: bare build of tests/fixtures/pob/jane_lich.xml reproduces PoB's own numbers (0.000% off).
JANE_LICH = {"life": 693, "es": 778, "ehp": 1306.88, "dps": 1846.1}

# S2: PoB2 tree 1_0 as the worker `tree` op returns it (435 OnlyImage nodes are art only).
TREE = {
    "nodes": 5422,
    "only_image": 435,
    "edges": 6436,
    "arcs": 2227,  # reply edges with an orbit, the straight-line sentinel included
    # in the layout file: drawn as arcs, and links PoB draws not at all
    "curved": 3012,
    "undrawn": 39,
}

# S7: data.questRewards; 17 config-driven entries = 9 boolean stat quests + 8 list quests.
QUESTS = {"entries": 29, "config": 17, "stat": 9, "list": 8}

# S4 (reload, hover, warm_load) and S2 (tree_op): milliseconds on a warm worker, quiet PC.
TIMING_MS = {
    "reload_median": 340,
    "reload_p95": 648,
    "hover": 10.7,
    "tree_op": 170,
    "warm_load": 300,
}

# S6: log replay of the Lich (63 regular nodes, matches the game's 0 unspent) and the Smith
# of Kitava (+5 over the main budget = the weapon-set pool, confirmed by the user).
REPLAY = {"lich_regular": 63, "smith_over_main": 5}

# S3: QGraphicsView prototype at 1280x800, raster, AA off while moving, idle PC (~2.5x slower busy).
RENDER = {"mem_mb": (74, 81), "fps_min_aa_off": 64, "first_paint_ms": (402, 466), "click_ms": 24}

# -- Targets (plan section 7.2 and the step acceptance checks) -----------------------------------

# R10: S4 pass marks; a full reload after +1 node and a hover preview.
RELOAD_MAX_S = 1.0
HOVER_MAX_MS = 150

# R10 / I0: the `tree` op, S2 pass mark.
TREE_OP_MAX_S = 3.0

# I3: warm load of a composed build; S1 measured a 0.30 s median.
WARM_LOAD_MAX_S = 1.0

# I3: tolerance on the Jane_Lich numbers.
JANE_LICH_REL_TOL = 0.005

# R9 / I12: tree tab on the user's idle PC, from S3.
TREE_FIRST_FRAME_MAX_MS = 200
TREE_FPS_MIN = 50
TREE_CLICK_MAX_MS = 100

# R1-R8: resource budget (P1 measures and may tighten, never loosen without the user's OK).
IDLE_TRAY_CPU_MAX_PCT = 0.2
IDLE_WINDOW_CPU_MAX_PCT = 0.5
MEM_CLOSED_MAX_MB = 150
MEM_TREE_EXTRA_MAX_MB = 60  # R4: over the closed-tab figure (S3 standalone was 74-81 MB total)
MEM_TREE_RELEASE_SLACK_MB = 15  # R5: 30 s after leaving the tab
WORKER_IDLE_TIMEOUT_S = 600
