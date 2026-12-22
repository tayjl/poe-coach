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

-- We never show a tab, and drawing one can fail headless: a build saved on the Import tab breaks
-- in its dropdowns, the tree view on a Kalguur timeless jewel (tree 1_0 has no ring art for it).
-- So select no tab at all.
local buildMode = main.modes.BUILD
local initBuild = buildMode.Init
buildMode.Init = function(self, ...)
	local res = initBuild(self, ...)
	self.viewMode = "NONE"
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

-- Display-only values, outside STAT_KEYS so deltas are unaffected. Unlike STAT_KEYS a missing
-- number stays missing: 0 would read as "immune characters die to a 0 hit".
local EXTRA_KEYS = {
	"PhysicalMaximumHitTaken", "FireMaximumHitTaken", "ColdMaximumHitTaken",
	"LightningMaximumHitTaken", "ChaosMaximumHitTaken",
	"Armour", "Evasion", "EffectiveBlockChance", "PhysicalDamageReduction",
	"HitChance", "ReqStr", "ReqDex", "ReqInt",
}

-- Finite numbers go to res[key], +infinity is listed in res.unlimited, nil/NaN stay absent.
local function putExtra(res, key, v)
	if type(v) ~= "number" or v ~= v or v == -math.huge then return end
	if v == math.huge then
		res.unlimited = res.unlimited or {}
		res.unlimited[#res.unlimited + 1] = key
	else
		res[key] = v
	end
end

-- Attacks keep AverageHit per weapon hand. With two hitting hands PoB has no single figure.
local function averageHit(output)
	if output.AverageHit then return output.AverageHit end
	local main = output.MainHand and output.MainHand.AverageHit
	local off = output.OffHand and output.OffHand.AverageHit
	if main and off then return nil end
	return main or off
end

-- A skill's DPS as one number and what it means. CalcOffence.lua starts CombinedDPS at TotalDPS
-- (hit DPS) and adds TotalDotDPS, except when the skill has skillData.showAverage: then it starts
-- at AverageDamage (damage per use, not per second) and leaves TotalDotDPS out. A skill that only
-- does damage over time (e.g. Soul Extraction) then has CombinedDPS 0. A minion skill does not hit
-- by itself: its number is one minion's, in output.Minion.
local function mainShowAverage()
	local env = main.modes.BUILD.calcsTab.mainEnv
	local skill = env and env.player and env.player.mainSkill
	return skill and skill.skillData and skill.skillData.showAverage and true or false
end

local function positive(v)
	if type(v) == "number" and v > 0 and v ~= math.huge then return v end
end

local function unitOf(output, showAverage)
	if output.Minion and positive(output.Minion.CombinedDPS) then return "per_minion" end
	if showAverage then return positive(output.CombinedDPS) and "per_use" or "dot" end
	return "per_s"
end

-- nil = PoB has no number (never 0).
local function dpsValue(output, unit)
	if unit == "per_minion" then return positive(output.Minion and output.Minion.CombinedDPS) end
	if unit == "dot" then return positive(output.TotalDotDPS) end
	return positive(output.CombinedDPS)
end

-- `unit` is decided on the loaded build and kept for before/after.
local function pick(output, showAverage, unit)
	local res = {}
	for _, key in ipairs(STAT_KEYS) do
		local v = output[key]
		if type(v) ~= "number" or v ~= v or v == math.huge or v == -math.huge then v = 0 end
		res[key] = v
	end
	res.showAverage = showAverage and 1 or 0
	for _, key in ipairs(EXTRA_KEYS) do putExtra(res, key, output[key]) end
	-- A minion or buff skill does not hit by itself: PoB's 0 means unknown, so are rate and chance.
	if output.AverageHit == 0 then
		res.HitChance = nil
	else
		putExtra(res, "AverageHit", averageHit(output))
		putExtra(res, "HitRate", output.HitSpeed or output.Speed)
	end
	res.dps = dpsValue(output, unit)
	return res
end

local calcFunc, calcBase, baseShowAverage, baseUnit, legacyTree

local function requireBuild()
	if not calcFunc then error("no build loaded", 0) end
end

-- Stats of the loaded build; builds on the legacy 0.5 passive tree are flagged for the caller.
local function loadedStats()
	local res = pick(calcBase, baseShowAverage, baseUnit)
	res.dps_unit = res.dps and baseUnit
	res.legacy_tree = legacyTree
	return res
end

-- The worn items' own numbers as PoB computed them (local mods, runes and quality applied).
local function itemValues()
	local build = main.modes.BUILD
	local tab, out = build.itemsTab, {}
	for name, slot in pairs(tab.slots) do
		local item = tab.items[slot.selItemId]
		if item and item.base then
			local v = { level = item.requirements and item.requirements.level }
			local w = item.weaponData and item.weaponData[slot.slotNum or 1]
			if w then
				v.weapon = { TotalDPS = w.TotalDPS, CritChance = w.CritChance, AttackRate = w.AttackRate, ReloadTime = w.ReloadTime }
				for _, t in ipairs({ "Physical", "Fire", "Cold", "Lightning", "Chaos" }) do
					v.weapon[t .. "Min"], v.weapon[t .. "Max"] = w[t .. "Min"], w[t .. "Max"]
				end
			end
			if item.base.armour and item.armourData then
				v.armour = { BlockChance = item.armourData.BlockChance }
				for _, key in ipairs({ "Armour", "Evasion", "EnergyShield" }) do
					v.armour[key] = item:GetArmourDataValue(key, build.characterLevel)
				end
			end
			out[name] = v
		end
	end
	return out
end

-- Before/after of a change to the loaded build. Without a number on both sides there is no percent
-- to give, so it is an error rather than a 0 delta.
local function beforeAfter(after)
	local b, r = pick(calcBase, baseShowAverage, baseUnit), pick(after, baseShowAverage, baseUnit)
	if not b.dps then error("PoB has no DPS number for the main skill", 0) end
	if not r.dps then error("PoB has no DPS number for the main skill with this change", 0) end
	local delta = {}
	for _, key in ipairs(STAT_KEYS) do delta[key] = r[key] - b[key] end
	delta.dps = r.dps - b.dps
	return b, r, delta
end

-- A fresh environment for one skill group, as calcFunc builds it. PoB's GlobalCache is not used:
-- it lacks default attacks and its minion numbers depended on the build loaded before.
local function skillEnv(override)
	local build = main.modes.BUILD
	local calcs = build.calcsTab.calcs
	local env = calcs.initEnv(build, "CALCULATOR", override)
	env.triggerSourceCache = {}
	calcs.perform(env, true)
	return env
end

local function showsAverage(env)
	local data = env.player.mainSkill.skillData
	return data.showAverage and true or false
end

-- Runs fn with `group`'s selected skill set to `index`; the field is restored even on error.
local function withSkill(group, index, fn)
	local old = group.mainActiveSkill
	group.mainActiveSkill = index
	local ok, a, b = pcall(fn)
	group.mainActiveSkill = old
	if not ok then error(a, 0) end
	return a, b
end

local ops = {}

-- PoB adds item- and tree-granted groups to the save's own list, and drops stale ones, so a
-- group's position does not tell whether the save has it: mark them as they are read.
local tagged
local function tagSavedGroups()
	if tagged then return end
	if not common.classes.SkillsTab then LoadModule("Classes/SkillsTab") end
	local class = common.classes.SkillsTab
	local loadSkill = class.LoadSkill
	class.LoadSkill = function(self, node, skillSetId)
		local set = self.skillSets[skillSetId]
		local before = set and #set.socketGroupList
		loadSkill(self, node, skillSetId)
		-- the position in the save: PoB may later drop a granted group and shift the ones after it
		if before and #set.socketGroupList > before then set.socketGroupList[#set.socketGroupList].fromSave = #set.socketGroupList end
	end
	tagged = true
end

function ops.version()
	return { pob = launch.versionNumber, jit = jit.version }
end

function ops.load(a)
	if type(a.xml) ~= "string" or a.xml == "" then error("load needs xml", 0) end
	calcFunc, calcBase, baseShowAverage, baseUnit, legacyTree = nil, nil, nil, nil, nil
	tagSavedGroups()
	-- PoB raises on a main skill mark below 1
	for _, name in ipairs({ "mainSocketGroup", "mainActiveSkill", "mainActiveSkillCalcs" }) do
		a.xml = a.xml:gsub("(%s" .. name .. '=")(%-?[%d%.]+)"', function(head, n)
			if (tonumber(n) or 1) < 1 then return head .. '1"' end
		end)
	end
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
	baseUnit = unitOf(calcBase, baseShowAverage)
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
	-- only for the item box: a PoB change here must not cost the build's numbers
	local ok, items = pcall(itemValues)
	res.items = ok and items or nil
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
	local after = calcFunc({ repSlotName = a.slot, repItem = item }, wantFull)
	local b, r, delta = beforeAfter(after)
	-- The same swap seen by other skills, each in its own unit; no number = no dps_pct.
	local extras = {}
	local groups = main.modes.BUILD.skillsTab.socketGroupList
	for i, pair in ipairs(type(a.extras) == "table" and a.extras or {}) do
		local g, index = pair[1], pair[2]
		if not groups[g] or type(index) ~= "number" then error("unknown extra skill", 0) end
		local x, y = withSkill(groups[g], index, function()
			local base = skillEnv({ mainSocketGroup = g })
			local unit = unitOf(base.player.output, showsAverage(base))
			local swapped = skillEnv({ mainSocketGroup = g, repSlotName = a.slot, repItem = item })
			return dpsValue(base.player.output, unit), dpsValue(swapped.player.output, unit)
		end)
		extras[i] = { group = g, index = index, dps_pct = x and y and (y - x) / x * 100 or nil }
	end
	-- FullDPS is only present when the build flags skills for it; otherwise it reads 0.
	return { before = b, after = r, delta = delta, extras = a.extras and extras or nil,
		full_dps_enabled = calcBase.FullDPS ~= nil }
end

-- Every active skill of the save's socket groups with its own number, each computed as if it were
-- the main skill. The build is left as it was.
function ops.skills()
	requireBuild()
	local build = main.modes.BUILD
	local calcs = build.calcsTab.calcs
	local list, count = {}, {}
	for _, s in ipairs(build.calcsTab.mainEnv.player.activeSkillList) do
		local group = s.socketGroup
		if group then
			count[group] = (count[group] or 0) + 1
			local g = isValueInArray(build.skillsTab.socketGroupList, group)
			-- Granted groups that are not in the save cannot be marked in its XML.
			if g and group.fromSave then
				list[#list + 1] = { group = group, g = g, index = count[group] }
			end
		end
	end
	local skills = {}
	for i, x in ipairs(list) do
		skills[i] = withSkill(x.group, x.index, function()
			local env = skillEnv({ mainSocketGroup = x.g })
			local skill = env.player.mainSkill
			local effect = skill.activeEffect.grantedEffect
			local unit = unitOf(env.player.output, showsAverage(env))
			local value = dpsValue(env.player.output, unit)
			local part
			if effect.statSets and #effect.statSets > 1 then
				local set = effect.statSets[skill.activeEffect.statSet.index]
				part = set and set.label
			elseif effect.parts and #effect.parts > 1 then
				local p = effect.parts[skill.skillPart]
				part = p and p.name
			end
			return {
				group = x.g, saved = x.group.fromSave, index = x.index, id = effect.id,
				name = calcs.getActiveSkillDisplayName(skill), part = part,
				value = value, unit = value and unit,
				granted = x.group.source ~= nil,
				triggered = skill.skillData.triggered and true or false,
			}
		end)
	end
	local control = build.configTab.varControls.enemyIsBoss
	local enemy = control and control.list[control.selIndex]
	enemy = enemy and enemy.val
	return { skills = skills, enemy = enemy ~= "None" and enemy or nil }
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
	local b, r, delta = beforeAfter(after)
	return { before = b, after = r, delta = delta }
end

-- The circle centre of the link `a` lists to `b`, or nil where PoB draws it straight or not at
-- all: PassiveTree.lua's connector loop and BuildConnector. The arc is always the shorter one.
-- The bend side comes from which node lists the link, so this runs before the ids are sorted.
local function arcCentre(tree, a, b, orbit)
	if a.id == b.id or a.type == "OnlyImage" or b.type == "OnlyImage"
		or a.ascendancyName ~= b.ascendancyName or a.classesStart or b.classesStart then
		return
	end
	local radius = orbit ~= 0 and tree.orbitRadii[math.abs(orbit) + 1]
	if radius then
		local r = radius * tree.scaleImage
		local dx, dy = b.x - a.x, b.y - a.y
		local dist = math.sqrt(dx * dx + dy * dy)
		if dist < r * 2 then
			local perp = math.sqrt(r * r - dist * dist / 4) * (orbit > 0 and 1 or -1)
			return a.x + dx / 2 + perp * (dy / dist), a.y + dy / 2 - perp * (dx / dist)
		end
	elseif orbit == 0 and a.g == b.g and a.o == b.o then
		local x, y = a.group.x * tree.scaleImage, a.group.y * tree.scaleImage
		if b.angle < a.angle then a, b = b, a end
		local span = b.angle - a.angle
		if math.abs(span - math.pi) < 1e-6 then
			-- Neither semicircle is shorter: move the centre a hair off the side PoB draws.
			local mid = (span >= math.pi and b or a).angle + math.pi / 2
			x, y = x - 0.01 * math.sin(mid), y + 0.01 * math.cos(mid)
		end
		return x, y
	end
end

-- Static passive-tree geometry exactly as PassiveTree:ProcessNode computed it (node.x/node.y),
-- no art. The boot already loaded the latest tree, so this needs no build and takes ~0.2 s.
function ops.tree(a)
	local opensBefore = imageOpens
	local version = a.version or "1_0"
	if type(version) ~= "string" or not version:match("^[%w_]+$") then error("bad tree version", 0) end
	local tree = main:LoadTree(version)
	local nodes, edges, arcs, seen, skipped = {}, {}, {}, {}, 0
	for id, n in pairs(tree.nodes) do
		if type(id) == "number" and n.x and n.y then
			local conns = {}
			for _, c in ipairs(n.connections or {}) do
				conns[#conns + 1] = c.id
				local lo, hi = math.min(n.id, c.id), math.max(n.id, c.id)
				local key = lo .. ":" .. hi
				if not seen[key] then
					seen[key] = true
					local orbit = c.orbit or 0
					edges[#edges + 1] = { lo, hi, orbit }
					local other = tree.nodes[c.id]
					if other and other.x then
						local x, y = arcCentre(tree, n, other, orbit)
						if x then arcs[#arcs + 1] = { lo, hi, x, y } end
					end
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
				stats = n.sd,
				locked = n.unlockConstraint and 1 or nil,
				choice = (n.isMultipleChoice or n.isMultipleChoiceOption or n.isMultipleChoiceVariant) and 1
					or nil,
				-- PassiveSpec:CountAllocNodes charges no point for these (starts aside)
				free = ((n.ascendancyName and n.isMultipleChoiceOption) or n.isFreeAllocate) and 1
					or nil,
			}
		else
			skipped = skipped + 1
		end
	end
	local groups = {}
	for gid, g in pairs(tree.groups) do groups[tostring(gid)] = { g.x, g.y } end
	return {
		version = tree.treeVersion, nodes = nodes, edges = edges, arcs = arcs, groups = groups,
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
		local err = tostring(res)
		-- PoB's own crash report is for the log, not for the user
		if err:find("\n") or err:match("%.lua:%d+") then
			ConPrintf("%s", err)
			err = "PoB could not calculate this build"
		end
		return json.encode({ ok = false, err = err })
	end
	return json.encode({ ok = true, res = res })
end
