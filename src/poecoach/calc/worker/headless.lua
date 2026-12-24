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
	"SpiritUnreserved", "EffectiveMovementSpeedMod", "ManaPerSecondCost", "ManaRegenRecovery",
	"LifeRegenRecovery", "LifeLeechRateTotal", "EnergyShieldRecharge", "StunThreshold",
	"ActiveMinionLimit",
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

local function rawDps(output, unit)
	if unit == "per_minion" then return output.Minion and output.Minion.CombinedDPS end
	if unit == "dot" then return output.TotalDotDPS end
	return output.CombinedDPS
end

-- nil = PoB has no number (never 0).
local function dpsValue(output, unit)
	return positive(rawDps(output, unit))
end

-- Infinite or NaN: no number to compare, but not a skill that stopped either.
local function dpsBroken(output, unit)
	local v = rawDps(output, unit)
	return type(v) == "number" and (v ~= v or v == math.huge or v == -math.huge)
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
	-- PoB leaves ReqX out when nothing asks for it: that is 0, not unknown.
	for _, a in ipairs({ "Str", "Dex", "Int" }) do
		if output["Req" .. a .. "String"] and not res["Req" .. a] then res["Req" .. a] = 0 end
	end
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
-- Of the loaded build only: slots whose item the player copied, saved items left out, and each
-- chosen extra skill's worn number. ops.load starts all three again.
local captured, ignored, unknownWorn, extraCache = {}, {}, {}, {}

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
-- to give, so it is an error rather than a 0 delta; with `mayStop`, a number lost by the change
-- is an answer of its own and delta.dps stays absent.
local function beforeAfter(after, mayStop)
	local b, r = pick(calcBase, baseShowAverage, baseUnit), pick(after, baseShowAverage, baseUnit)
	if not b.dps then error("PoB has no DPS number for the main skill", 0) end
	if not r.dps and not mayStop then
		error("PoB has no DPS number for the main skill with this change", 0)
	end
	local delta = {}
	for _, key in ipairs(STAT_KEYS) do delta[key] = r[key] - b[key] end
	delta.dps = r.dps and r.dps - b.dps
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

local function mainGroup()
	local build = main.modes.BUILD
	return build.skillsTab.socketGroupList[build.mainSocketGroup]
end

local function mainWeaponSet()
	return main.modes.BUILD.skillsTab:GetSocketGroupWeaponSet(mainGroup())
end

local function grantNames(item, out)
	for _, granted in ipairs(item and item.grantedSkills or {}) do
		local skill = data.skills[granted.skillId]
		out[skill and skill.name or granted.skillId] = true
	end
	return out
end

-- Points short of each attribute if an item's own attributes do not count towards its own
-- requirement: PoB counts them, and sources conflict on the game's rule. Reads the equipped items.
local function unaidedShort(output, set)
	local build = main.modes.BUILD
	local tab, db = build.itemsTab, build.calcsTab.mainEnv.player.modDB
	local out = {}
	for _, a in ipairs({ "Str", "Dex", "Int" }) do
		local worst = 0
		for name, slot in pairs(tab.slots) do
			local item = tab.items[slot.selItemId]
			if item and (not slot.weaponSet or slot.weaponSet == set) and (output["Req" .. a] or 0) > 0 then
				local base = slot.weaponSet and name:gsub(" Swap$", ""):gsub(" Set 3$", "") or name
				local need = output[a .. "RequirementsOn" .. base]
				local mods = item.modList or item.slotModList and item.slotModList[slot.slotNum or 1]
				if need and mods then
					local list = new("ModList"):ModList() -- an item keeps a plain array of mods
					list:AddList(mods)
					local own = list:Sum("BASE", nil, a) * (1 + db:Sum("INC", nil, a) / 100) * db:More(nil, a)
					worst = math.max(worst, math.floor(need - (output[a] or 0) + own + 0.5))
				end
			end
		end
		out["Unaided" .. a] = worst
	end
	return out
end

-- A saved off hand that a copied main hand cannot be held with (or the other way round) is not
-- worn together with it: leave it out of the loaded build. The player's record is not touched.
local function dropImpossibleOffHands()
	local tab = main.modes.BUILD.itemsTab
	local dropped = {}
	-- a copy of the same kind as the saved item is a pair the save shows (Titan's maul and shield)
	for name, id in pairs(captured) do
		local old, new = tab.items[id], tab.slots[name] and tab.items[tab.slots[name].selItemId]
		if old and new and old.base and new.base and old.type == new.type and old.base.subType == new.base.subType then
			captured[name] = nil
		end
	end
	for _, suffix in ipairs({ "", " Swap", " Set 3" }) do
		local first, second = "Weapon 1" .. suffix, "Weapon 2" .. suffix
		local slot = tab.slots[second]
		local off = slot and tab.items[slot.selItemId]
		if off and (captured[first] or captured[second])
			and not tab:IsItemValidForSlot(off, second, tab.activeItemSet, tab.lastWeaponFlagState) then
			slot.selItemId = 0
			if tab.activeItemSet[second] then tab.activeItemSet[second].selItemId = 0 end
			dropped[#dropped + 1] = second
		end
	end
	return dropped
end

-- {slot name = item id} of the save's active item set; empty slots left out.
local function savedSlots(xml)
	local items = xml:match("<Items[%s>].-</Items>") or ""
	local active = items:match('^<Items[^>]-activeItemSet="(%d+)"') or "1"
	local out = {}
	for attrs, body in items:gmatch("<ItemSet([^>]*)>(.-)</ItemSet>") do
		if attrs:match('%sid="(%d+)"') == active then
			for slot in body:gmatch("<Slot([^>]*)>") do
				local name, id = slot:match('%sname="([^"]*)"'), tonumber(slot:match('%sitemId="(%d+)"'))
				if name and id and id ~= 0 then out[name] = id end
			end
		end
	end
	return out
end

-- PoB empties a slot while it loads when it does not know the item's base, or when the off hand
-- cannot go with the main hand. Its numbers then lack that item: say so. Returns every such slot,
-- and as a set those with an unknown base, where a swap would be measured against nothing.
local function leftOut(xml, dropped)
	local tab, out, unknown = main.modes.BUILD.itemsTab, dropped, {}
	for name, id in pairs(savedSlots(xml)) do
		local slot = tab.slots[name]
		if slot and slot.selItemId == 0 and not isValueInArray(out, name) then
			out[#out + 1] = name
			unknown[name] = not tab.items[id] or nil
		end
	end
	table.sort(out)
	return out, unknown
end

-- A skill an item grants keeps its support gems when another item granting it takes the slot:
-- PoB ties the group to the item, and would start a new group without them.
local function followSlot(skillsTab, slotName, item)
	for _, granted in ipairs(item and item.grantedSkills or {}) do
		local old
		for _, group in ipairs(skillsTab.socketGroupList) do
			local gem = group.gemList[1]
			if group.slot == slotName and gem and gem.skillId == granted.skillId and (group.source or ""):match("^Item:") then
				if group.source == granted.source then -- it has its own
					old = nil
					break
				end
				old = old or group
			end
		end
		if old then old.source = granted.source end
	end
end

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
	-- PoB calls this once everything is read and before it calculates; the class has none itself
	class.PostLoad = function(self)
		local items = self.build.itemsTab
		for name, slot in pairs(items.slots) do followSlot(self, name, items.items[slot.selItemId]) end
	end
	tagged = true
end

function ops.version()
	return { pob = launch.versionNumber, jit = jit.version }
end

-- What PoB's Configuration tab can change: `sets[side]["Condition:X" or "Multiplier:X"]`, found by
-- trying every option, because PoB lists only some of them under the condition they set. And which
-- plain tick makes a condition true: `ticks[side][var] = option`; one that needs a number has none.
local configured
local function configurable()
	if configured then return configured end
	local found = { sets = { player = {}, enemy = {} }, ticks = { player = {}, enemy = {} } }
	-- stands in for the build: the boss options write to the real one's Configuration tab
	local nobody = setmetatable({}, { __index = function(t) return t end, __call = function(t) return t end })
	for _, option in ipairs(LoadModule("Modules/ConfigOptions")) do
		local values = option.type == "check" and { true } or option.type == "list" and {} or { 1 }
		for i, choice in ipairs(option.type == "list" and option.list or {}) do values[i] = choice.val end
		for _, value in ipairs(option.apply and option.type ~= "text" and values or {}) do
			local sets = { player = new("ModList"):ModList(), enemy = new("ModList"):ModList() }
			pcall(option.apply, value, sets.player, sets.enemy, nobody) -- what it set before an error counts
			for side, key in pairs({ player = "ifCond", enemy = "ifEnemyCond" }) do
				local listed = type(option[key]) == "table" and option[key] or { option[key] }
				for _, var in ipairs(listed) do found.sets[side]["Condition:" .. var] = true end
				for _, mod in ipairs(sets[side]) do
					found.sets[side][mod.name] = true
					local var = mod.name:match("^Condition:(.+)")
					if var and option.type == "check" and mod.value == true then
						local ticks, own = found.ticks[side], isValueInArray(listed, var)
						local named = not listed[1] and option.var:lower():sub(-#var) == var:lower()
						if own and not (ticks[var] and ticks[var].own) or named and not ticks[var] then
							ticks[var] = { option = option.var, own = own }
						end
					end
				end
			end
		end
	end
	configured = found
	return found
end

function ops.load(a)
	if type(a.xml) ~= "string" or a.xml == "" then error("load needs xml", 0) end
	calcFunc, calcBase, baseShowAverage, baseUnit, legacyTree = nil, nil, nil, nil, nil
	captured, ignored, unknownWorn, extraCache = {}, {}, {}, {}
	for name, id in (a.xml:match('poecoachCaptured="([^"]*)"') or ""):gmatch("([^,:]+):(%d+)") do
		captured[name] = tonumber(id) -- the saved item's id
	end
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
				error({ code = "legacy_tree", msg = "legacy tree 0_5 not installed: install it in Settings \u{2192} Engine" }, 0)
			end
			error({ code = "tree_version", msg = "this build uses passive tree version " .. version
				.. ", which the PoB engine does not include" }, 0)
		end
		f:close()
	end
	main:SetMode("BUILD", false, "poecoach", a.xml)
	frame()
	local build = main.modes.BUILD
	if main.newMode or main.mode ~= "BUILD" or not build.calcsTab then
		error("PoB could not load this build", 0)
	end
	ignored = dropImpossibleOffHands()
	if ignored[1] then build.calcsTab:BuildOutput() end
	ignored, unknownWorn = leftOut(a.xml, ignored)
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
	res.weapon_set = mainWeaponSet()
	res.ignored = ignored[1] and ignored or nil
	res.loaded = {
		class = class and class.integerId,
		ascendancy = asc and asc.internalId or "",
		allocated = allocated,
		level = build.characterLevel,
	}
	pcall(configurable) -- here, so that the first item doesn't wait for it
	-- only for the item box: a PoB change here must not cost the build's numbers
	local ok, items = pcall(itemValues)
	res.items = ok and items or nil
	return res
end

function ops.stats(a)
	requireBuild()
	local res = loadedStats()
	if a.recalc then
		-- from the tables as they are now, not the numbers kept at load
		local _, base = main.modes.BUILD.calcsTab.calcs.getMiscCalculator(main.modes.BUILD)
		local kept = res
		res = pick(base, baseShowAverage, baseUnit)
		res.dps_unit, res.legacy_tree = res.dps and baseUnit, kept.legacy_tree
		res.weapon_set, res.ignored = kept.weapon_set, kept.ignored
	end
	-- every socket group PoB holds now, so a granted one left behind by a swap shows
	res.groups = {}
	for i, group in ipairs(main.modes.BUILD.skillsTab.socketGroupList) do
		local gem = group.gemList[1]
		res.groups[i] = (group.source or "") .. "|" .. (gem and gem.skillId or "")
	end
	return res
end

-- Runs fn as if the player had ticked these conditions (names as in the item facts) in PoB's
-- Configuration, for the worn items as well as the new one, and unticks them, also on error.
local function withConditions(names, fn)
	local build = main.modes.BUILD
	local tab = build.configTab
	local input = tab.configSets[tab.activeConfigSetId].input
	local ticks = {}
	for i, name in ipairs(names) do
		local enemy = name:match("^Enemy:(.+)")
		local tick = configurable().ticks[enemy and "enemy" or "player"][enemy or name]
		if not tick then
			error({ code = "no_switch", msg = "PoB has no switch for the condition " .. name }, 0)
		end
		ticks[i] = tick.option
	end
	local old = {}
	for _, var in ipairs(ticks) do old[var] = { input[var] } end
	local modList, enemyModList = tab.modList, tab.enemyModList
	local func, base, extras = calcFunc, calcBase, extraCache
	local ok, res = pcall(function()
		for _, var in ipairs(ticks) do input[var] = true end
		tab:BuildModList()
		calcFunc, calcBase = build.calcsTab.calcs.getMiscCalculator(build)
		extraCache = {}
		return fn()
	end)
	for var, value in pairs(old) do input[var] = value[1] end
	tab.modList, tab.enemyModList = modList, enemyModList
	calcFunc, calcBase, extraCache = func, base, extras
	if not ok then error(res, 0) end
	return res
end

local function addOnce(list, value)
	if not isValueInArray(list, value) then list[#list + 1] = value end
end

-- Can any of these skills use a mod with this limit ("Attack Damage", "with Hits")? Only the limits
-- a new weapon can't lift are looked at, and curses, auras and warcries help from the side.
local function anySkillUses(mod, skills)
	if mod.name == "MinionModifier" then
		for _, skill in ipairs(skills) do
			if skill.minion then return true end
		end
		return false
	end
	local flags, keywords = mod.flags or 0, mod.keywordFlags or 0
	if bit.band(keywords, bit.bor(KeywordFlag.Curse, KeywordFlag.Aura, KeywordFlag.Warcry)) ~= 0 then return true end
	local need = bit.band(flags, bit.bor(ModFlag.Attack, ModFlag.Spell, ModFlag.Hit))
	if bit.band(flags, ModFlag.Melee) ~= 0 then need = bit.bor(need, ModFlag.Attack) end
	local limits = bit.bor(KeywordFlag.Attack, KeywordFlag.Spell, KeywordFlag.Hit)
	local only = bit.band(keywords, bit.bnot(bit.bor(limits, KeywordFlag.MatchAll))) == 0 and bit.band(keywords, limits) or 0
	for _, skill in ipairs(skills) do
		local cfg = skill.skillCfg
		if not cfg or bit.band(cfg.flags, need) == need
			and (only == 0 or bit.band(cfg.keywordFlags, only) ~= 0) then return true end
	end
	return false
end

-- Adds what `mod` waits for and PoB's Configuration says is not so in the loaded build, so it counts
-- for 0: a condition, or a count (charges, rage, distance) that is 0 or on the wrong side of its
-- limit. What PoB works out by itself (weapon types, attributes) is a true 0 and stays out, as does
-- a mod none of `skills` could use. `own` is the side the mod sits on.
local function untickedConditions(mod, out, skills, own)
	if skills and not anySkillUses(mod, skills) then return end
	local env = main.modes.BUILD.calcsTab.mainEnv
	own = own or "player"
	for _, tag in ipairs(mod) do
		local side = own
		if tag.actor == "enemy" then
			side = own == "enemy" and "player" or "enemy"
		elseif tag.actor then
			side = "player" -- the parent of a minion
		end
		local db = side == "enemy" and env.enemyDB or env.player.modDB
		local sets, ticks = configurable().sets[side], configurable().ticks[side]
		local vars, names, met = tag.varList or { tag.var }, {}, false
		if (tag.type == "Condition" or tag.type == "ActorCondition") and not tag.neg then
			for _, var in ipairs(vars) do
				if db:GetCondition(var) then met = true end
				local buff = var:gsub("^AffectedBy", "") -- PoB sets the one from the other
				if sets["Condition:" .. var] then
					names[#names + 1] = var
				elseif sets["Condition:" .. buff] then
					names[#names + 1] = buff
				end
			end
		elseif tag.type == "Multiplier" or tag.type == "MultiplierThreshold" then
			local count = 0
			for _, var in ipairs(vars) do
				count = count + db:GetMultiplier(var)
				local charge = var:gsub("^Removable", ""):match("^%a+Charges?$")
				local name = charge or var:gsub("^RageEffect$", "Rage")
				if charge or sets["Multiplier:" .. var] or sets["Multiplier:" .. name .. "Stack"] then
					-- never the name of a tick: that would set the condition, not the count
					names[#names + 1] = ticks[name] and name .. "Count" or name
				end
			end
			if tag.type == "Multiplier" then
				met = math.floor(count / (tag.div or 1) + 0.0001) ~= 0
			else
				local limit = tag.threshold or db:GetMultiplier(tag.thresholdVar)
				if tag.equals then met = count == limit elseif tag.upper then met = count <= limit else met = count >= limit end
			end
		elseif (tag.type == "PerStat" or tag.type == "StatThreshold") and tag.stat and tag.stat:match("Charges$") then
			local stats = env.player.output
			local count = stats[tag.stat] or 0
			local limit = tag.threshold or stats[tag.thresholdStat] or 1
			if tag.upper then met = count <= limit else met = count >= limit end
			names[1] = (tag.stat:gsub("^Removable", ""):gsub("s$", ""))
		end
		if not met then
			for _, name in ipairs(names) do addOnce(out, side == "enemy" and "Enemy:" .. name or name) end
		end
	end
	-- a mod granted to minions, allies or enemies carries its own tags
	if type(mod.value) == "table" and mod.value.mod then
		untickedConditions(mod.value.mod, out, nil, mod.name == "EnemyModifier" and "enemy" or own)
	end
end

-- What item lines wait for that nothing in PoB ever makes true, whatever the build or the Configuration
-- says. Found by checking every item line of v0.26.0 against PoB's code: look again with a new PoB.
local NEVER_TRUE = { player = { HaveBestialMinion = true }, enemy = { Curse = true, Shock = true, Attack = true } }

-- Does PoB read this mod and then never count it? `own` as in untickedConditions.
local function neverCounts(mod, own)
	own = own or "player"
	for _, tag in ipairs(mod) do
		if (tag.type == "Condition" or tag.type == "ActorCondition") and not tag.neg then
			local side = own
			if tag.actor then side = tag.actor == "enemy" and own == "player" and "enemy" or "player" end
			local vars = tag.varList or { tag.var }
			local never = vars[1] ~= nil -- a tag can name an actor and no condition
			for _, var in ipairs(vars) do never = never and NEVER_TRUE[side][var] end
			if never then return true end
		end
	end
	return type(mod.value) == "table" and mod.value.mod
		and neverCounts(mod.value.mod, mod.name == "EnemyModifier" and "enemy" or own) or false
end

local MOD_LINE_LISTS = { "enchantModLines", "runeModLines", "implicitModLines", "explicitModLines" }

-- Lines PoB reads without a mod of their own because nothing is missing from the numbers: they
-- are about the item (the values shown already hold them), or do nothing.
local ITEM_ONLY = { "Modifier magnitudes", "Modifiers? allowed", "Effect of %a+fixes$", "Maximum Quality", "^Catalysts",
	"^Can ", "^Historic$", "^Survival$", "^Raven%-Touched$", "^Extra gore$", "gains bonuses from Socketed",
	"^Passives in radius are Conquered", "^Reflects opposite Ring$" }
local function itemOnly(line)
	for _, pattern in ipairs(ITEM_ONLY) do
		if line:find(pattern) then return true end
	end
	return false
end

-- What the numbers do not say about an item: lines PoB cannot read or reads but never counts,
-- conditions (also per line, as one line can wait for many), granted skills.
local function addItemFacts(item, facts, skills)
	for _, name in ipairs(MOD_LINE_LISTS) do
		for _, modLine in ipairs(item[name] or {}) do
			if not modLine.disabled and not modLine.bonded and item:CheckModLineVariant(modLine) then
				if modLine.extra or not modLine.modList[1] and not itemOnly(modLine.line) then
					addOnce(facts.unread, modLine.line)
				end
				local waits = {}
				for _, mod in ipairs(modLine.modList) do
					if neverCounts(mod) then
						if not skills or anySkillUses(mod, skills) then addOnce(facts.unread, modLine.line) end
					else
						untickedConditions(mod, waits, skills)
					end
				end
				if waits[1] then facts.condition_lines[#facts.condition_lines + 1] = waits end
				for _, var in ipairs(waits) do addOnce(facts.conditions, var) end
			end
		end
	end
	for _, granted in ipairs(item.grantedSkills or {}) do
		local skill = data.skills[granted.skillId]
		addOnce(facts.grants, skill and skill.name or granted.skillId)
	end
end

local function noFacts()
	return { unread = {}, conditions = {}, condition_lines = {}, grants = {} }
end

-- Puts the new items into the build's own slots, runs fn, and puts the worn ones back, also on
-- error. PoB's repSlotName override is not used: it reads a sceptre as two-handed and drops the
-- shield. fn gets the worn items that went away and the off-hand slots a new main hand emptied;
-- both are returned too.
local function withSwaps(swaps, fn)
	local tab = main.modes.BUILD.itemsTab
	local function held(name)
		local item = tab.slots[name] and tab.items[tab.slots[name].selItemId]
		return item and item.type
	end
	local worn = {}
	for name in pairs(tab.slots) do worn[name] = held(name) end
	-- With the keystones as PoB's own calc read them (Giant's Blood and the like). A save can also
	-- hold a pair that reading refuses; PoB counts it, so the same kinds of item stay a pair. Not
	-- so for a copied item: the game never showed the two together.
	local function allowed(item, slotName)
		if tab:IsItemValidForSlot(item, slotName, tab.activeItemSet, tab.lastWeaponFlagState) then return true end
		if not slotName:match("^Weapon [12]") then return false end
		local first, second = slotName:gsub("^Weapon 2", "Weapon 1"), slotName:gsub("^Weapon 1", "Weapon 2")
		if captured[first] or captured[second] then return false end
		return worn[first] ~= nil and worn[second] ~= nil and held(first) == worn[first] and held(second) == worn[second]
	end
	local saved, temp, removed, emptied = {}, {}, {}, {}
	local function put(name, id)
		local slot, set = tab.slots[name], tab.activeItemSet[name]
		if not saved[name] then
			saved[name] = { slot.selItemId, set and set.selItemId }
			removed[#removed + 1] = tab.items[slot.selItemId]
		end
		slot.selItemId = id
		if set then set.selItemId = id end
	end
	local ok, err = pcall(function()
		for i, swap in ipairs(swaps) do
			local id = 0
			if swap.item then
				id = -i
				temp[#temp + 1] = id
				swap.item.id, tab.items[id] = id, swap.item
			end
			put(swap.slot, id)
		end
		for _, swap in ipairs(swaps) do
			local main1 = swap.slot:match("^Weapon 2") and swap.slot:gsub("^Weapon 2", "Weapon 1")
			if swap.item and not allowed(swap.item, swap.slot) then
				local weapon = main1 and tab.items[tab.slots[main1].selItemId]
				error({ code = "illegal_slot", msg = not main1 and "this item cannot go in " .. swap.slot
					or swap.item.type == "Quiver" and "needs a bow"
					or weapon and not weapon.base.tags.onehand and "needs a one-hand weapon"
					or "can't be held with your main-hand weapon" }, 0)
			end
		end
		-- a new main hand takes off a worn off hand it cannot be held with, as the game does
		for _, swap in ipairs(swaps) do
			if swap.slot:match("^Weapon 1") then
				local offName = swap.slot:gsub("^Weapon 1", "Weapon 2")
				local off = tab.slots[offName] and tab.items[tab.slots[offName].selItemId]
				if off and not saved[offName] and not allowed(off, offName) then
					put(offName, 0)
					emptied[#emptied + 1] = offName
				end
			end
		end
		fn(removed, emptied)
	end)
	for name, ids in pairs(saved) do
		tab.slots[name].selItemId = ids[1]
		if tab.activeItemSet[name] then tab.activeItemSet[name].selItemId = ids[2] end
	end
	for _, id in ipairs(temp) do tab.items[id] = nil end
	if not ok then error(err, 0) end
	return removed, emptied
end

local function shallow(t)
	local out = {}
	for k, v in pairs(t) do out[k] = v end
	return out
end

local function refill(t, from)
	wipeTable(t)
	for k, v in pairs(from) do t[k] = v end
end

-- PoB adds and drops the groups items grant only in its "MAIN" pass, which edits the build's own
-- tables. Runs that pass for the items now in the slots, then fn; returns a function that puts
-- every group, gem and selection back exactly (call it after the worn items are back).
local function resyncGrantedSkills()
	local build = main.modes.BUILD
	local tab, items = build.skillsTab, build.itemsTab
	local calcs = build.calcsTab.calcs
	local list = tab.socketGroupList
	local removedList = tab.skillSets[tab.activeSkillSetId].removedSocketGroupList
	local order, groups, gems = shallow(list), {}, {}
	for _, group in ipairs(list) do
		groups[group] = shallow(group)
		if group.gemList then
			groups[group.gemList] = shallow(group.gemList)
			for _, gem in ipairs(group.gemList) do gems[gem] = shallow(gem) end
		end
	end
	local removed, mainIndex = shallow(removedList), build.mainSocketGroup
	local calcsIndex, display = build.calcsTab.input.skill_number, tab.displayGroup
	local flags = items.lastWeaponFlagState
	local function back()
		refill(list, order)
		for t, copy in pairs(groups) do refill(t, copy) end
		for gem, copy in pairs(gems) do refill(gem, copy) end
		refill(removedList, removed)
		build.mainSocketGroup, build.calcsTab.input.skill_number, tab.displayGroup = mainIndex, calcsIndex, display
		items.lastWeaponFlagState = flags
	end
	return function()
		back()
		-- once more for what the pass sets outside the skill lists (passives granted by items)
		local ok, err = pcall(calcs.initEnv, build, "MAIN")
		back()
		if not ok then error(err, 0) end
	end
end

-- A skill the new weapon can't use still runs when another weapon set can use it: PoB's own check,
-- as on a fresh load, moves each group to a set that can. Call it with the new items in the slots
-- and after resyncGrantedSkills, whose undo puts the groups' sets back.
local function moveToUsableSets()
	local build = main.modes.BUILD
	local tab, revision = build.skillsTab, build.outputRevision
	tab.AddUndoState = function() end -- hides the class method: a check is not an edit
	build.outputRevision = revision + 1 -- else PoB reuses what it knew about the worn weapons
	local ok, err = pcall(function()
		tab:ReconcileSocketGroupWeaponSets(build.calcsTab.calcs.initEnv(build, "MAIN"))
	end)
	tab.AddUndoState, tab.weaponSetValidityCache = nil, nil
	build.outputRevision = revision
	if not ok then error(err, 0) end
end

-- Where `group` sits now, or a group granting the same skill, in weapon set `set` if one does; nil
-- = nothing grants it any more. Second result: the weapon set it runs from, if that is not `set`.
local function findGroup(group, skillId, set)
	local tab = main.modes.BUILD.skillsTab
	local list = tab.socketGroupList
	local i = isValueInArray(list, group)
	if not i then
		for index, other in ipairs(list) do
			local gem = other.gemList[1]
			if other.source and gem and gem.skillId == skillId then
				local here = tab:GetSocketGroupWeaponSet(other) == set
				if here or not i then i = index end
				if here then break end
			end
		end
	end
	local at = i and tab:GetSocketGroupWeaponSet(list[i])
	return i, at ~= set and at or nil
end

-- Gives a new item the runes and quality of the worn one, as the player could: only into sockets
-- that are all empty and enough, only up to the base's normal quality, never on an item that can't
-- be changed. Returns what it did.
local function matchWorn(item, worn)
	local done = {}
	if not worn or item.corrupted or item.mirrored or item.sanctified then return done end
	local runes = {}
	for _, name in ipairs(worn.runes or {}) do
		if name ~= "None" then runes[#runes + 1] = name end
	end
	if runes[1] and not item.runeModLines[1] and #runes <= item.itemSocketCount then
		for i = 1, item.itemSocketCount do item.runes[i] = runes[i] or "None" end
		item:UpdateRunes()
		if item.runeModLines[1] then done[#done + 1] = "runes" end
	end
	local quality = math.min(worn.quality or 0, item.base.quality or 0)
	if quality > (item.quality or 0) then
		item.quality = quality
		done[#done + 1] = "quality"
	end
	item:BuildModList()
	return done
end

local function evalItem(a)
	local build = main.modes.BUILD
	local swaps, matched = {}, nil
	if a.swaps == nil then
		if type(a.slot) ~= "string" or a.slot == "" then error("eval_item needs a slot", 0) end
		if type(a.text) ~= "string" or a.text == "" then error("eval_item needs item text", 0) end
	elseif type(a.swaps) ~= "table" or #a.swaps == 0 then
		error("eval_item needs swaps", 0)
	end
	-- every item is built before any slot is touched
	for i, swap in ipairs(a.swaps or { { slot = a.slot, text = a.text } }) do
		if not build.itemsTab.slots[swap.slot] then error("unknown slot: " .. tostring(swap.slot), 0) end
		local item
		if type(swap.text) == "string" and swap.text ~= "" then
			item = new("Item"):Item(swap.text)
			-- An unknown base leaves item.base nil; that must be an error, not a zero delta.
			if not item.base then error({ code = "unknown_base", msg = "unknown item base" }, 0) end
		end
		if unknownWorn[swap.slot] then
			error({ code = "worn_unknown", msg = "PoB does not know the base of the item worn in " .. swap.slot }, 0)
		end
		if a.match_worn and item then
			local tab = build.itemsTab
			matched = matchWorn(item, tab.items[tab.slots[swap.slot].selItemId])
		end
		swaps[i] = { slot = swap.slot, item = item }
	end
	-- The same swap seen by other skills, each in its own unit; no number = no dps_pct.
	-- Their numbers as worn are taken before any slot changes, once per loaded build.
	local groups = build.skillsTab.socketGroupList
	local asked = {}
	for i, pair in ipairs(type(a.extras) == "table" and a.extras or {}) do
		local g, index = pair[1], pair[2]
		if not groups[g] or type(index) ~= "number" then error("unknown extra skill", 0) end
		local key = g .. ":" .. index
		if not extraCache[key] then
			local x = { g = g, index = index }
			withSkill(groups[g], index, function()
				local env = skillEnv({ mainSocketGroup = g })
				x.unit = unitOf(env.player.output, showsAverage(env))
				x.base = dpsValue(env.player.output, x.unit)
				x.skill = env.player.mainSkill
				x.name = x.skill.activeEffect.grantedEffect.name
				x.set = build.skillsTab:GetSocketGroupWeaponSet(groups[g])
				local gem = groups[g].gemList[1]
				x.id = gem and gem.skillId
			end)
			extraCache[key] = x
		end
		asked[i] = shallow(extraCache[key])
		asked[i].group = groups[g]
	end
	local worn = mainGroup()
	local mainEffect = build.calcsTab.mainEnv.player.mainSkill.activeEffect.grantedEffect
	local mainName = mainEffect.name
	local ownSet = mainWeaponSet()
	local wornShort = unaidedShort(calcBase, ownSet)
	local function grants(items)
		for _, item in ipairs(items) do
			if item.grantedSkills and item.grantedSkills[1] then return true end
		end
	end
	local after, afterShort, lost, gone, restore, ownAfter, fallsBack
	local ok, removed, emptied = pcall(withSwaps, swaps, function(removedItems)
		local new = {}
		for _, swap in ipairs(swaps) do new[#new + 1] = swap.item end
		local output, list = nil, build.skillsTab.socketGroupList
		local function resync()
			if restore then return end
			restore = resyncGrantedSkills()
			for _, swap in ipairs(swaps) do followSlot(build.skillsTab, swap.slot, swap.item) end
		end
		local function runsFrom(set)
			if set then fallsBack = { name = mainName, set = set } end
		end
		-- no list of what came off means the tab was never touched: nothing to resync
		if removedItems and (grants(new) or grants(removedItems)) then
			resync()
			build.calcsTab.calcs.initEnv(build, "MAIN")
			local i, otherSet = findGroup(worn, mainEffect.id, ownSet)
			gone = not i
			build.mainSocketGroup = i or math.min(build.mainSocketGroup, math.max(#list, 1))
			output = build.calcsTab.calcs.getMiscCalculator(build)({}, a.full_dps and true or false)
			if otherSet then -- granted there too: those numbers are not the new item's
				runsFrom(otherSet)
				ownAfter = skillEnv({ mainSocketGroup = i, weaponSet = ownSet }).player.output
			end
		else
			output = calcFunc({}, a.full_dps and true or false)
		end
		if not gone and dpsBroken(output, baseUnit) then
			error({ code = "no_numbers", msg = "PoB's DPS with this change is not a finite number" }, 0)
		end
		after = output
		local function ask(x)
			local i, otherSet = findGroup(x.group, x.id, x.set)
			x.back = otherSet
			if i then
				withSkill(list[i], x.index, function()
					local env = skillEnv({ mainSocketGroup = i })
					x.after = dpsValue(env.player.output, x.unit)
					x.broken = dpsBroken(env.player.output, x.unit)
				end)
			end
		end
		local function stopped(x) return x.base and not x.after and not x.broken end
		for _, x in ipairs(asked) do ask(x) end
		local mainStops = not gone and baseUnit and not dpsValue(output, baseUnit)
		local extraStops = false
		for _, x in ipairs(asked) do extraStops = extraStops or stopped(x) end
		if removedItems and (mainStops or extraStops) then
			resync()
			moveToUsableSets()
			local i, otherSet = findGroup(worn, mainEffect.id, ownSet)
			build.mainSocketGroup = i or build.mainSocketGroup -- the pass above can reorder the groups
			if mainStops and otherSet then
				local moved = build.calcsTab.calcs.getMiscCalculator(build)({}, a.full_dps and true or false)
				if dpsValue(moved, baseUnit) then
					-- what the new item asks for only shows in its own set's numbers
					ownAfter, after = ownAfter or output, moved
					runsFrom(otherSet)
				end
			end
			for _, x in ipairs(asked) do
				if stopped(x) then ask(x) end
			end
		end
		if not dpsValue(after, baseUnit) then fallsBack = nil end
		afterShort = unaidedShort(ownAfter or after, ownSet)
		local still = {}
		for _, slot in pairs(build.itemsTab.slots) do grantNames(build.itemsTab.items[slot.selItemId], still) end
		local had = {}
		for _, item in ipairs(removedItems or {}) do grantNames(item, had) end
		lost = {}
		for name in pairs(had) do
			if not still[name] then lost[#lost + 1] = name end
		end
		table.sort(lost)
	end)
	-- the worn items are back by now, also after an error
	if restore then restore() end
	if not ok then error(removed, 0) end
	local b, r, delta = beforeAfter(after, true)
	if gone then r.dps, delta.dps = nil, nil end
	local stops, extras = {}, {}
	if not r.dps then stops[1] = mainName end
	for i, x in ipairs(asked) do
		local stopped = x.base and not x.after and not x.broken
		if stopped then addOnce(stops, x.name) end
		extras[i] = { group = x.g, index = x.index, name = x.name, stops = stopped and true or false,
			falls_back = x.after and x.back or nil,
			dps_pct = x.base and x.after and (x.after - x.base) / x.base * 100 or nil }
	end
	-- only words about the items: a PoB change here must not cost the numbers
	local readable, facts = pcall(function()
		local out = { new = noFacts(), worn = noFacts() }
		local skills = { build.calcsTab.mainEnv.player.mainSkill }
		for _, x in ipairs(asked) do skills[#skills + 1] = x.skill end
		out.new.level = 0
		for _, swap in ipairs(swaps) do
			if swap.item then
				addItemFacts(swap.item, out.new, skills)
				local need = swap.item.requirements and swap.item.requirements.level or 0
				out.new.level = math.max(out.new.level, need)
			end
		end
		for _, item in ipairs(removed) do addItemFacts(item, out.worn, skills) end
		return out
	end)
	if not readable then ConPrintf("item facts: %s", tostring(facts)) end
	-- FullDPS is only present when the build flags skills for it; otherwise it reads 0.
	return { before = b, after = r, delta = delta, extras = a.extras and extras or nil,
		stops = stops[1] and stops or nil, item = readable and facts or nil,
		lost_grants = lost, emptied = emptied, ignored = ignored, matched = matched,
		weapon_set = ownSet,
		-- the main skill now runs from another weapon set; `own_after` is the compared set's side
		falls_back = fallsBack, own_after = ownAfter and pick(ownAfter, baseShowAverage, baseUnit) or nil,
		-- apart from before/after, which hold what a fresh load's stats hold
		unaided = { before = wornShort, after = afterShort },
		full_dps_enabled = calcBase.FullDPS ~= nil }
end

-- `slot` + `text`, or `swaps` = { { slot, text } } where a missing text empties the slot. With
-- `conditions` both sides are computed as if those were ticked; `match_worn` gives the new item
-- the worn one's runes and quality.
function ops.eval_item(a)
	requireBuild()
	if type(a.conditions) == "table" and a.conditions[1] then
		return withConditions(a.conditions, function() return evalItem(a) end)
	end
	return evalItem(a)
end

-- Per mod group that can appear on the item worn in `slot`, a middle roll of the best tier up to
-- `level`. Left out: lines PoB can't read, and lines behind a condition that isn't true.
function ops.mod_groups(a)
	requireBuild()
	local tab = main.modes.BUILD.itemsTab
	local slot = tab.slots[a.slot]
	if not slot then error("unknown slot: " .. tostring(a.slot), 0) end
	if type(a.level) ~= "number" then error("mod_groups needs a level", 0) end
	local item = tab.items[slot.selItemId]
	if not item or not item.base or not item.affixes then
		error({ code = "empty_slot", msg = "PoB has no item in " .. a.slot }, 0)
	end
	local best = {}
	for id, mod in pairs(item.affixes) do
		if (mod.type == "Prefix" or mod.type == "Suffix") and mod.level <= a.level
			and item:GetModSpawnWeight(mod) > 0 then
			local held = best[mod.group]
			if not held or mod.level > held.mod.level or mod.level == held.mod.level and id < held.id then
				best[mod.group] = { id = id, mod = mod }
			end
		end
	end
	local groups = {}
	for group, held in pairs(best) do
		local lines, counts = {}, true
		for i, line in ipairs(held.mod) do
			lines[i] = itemLib.applyRange(line, 0.5, 1)
			for part in lines[i]:gmatch("[^\n]+") do
				local mods, extra = modLib.parseMod(part)
				local waits = {}
				for _, mod in ipairs(mods or {}) do
					untickedConditions(mod, waits)
					counts = counts and not neverCounts(mod)
				end
				counts = counts and mods and mods[1] and not extra and not waits[1]
			end
		end
		if counts and lines[1] then
			groups[#groups + 1] = { group = group, level = held.mod.level, lines = lines }
		end
	end
	table.sort(groups, function(x, y) return x.group < y.group end)
	return { groups = groups }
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
		-- a refusal the caller branches on carries a code
		if type(res) == "table" and res.code then
			return json.encode({ ok = false, err = res.msg, code = res.code })
		end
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
