-- poe-coach headless host for the managed PoB2 engine (written for this project).
--
-- worker.py sets the globals POECOACH_ENGINE_DIR and POECOACH_USER_DIR, chdirs into the engine
-- folder, then runs this chunk. It boots PoB2's own Launch.lua without a window and leaves one
-- global, __rpc(json) -> json, that never raises: every failure becomes {ok=false, err=...}.

local engineDir = assert(POECOACH_ENGINE_DIR, "POECOACH_ENGINE_DIR not set")
local userDir = assert(POECOACH_USER_DIR, "POECOACH_USER_DIR not set")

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
	return loadedStats()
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
