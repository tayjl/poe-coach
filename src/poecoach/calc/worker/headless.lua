-- poe-coach headless host for the managed PoB2 engine (written for this project).
--
-- worker.py sets the globals POECOACH_ENGINE_DIR and POECOACH_USER_DIR, chdirs into the engine
-- folder, then runs this chunk. It boots PoB2's own Launch.lua without a window and leaves one
-- global, __rpc(json) -> json, that never raises: every failure becomes {ok=false, err=...}.

local engineDir = assert(POECOACH_ENGINE_DIR, "POECOACH_ENGINE_DIR not set")
local userDir = assert(POECOACH_USER_DIR, "POECOACH_USER_DIR not set")

-- Counts non-.lua files opened under TreeData since boot (stock PoB existence-checks ~105 art files
-- while booting); `tree` reports how many its own run opened, so a test can prove it needs no art.
local imageOpens = 0
do
	local realOpen = io.open
	io.open = function(path, ...)
		if type(path) == "string" and path:find("TreeData", 1, true) and not path:find("%.lua$") then
			imageOpens = imageOpens + 1
		end
		return realOpen(path, ...)
	end
end

arg = {} -- Main.lua reads arg[1]
package.path = "lua/?.lua;lua/?/init.lua;" .. package.path

-- PoB requires lcurl at load time; the managed engine has no curl DLL and must never use the
-- network, so give it a module that fails loudly if anything tries.
package.preload["lcurl.safe"] = function()
	return {
		easy = function() error("network access is disabled in the poe-coach engine", 0) end,
	}
end

-- The engine ships the headless signatures of the SimpleGraphic runtime; we override the few
-- that need real answers.
dofile("_SimpleGraphic.def.lua")

local startClock = os.clock()
function GetTime() return math.floor((os.clock() - startClock) * 1000) end
-- Script path must differ from the runtime path, or PoB would use the script path as user path.
function GetScriptPath() return engineDir end
function GetRuntimePath() return engineDir .. "/runtime" end
function GetUserPath() return userDir end
function GetWorkDir() return engineDir end
function ConPrintf(fmt, ...)
	local text = fmt
	if select("#", ...) > 0 then
		local ok, res = pcall(string.format, fmt, ...)
		text = ok and res or fmt
	end
	io.stderr:write(tostring(text), "\n")
end

local json = require("dkjson")

dofile("Launch.lua")
local launch = assert(__mainObject__, "Launch.lua did not register a main object")
-- LaunchSubScript/SpawnProcess/OpenURL are no-ops in _SimpleGraphic.def.lua; the no-network
-- guarantee relies on that file (plus the lcurl stub above).
launch.CheckForUpdate = function() end -- never touch the network

local function frame()
	launch:OnFrame()
	if launch.promptMsg then
		local msg = tostring(launch.promptMsg):gsub("%^%x", ""):gsub("%s+", " ")
		launch.promptMsg = nil
		error(msg, 0)
	end
end

launch:OnInit()
frame() -- processes the default "Unnamed build" mode switch
if not launch.main then error("PoB main module did not load", 0) end
local main = launch.main

-- Builds saved from the GUI can reopen on the Import tab, whose dropdowns break when drawn
-- headless. We never show a tab, so always start on the calculation-neutral tree view.
local buildMode = main.modes.BUILD
local initBuild = buildMode.Init
buildMode.Init = function(self, ...)
	local res = initBuild(self, ...)
	self.viewMode = "TREE"
	return res
end

local STAT_KEYS = {
	"Life", "EnergyShield", "Mana", "Spirit", "TotalEHP",
	"TotalDPS", "CombinedDPS", "FullDPS", "TotalDotDPS", "DecayInflictedTotal", "Str", "Dex", "Int",
	-- Resist is already clamped to the max; MissingXResist = max - Resist is how far under the cap
	-- it sits (the max itself is not an output key, so callers get the cap as Resist + Missing).
	"FireResist", "ColdResist", "LightningResist", "ChaosResist",
	"FireResistOverCap", "ColdResistOverCap", "LightningResistOverCap", "ChaosResistOverCap",
	"MissingFireResist", "MissingColdResist", "MissingLightningResist", "MissingChaosResist",
}

-- Main-skill DPS as one number. CalcOffence.lua starts CombinedDPS at TotalDPS (hit DPS) and adds
-- TotalDotDPS, except when the skill has skillData.showAverage: then CombinedDPS starts at
-- AverageDamage (damage per use, not per second) and TotalDotDPS is left out. For those
-- skills (e.g. Soul Extraction) the DoT is the only per-second figure, so dps = TotalDotDPS.
local function mainShowAverage()
	local env = main.modes.BUILD.calcsTab.mainEnv
	local skill = env and env.player and env.player.mainSkill
	return skill and skill.skillData and skill.skillData.showAverage and true or false
end

local function pick(output, showAverage)
	local res = {}
	for _, key in ipairs(STAT_KEYS) do
		local v = output[key]
		if type(v) ~= "number" or v ~= v or v == math.huge or v == -math.huge then v = 0 end
		res[key] = v
	end
	res.showAverage = showAverage and 1 or 0
	res.dps = showAverage and res.TotalDotDPS or res.CombinedDPS
	return res
end

local calcFunc, calcBase, baseShowAverage, legacyTree

local function requireBuild()
	if not calcFunc then error("no build loaded", 0) end
end

-- Stats of the loaded build; builds on the legacy 0.5 passive tree are flagged for the caller.
local function loadedStats()
	local res = pick(calcBase, baseShowAverage)
	res.legacy_tree = legacyTree
	return res
end

local ops = {}

function ops.version()
	return { pob = launch.versionNumber, jit = jit.version }
end

function ops.load(a)
	if type(a.xml) ~= "string" or a.xml == "" then error("load needs xml", 0) end
	calcFunc, calcBase, baseShowAverage, legacyTree = nil, nil, nil, nil
	-- The minimal engine ships only the current passive tree; 0_5 is an optional add-on.
	-- The "legacy tree 0_5 not installed" prefix is matched by callers: keep it stable.
	for version in a.xml:gmatch('treeVersion="([^"]*)"') do
		local f = io.open("TreeData/" .. version .. "/tree.lua", "r") or io.open("TreeData/" .. version .. "/data.json", "r")
		if not f then
			if version == "0_5" then
				error("legacy tree 0_5 not installed: install it in Settings \u{2192} Engine", 0)
			end
			error("this build uses passive tree version " .. version .. ", which the PoB engine does not include", 0)
		end
		f:close()
	end
	main:SetMode("BUILD", false, "poecoach", a.xml)
	frame()
	local build = main.modes.BUILD
	if main.newMode or main.mode ~= "BUILD" or not build.calcsTab then
		error("PoB could not load this build", 0)
	end
	-- Computed once per load; every swap reuses it.
	calcFunc, calcBase = build.calcsTab:GetMiscCalculator()
	if not calcFunc then error("PoB produced no calculator for this build", 0) end
	baseShowAverage = mainShowAverage()
	legacyTree = build.spec and build.spec.treeVersion == "0_5" and "0_5" or nil
	local res = loadedStats()
	-- What PoB actually loaded, so the caller can spot the silent default-Ranger load (a missing
	-- targetVersion or nodes). `nodes` is the caller's list of node ids (optional); `allocated`
	-- counts how many of them ended up allocated, which holds whether or not the list has the
	-- class and ascendancy start nodes.
	local spec = build.spec
	local class = spec.tree.classes[spec.curClassId]
	local asc = class and class.classes and class.classes[spec.curAscendClassId]
	local allocated = 0
	for _, id in ipairs(type(a.nodes) == "table" and a.nodes or {}) do
		if spec.allocNodes[id] then allocated = allocated + 1 end
	end
	res.loaded = {
		class = class and class.integerId,
		ascendancy = asc and asc.internalId or "",
		allocated = allocated,
		level = build.characterLevel,
	}
	return res
end

function ops.stats()
	requireBuild()
	return loadedStats()
end

function ops.eval_item(a)
	requireBuild()
	if type(a.slot) ~= "string" or a.slot == "" then error("eval_item needs a slot", 0) end
	if type(a.text) ~= "string" or a.text == "" then error("eval_item needs item text", 0) end
	local item = new("Item"):Item(a.text)
	-- An unknown base leaves item.base nil; that must be an error, not a zero delta.
	if not item.base then error("unknown item base", 0) end
	local wantFull = a.full_dps and true or false
	local before = calcBase
	local after = calcFunc({ repSlotName = a.slot, repItem = item }, wantFull)
	-- The swap keeps the build's main skill, so the base build's showAverage rule applies to both.
	local b, r = pick(before, baseShowAverage), pick(after, baseShowAverage)
	local delta = {}
	for _, key in ipairs(STAT_KEYS) do delta[key] = r[key] - b[key] end
	delta.dps = r.dps - b.dps
	-- FullDPS is only present when the build flags skills for it; otherwise it reads 0.
	return { before = b, after = r, delta = delta, full_dps_enabled = calcBase.FullDPS ~= nil }
end

-- Node ids from the caller as a list of integers, else error.
local function idList(a, key)
	local list = a[key] == nil and {} or a[key]
	if type(list) ~= "table" then error(key .. " must be a list of node ids", 0) end
	for _, id in ipairs(list) do
		if type(id) ~= "number" or id % 1 ~= 0 then error(key .. " must be a list of node ids", 0) end
	end
	return list
end

-- What the loaded build would show with passive nodes added/removed, no reload (calcFunc's
-- addNodes/removeNodes). `add` must reach the allocated set through itself (the engine's answer
-- for an unconnected set was never measured, so we refuse it: reason "not_connected").
-- `attribute = {id, name}` previews a Free Attribute node set to Strength/Dexterity/Intelligence
-- (allocated, or in `add`): the node is swapped for a copy that carries that option's mods.
function ops.eval_nodes(a)
	requireBuild()
	local spec = main.modes.BUILD.spec
	local addIds, removeIds = idList(a, "add"), idList(a, "remove")
	local attr = a.attribute
	if attr ~= nil and (type(attr) ~= "table" or type(attr.id) ~= "number" or type(attr.name) ~= "string") then
		error("attribute needs id and name", 0)
	end
	if #addIds == 0 and #removeIds == 0 and not attr then error("eval_nodes needs add, remove or attribute", 0) end

	local addSet, removeSet, wanted = {}, {}, {}
	for _, id in ipairs(addIds) do
		local node = spec.nodes[id]
		if not node then error("unknown_node: " .. id, 0) end
		if spec.allocNodes[id] then error("already_allocated: " .. id, 0) end
		wanted[id] = node
	end
	for _, id in ipairs(removeIds) do
		local node = spec.allocNodes[id]
		if not node then error("not_allocated: " .. id, 0) end
		if node.type == "ClassStart" or node.type == "AscendClassStart" then error("cannot remove a start node: " .. id, 0) end
		removeSet[node] = true
	end
	-- Connectivity: grow outwards from the allocated set through the added nodes only.
	local reached, queue = {}, {}
	for id in pairs(spec.allocNodes) do reached[id] = true; queue[#queue + 1] = id end
	local head = 1
	while head <= #queue do
		local node = spec.nodes[queue[head]]
		head = head + 1
		for _, other in ipairs(node and node.linkedId or {}) do
			if wanted[other] and not reached[other] then
				reached[other] = true
				queue[#queue + 1] = other
			end
		end
	end
	for id, node in pairs(wanted) do
		if not reached[id] then error("not_connected: " .. id, 0) end
		addSet[node] = true
	end
	if attr then
		local node = spec.nodes[attr.id]
		if not node or not node.isAttribute then error("not an attribute node: " .. attr.id, 0) end
		if not (spec.allocNodes[attr.id] or wanted[attr.id]) then error("not_connected: " .. attr.id, 0) end
		local index = spec:GetAttributeIndexForNodeId(attr.id, attr.name)
		if index == 0 then error("unknown attribute: " .. attr.name, 0) end
		local copy = copyTableSafe(node, true, true)
		spec:ReplaceNode(copy, node.options[index])
		spec.tree:ProcessStats(copy)
		if spec.allocNodes[attr.id] then removeSet[spec.allocNodes[attr.id]] = true end
		if wanted[attr.id] then addSet[wanted[attr.id]] = nil end
		addSet[copy] = true
	end

	local after = calcFunc({ addNodes = next(addSet) and addSet or nil, removeNodes = next(removeSet) and removeSet or nil }, a.full_dps and true or false)
	local b, r = pick(calcBase, baseShowAverage), pick(after, baseShowAverage)
	local delta = {}
	for _, key in ipairs(STAT_KEYS) do delta[key] = r[key] - b[key] end
	delta.dps = r.dps - b.dps
	return { before = b, after = r, delta = delta }
end

-- Static passive-tree geometry exactly as PassiveTree:ProcessNode computed it (node.x/node.y),
-- no art. The boot already loaded the latest tree, so this needs no build and takes ~0.2 s.
function ops.tree(a)
	local opensBefore = imageOpens
	local version = a.version or "1_0"
	if type(version) ~= "string" or not version:match("^[%w_]+$") then error("bad tree version", 0) end
	local tree = main:LoadTree(version)
	local nodes, edges, seen, skipped = {}, {}, {}, 0
	for id, n in pairs(tree.nodes) do
		if type(id) == "number" and n.x and n.y then
			local conns = {}
			for _, c in ipairs(n.connections or {}) do
				conns[#conns + 1] = c.id
				local lo, hi = math.min(n.id, c.id), math.max(n.id, c.id)
				local key = lo .. ":" .. hi
				if not seen[key] then
					seen[key] = true
					edges[#edges + 1] = { lo, hi, c.orbit or 0 }
				end
			end
			nodes[#nodes + 1] = {
				id = n.id, sid = n.iname, name = n.dn, g = n.g, o = n.o, oi = n.oidx,
				x = n.x, y = n.y, c = conns, type = n.type,
				attr = n.isAttribute and 1 or 0,
				notable = (n.type == "Notable") and 1 or 0,
				keystone = (n.type == "Keystone") and 1 or 0,
				socket = (n.type == "Socket") and 1 or 0,
				asc = n.ascendancyName,
				ascStart = n.isAscendancyStart and 1 or 0,
				classStart = n.classesStart,
			}
		else
			skipped = skipped + 1
		end
	end
	local groups = {}
	for gid, g in pairs(tree.groups) do groups[tostring(gid)] = { g.x, g.y } end
	return {
		version = tree.treeVersion, nodes = nodes, edges = edges, groups = groups,
		skipped_no_position = skipped, image_opens = imageOpens - opensBefore,
		bounds = { tree.min_x, tree.min_y, tree.max_x, tree.max_y },
		orbit_radii = tree.orbitRadii, skills_per_orbit = tree.skillsPerOrbit,
	}
end

function __rpc(line)
	local ok, req = pcall(json.decode, line)
	if not ok or type(req) ~= "table" then
		return json.encode({ ok = false, err = "bad request" })
	end
	local op = ops[req.op]
	if not op then
		return json.encode({ ok = false, err = "unknown op: " .. tostring(req.op) })
	end
	local okRun, res = pcall(op, req)
	if not okRun then
		return json.encode({ ok = false, err = tostring(res) })
	end
	return json.encode({ ok = true, res = res })
end
