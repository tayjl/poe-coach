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
local captured, ignored, extraCache = {}, {}, {}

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
local function unaidedShort(output)
	local build = main.modes.BUILD
	local tab, db, set = build.itemsTab, build.calcsTab.mainEnv.player.modDB, mainWeaponSet()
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
	captured, ignored, extraCache = {}, {}, {}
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
	ignored = dropImpossibleOffHands()
	if ignored[1] then build.calcsTab:BuildOutput() end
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

-- Vars the Configuration tab can tick: a line behind one of these counts only when it is true.
local tickable
local function tickableConditions()
	if tickable then return tickable end
	tickable = { player = {}, enemy = {} }
	for _, option in ipairs(LoadModule("Modules/ConfigOptions")) do
		for key, side in pairs({ ifCond = "player", ifEnemyCond = "enemy" }) do
			local vars = option[key]
			for _, var in ipairs(type(vars) == "table" and vars or { vars }) do tickable[side][var] = true end
		end
	end
	return tickable
end

local function addOnce(list, value)
	if not isValueInArray(list, value) then list[#list + 1] = value end
end

-- Adds the conditions `mod` waits for that are not true in the loaded build, so it counts for 0.
local function untickedConditions(mod, out)
	local env = main.modes.BUILD.calcsTab.mainEnv
	for _, tag in ipairs(mod) do
		local side = tag.type == "Condition" and "player"
			or tag.type == "ActorCondition" and tag.actor == "enemy" and "enemy"
		if side and not tag.neg then
			local db = side == "enemy" and env.enemyDB or env.player.modDB
			local names, met = {}, false
			for _, var in ipairs(tag.varList or { tag.var }) do
				if db.conditions[var] or db:Flag(nil, "Condition:" .. var) then met = true end
				if tickableConditions()[side][var] then names[#names + 1] = var end
			end
			if not met then
				for _, var in ipairs(names) do addOnce(out, side == "enemy" and "Enemy:" .. var or var) end
			end
		end
	end
	-- a mod granted to minions or allies carries its own tags
	if type(mod.value) == "table" and mod.value.mod then untickedConditions(mod.value.mod, out) end
end

local MOD_LINE_LISTS = { "enchantModLines", "runeModLines", "implicitModLines", "explicitModLines" }

-- What the numbers do not say about an item: lines PoB cannot read, conditions, granted skills.
local function addItemFacts(item, facts)
	for _, name in ipairs(MOD_LINE_LISTS) do
		for _, modLine in ipairs(item[name] or {}) do
			if not modLine.disabled and not modLine.bonded and item:CheckModLineVariant(modLine) then
				if modLine.extra then addOnce(facts.unread, modLine.line) end
				for _, mod in ipairs(modLine.modList) do untickedConditions(mod, facts.conditions) end
			end
		end
	end
	for _, granted in ipairs(item.grantedSkills or {}) do
		local skill = data.skills[granted.skillId]
		addOnce(facts.grants, skill and skill.name or granted.skillId)
	end
end

local function noFacts()
	return { unread = {}, conditions = {}, grants = {} }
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
	return function()
		-- once more for what the pass sets outside the skill lists (passives granted by items)
		calcs.initEnv(build, "MAIN")
		refill(list, order)
		for t, copy in pairs(groups) do refill(t, copy) end
		for gem, copy in pairs(gems) do refill(gem, copy) end
		refill(removedList, removed)
		build.mainSocketGroup, build.calcsTab.input.skill_number, tab.displayGroup = mainIndex, calcsIndex, display
		items.lastWeaponFlagState = flags
	end
end

-- Where `group` sits now, or a group granting the same skill; nil = nothing grants it any more.
local function findGroup(group, skillId)
	local list = main.modes.BUILD.skillsTab.socketGroupList
	local i = isValueInArray(list, group)
	if i then return i end
	for index, other in ipairs(list) do
		local gem = other.gemList[1]
		if other.source and gem and gem.skillId == skillId then return index end
	end
end

-- `slot` + `text`, or `swaps` = { { slot, text } } where a missing text empties the slot.
function ops.eval_item(a)
	requireBuild()
	local build = main.modes.BUILD
	local swaps = {}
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
			if not item.base then error("unknown item base", 0) end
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
				x.name = env.player.mainSkill.activeEffect.grantedEffect.name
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
	local wornShort = unaidedShort(calcBase)
	local function grants(items)
		for _, item in ipairs(items) do
			if item.grantedSkills and item.grantedSkills[1] then return true end
		end
	end
	local after, afterShort, lost, gone, restore
	local ok, removed, emptied = pcall(withSwaps, swaps, function(removedItems)
		local new = {}
		for _, swap in ipairs(swaps) do new[#new + 1] = swap.item end
		local output, list = nil, build.skillsTab.socketGroupList
		-- no list of what came off means the tab was never touched: nothing to resync
		if removedItems and (grants(new) or grants(removedItems)) then
			restore = resyncGrantedSkills()
			build.calcsTab.calcs.initEnv(build, "MAIN")
			local i = findGroup(worn, mainEffect.id)
			gone = not i
			build.mainSocketGroup = i or math.min(build.mainSocketGroup, math.max(#list, 1))
			output = build.calcsTab.calcs.getMiscCalculator(build)({}, a.full_dps and true or false)
		else
			output = calcFunc({}, a.full_dps and true or false)
		end
		after = output
		afterShort = unaidedShort(output)
		for _, x in ipairs(asked) do
			local i = findGroup(x.group, x.id)
			if i then
				withSkill(list[i], x.index, function()
					local env = skillEnv({ mainSocketGroup = i })
					x.after = dpsValue(env.player.output, x.unit)
				end)
			end
		end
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
		if x.base and not x.after then addOnce(stops, x.name) end
		extras[i] = { group = x.g, index = x.index, name = x.name, stops = (x.base and not x.after) and true or false,
			dps_pct = x.base and x.after and (x.after - x.base) / x.base * 100 or nil }
	end
	-- only words about the items: a PoB change here must not cost the numbers
	local readable, facts = pcall(function()
		local out = { new = noFacts(), worn = noFacts() }
		out.new.level = 0
		for _, swap in ipairs(swaps) do
			if swap.item then
				addItemFacts(swap.item, out.new)
				local need = swap.item.requirements and swap.item.requirements.level or 0
				out.new.level = math.max(out.new.level, need)
			end
		end
		for _, item in ipairs(removed) do addItemFacts(item, out.worn) end
		return out
	end)
	if not readable then ConPrintf("item facts: %s", tostring(facts)) end
	-- FullDPS is only present when the build flags skills for it; otherwise it reads 0.
	return { before = b, after = r, delta = delta, extras = a.extras and extras or nil,
		stops = stops[1] and stops or nil, item = readable and facts or nil,
		lost_grants = lost, emptied = emptied, ignored = ignored,
		-- apart from before/after, which hold what a fresh load's stats hold
		unaided = { before = wornShort, after = afterShort },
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
