"""The world graph with OoTMM's conditions, built per player's settings from raw/GreatLogicJSONdump.json.

OoTMM explores every area once per age, so each region exists as a child and an adult copy, and each
condition is specialized to the copy's age and the player's settings and tricks. A condition on an item the
pool never holds, or on an event nothing can trigger, is false, as it is for OoTMM. Checks the settings leave
out (removed_checks) don't exist. Copies no exit can reach
with every pool item, and exits, checks and events whose condition is then false, are left out.
"""
from __future__ import annotations

from collections import Counter
from random import Random
from typing import Any, Union

from . import ootxmm_staticdata

AGES = ("child", "adult")
TRAVERSAL_SETTINGS = {"ageChange", "erBoss"}
AGE_CHANGE_EVENT = "OOT_TIME_TRAVEL_AT_WILL"
ORIGIN = "OOT SPAWN"
BOSS_ENTRANCES = {entry["entrance"]: entry for entry in ootxmm_staticdata.OOTxMMFill["bossEntrances"]}

# Items OoTMM adds to the pool on top of the checks' vanilla items (EXTRA_ITEMS_OOT and EXTRA_ITEMS_MM in
# packages/logic/src/world/transform.ts): their vanilla sources are not checks.
EXTRA_ITEMS = [
    "OOT_MASK_SKULL", "OOT_MASK_SPOOKY", "OOT_MASK_GERUDO", "OOT_MASK_KEATON",
    "OOT_MASK_TRUTH", "OOT_MASK_BUNNY", "OOT_MASK_GORON", "OOT_MASK_ZORA",
    "MM_MASK_DEKU", "MM_SWORD",
]

OPTIONAL_ITEM_SETTINGS = ootxmm_staticdata.OOTxMMFill["optionalItems"]
SOUL_SETTINGS = {key: group for key, group in OPTIONAL_ITEM_SETTINGS.items() if key.startswith("souls")}
SHARED_ITEM_SETTINGS = ootxmm_staticdata.OOTxMMFill["sharedItems"]
SHARED_SOUL_SETTINGS = {key: defs for key, defs in SHARED_ITEM_SETTINGS.items() if key.startswith("sharedSouls")}

POOL_TRANSFORMS = ootxmm_staticdata.OOTxMMFill["poolTransforms"]
EQUIPMENT_TRANSFORMS = ootxmm_staticdata.OOTxMMFill["equipmentTransforms"]
ITEM_POOL_MODES = ootxmm_staticdata.OOTxMMFill["itemPoolModes"]
ITEM_POOL_SETTINGS = {"itemPool"}
POND_FISH = {
    "CHILD_FISH": (38, 36, 41, 35, 39, 44, 40, 34, 54, 47, 42, 33, 57, 63, 71),
    "ADULT_FISH": (38, 36, 41, 35, 39, 44, 40, 34, 54, 47, 42, 33, 57, 63, 71),
    "CHILD_LOACH": (45, 43),
    "ADULT_LOACH": (45,),
}


def pond_fish_pool(pool: Counter, random: Random | None) -> None:
    """Replace unweighted pond placeholders using OoTMM's weight distribution."""
    for kind, weights in POND_FISH.items():
        item = "OOT_FISHING_POND_" + kind
        count = pool.pop(item, 0)
        if not count:
            continue
        is_child = kind.startswith("CHILD")
        is_loach = kind.endswith("LOACH")
        threshold = 0 if is_loach else 59 if is_child else 46
        qualifying = tuple(weight for weight in weights if weight >= threshold)
        weights = weights[max(0, len(weights) - count):]
        if random is not None:
            weights += tuple(random.choice(qualifying) for _ in range(count - len(weights)))
        for weight in weights:
            # Graph specialization keeps all possible weights. Generation rolls one per copy.
            if random is None:
                rolls = range(weight, weight + (12 if weight + 4 >= 65 else 5))
            else:
                weight += random.randrange(5)
                if weight >= 65 and random.randrange(20) == 0:
                    weight += random.randrange(8)
                rolls = (weight,)
            for roll in rolls:
                scaled = roll * (0.73 if is_child else 1) * (2 if is_loach else 1)
                pounds = int(scaled * scaled * 0.0036 + 0.5)
                pool[f"{item}_{pounds}LBS"] += 1
EQUIPMENT_SHARING = ("sharedSwords", "sharedShields", "sharedNutsSticks", "sharedBombchu",
                     "sharedBottles", "sharedSlingshot", "sharedScales", "sharedStrength")


def equipment_pool_items() -> set[str]:
    operations = [*EQUIPMENT_TRANSFORMS.values(), *(POOL_TRANSFORMS[key] for key in EQUIPMENT_SHARING)]
    symbols = set()
    for group in operations:
        for op, source, target, *_ in group:
            symbols.add(source)
            if op == "replaceItem":
                symbols.add(target)
            elif op == "mergeMax":
                symbols.update(target)
    return symbols


EQUIPMENT_ITEMS = equipment_pool_items()
CROSS_GAME_SONGS = ootxmm_staticdata.OOTxMMFill["crossGameSongs"]
CROSS_GAME_ITEMS = CROSS_GAME_SONGS | ootxmm_staticdata.OOTxMMFill["crossGameEquipment"]
LULLABY_SETTINGS = {"songGoronOot", "sharedSongGoron", "progressiveGoronLullabyOot", "progressiveGoronLullabyMm"}

POOL_SETTINGS = {"skeletonKeyOot": "OOT_SKELETON_KEY", "skeletonKeyMm": "MM_SKELETON_KEY"}

# The logic dump bakes in OoTMM's default Great Fairy reward count (var STRAY_FAIRY_COUNT); build() swaps in the player's.
STRAY_FAIRY_ITEMS = {f"MM_STRAY_FAIRY_{dungeon}" for dungeon in ("WF", "SH", "GB", "ST")}
# Settings with no pool or check effect here: the logic reads strayFairyRewardCount, the ROM timeTravelSword.
MISC_SETTINGS = {"strayFairyRewardCount", "timeTravelSword"}
_DEFAULT_STRAY_FAIRY_COUNT = ootxmm_staticdata.OOTxMMSettingDefaults["strayFairyRewardCount"]


def normalize_shared_items(settings: Settings) -> Settings:
    """OoTMM enables sharing only when both games' corresponding items are enabled."""
    settings = dict(settings)
    for key in SHARED_SOUL_SETTINGS:
        family = key.removeprefix("sharedSouls")
        settings[key] = bool(_value(settings, key) and _value(settings, f"souls{family}Oot")
                             and _value(settings, f"souls{family}Mm"))
    settings["sharedSkeletonKey"] = bool(_value(settings, "sharedSkeletonKey")
                                         and _value(settings, "skeletonKeyOot")
                                         and _value(settings, "skeletonKeyMm"))
    settings["sharedOcarinaButtons"] = bool(_value(settings, "sharedOcarinaButtons")
                                           and _value(settings, "ocarinaButtonsShuffleOot")
                                           and _value(settings, "ocarinaButtonsShuffleMm"))
    for key, (enable, _) in CROSS_GAME_ITEMS.items():
        settings[key] = bool(_value(settings, key) and _value(settings, enable))
    settings["sharedSongGoron"] = bool(_value(settings, "sharedSongGoron") and _value(settings, "songGoronOot")
                                      and _value(settings, "progressiveGoronLullabyOot")
                                      == _value(settings, "progressiveGoronLullabyMm"))
    settings["sharedSwords"] = bool(_value(settings, "sharedSwords") and _value(settings, "extraChildSwordsOot"))
    settings["sharedShields"] = bool(_value(settings, "sharedShields")
                                    and _value(settings, "progressiveShieldsOot")
                                    == _value(settings, "progressiveShieldsMm"))
    settings["sharedNutsSticks"] = bool(_value(settings, "sharedNutsSticks") and _value(settings, "sticksNutsUpgradesMm"))
    for family in ("Shovel", "PlatinumToken"):
        key = "shared" + family
        native = family[0].lower() + family[1:]
        settings[key] = bool(_value(settings, key) and _value(settings, native + "Oot")
                             and _value(settings, native + "Mm"))
    bombchu = _value(settings, "bombchuBehaviorOot")
    settings["sharedBombchu"] = bool(_value(settings, "sharedBombchu")
                                    and bombchu == _value(settings, "bombchuBehaviorMm")
                                    and (bombchu != "bombBag" or _value(settings, "sharedBombBags")))
    settings["sharedBottles"] = bool(_value(settings, "sharedBottles") and _value(settings, "extraBottlesOot"))
    return settings


def extra_items(settings: Settings) -> list[str]:
    """Base additions and optional items from OoTMM's world/transform.ts."""
    settings = normalize_shared_items(settings)
    additions = (EXTRA_ITEMS + [item for key, item in POOL_SETTINGS.items() if _value(settings, key)]
            + [item for key, group in OPTIONAL_ITEM_SETTINGS.items() if _value(settings, key)
               and not (key == "fairyOcarinaMm" and _value(settings, "sharedOcarina"))
               and not any(enable == key and _value(settings, shared)
                           for shared, (enable, _) in CROSS_GAME_ITEMS.items()) for item in group])
    # OoTMM shareItems(..., 'max'): these optional items have at most one copy per game.
    present = set(additions)
    if _value(settings, "songGoronOot") and not _value(settings, "sharedSongGoron"):
        present.update(("OOT_SONG_GORON", "OOT_SONG_GORON_HALF"))
    for key, definitions in SHARED_ITEM_SETTINGS.items():
        if not _value(settings, key):
            continue
        for definition in definitions:
            originals = {definition["oot"], definition["mm"]}
            if present & originals:
                present.difference_update(originals)
                present.add(definition["shared"])
    return sorted(present)


# OoTMM world/transform.ts keyRing: collapse all copies to one ring, except vanilla special keys.
KEY_RING_SETTINGS = {
    "smallKeyRingOot": {name: f"OOT_SMALL_KEY_{suffix}" for name, suffix in (
        ("Forest", "FOREST"), ("Fire", "FIRE"), ("Water", "WATER"), ("Spirit", "SPIRIT"),
        ("Shadow", "SHADOW"), ("BotW", "BOTW"), ("GTG", "GTG"), ("Ganon", "GANON"),
        ("GF", "GF"), ("TCG", "TCG"))},
    "smallKeyRingMm": {name: f"MM_SMALL_KEY_{name}" for name in ("WF", "SH", "GB", "ST")},
}


def key_rings(settings: Settings) -> dict[str, str]:
    selected = {item: item.replace("SMALL_KEY", "KEY_RING")
                for key, members in KEY_RING_SETTINGS.items() for name, item in members.items()
                if _set_has(_value(settings, key), name)}
    for suffix, key in (("GF", "smallKeyShuffleHideout"), ("TCG", "smallKeyShuffleChestGame")):
        if _value(settings, key) == "vanilla":
            selected.pop(f"OOT_SMALL_KEY_{suffix}", None)
    return selected


def _pool_operations(settings: Settings):
    progressive_mm = _value(settings, "progressiveShieldsMm") == "progressive"
    enabled = {
        "progressiveShieldsOot": _value(settings, "progressiveShieldsOot") == "progressive",
        "progressiveShieldsMm": progressive_mm,
        "dekuShieldMm": _value(settings, "dekuShieldMm") and not progressive_mm,
        "extraChildSwordsOot": _value(settings, "extraChildSwordsOot"),
        "sticksNutsUpgradesInitial": _value(settings, "sticksNutsUpgradesInitial"),
        "sticksNutsUpgradesMm": _value(settings, "sticksNutsUpgradesMm") and not _value(settings, "sharedNutsSticks"),
        "scalesMm": _value(settings, "scalesMm") and not _value(settings, "sharedScales"),
        "strengthMm": _value(settings, "strengthMm") and not _value(settings, "sharedStrength"),
        "slingshotMm": _value(settings, "slingshotMm") and not _value(settings, "sharedSlingshot"),
        "extraBottlesOot": _value(settings, "extraBottlesOot") and not _value(settings, "sharedBottles"),
        "bombchuBehaviorOot": _value(settings, "bombchuBehaviorOot") == "bagSeparate" and not _value(settings, "sharedBombchu"),
        "bombchuBehaviorMm": _value(settings, "bombchuBehaviorMm") == "bagSeparate" and not _value(settings, "sharedBombchu"),
        "zoraKing": _value(settings, "zoraKing") == "open",
        "progressiveGFS": _value(settings, "progressiveGFS") == "progressive",
    }
    # OoTMM's transform runs these after sharing: a shared Great Fairy Sword is not made progressive.
    after_sharing = ("zoraKing", "progressiveGFS")
    before_sharing = ((key, ops) for key, ops in EQUIPMENT_TRANSFORMS.items() if key not in after_sharing)
    for key, operations in (*before_sharing, *POOL_TRANSFORMS.items(), *((key, EQUIPMENT_TRANSFORMS[key]) for key in after_sharing)):
        if enabled.get(key, _value(settings, key)):
            for op, source, target, *requires in operations:
                if all(_value(settings, required) == value for required, value in
                       (condition if isinstance(condition, list) else (condition, True) for condition in requires)):
                    if key == "sharedBottles" and op == "removeItem" and source == "MM_BOTTLE_EMPTY":
                        target += _value(settings, "itemPool") == "plentiful"
                    yield op, source, target


def apply_item_pool_mode(pool, settings: Settings) -> None:
    mode = _value(settings, "itemPool")
    games = ("OOT", "MM", "SHARED")
    if mode in ("scarce", "minimal", "barren"):
        delta = 1 if mode == "scarce" else 2
        limited = set(ITEM_POOL_MODES["scarce"])
        if _value(settings, "ageChange") != "oot":
            limited.add("OOT_OCARINA")
        if _value(settings, "shopShuffleOot") == "full":
            limited.update(("OOT_TUNIC_GORON", "OOT_TUNIC_ZORA"))
        if _value(settings, "sharedOcarina") and _value(settings, "fairyOcarinaMm"):
            limited.add("SHARED_OCARINA")
        for item in limited & pool.keys():
            pool[item] = max(1, pool[item] - delta)
        for item in ITEM_POOL_MODES["scarce_nolimit"]:
            pool[item] = max(0, pool[item] - delta)
        for game in games:
            pool.pop(f"{game}_HEART_PIECE", None)
            if delta == 2:
                pool.pop(f"{game}_HEART_CONTAINER", None)
    elif mode == "plentiful":
        fill = ootxmm_staticdata.OOTxMMFill
        extra = list(ITEM_POOL_MODES["plentiful"])
        if _value(settings, "songs") == "anywhere":
            extra.extend(fill["songItems"])
        if _value(settings, "dungeonRewardShuffle") in ("anywhere", "dungeonsLimited"):
            extra.extend(fill["rewardItems"])
        for key, ids in fill["dungeonShuffleItems"].items():
            if _value(settings, key) == "anywhere":
                extra.extend(ids)
        for key, item in (("shuffleGerudoCard", "OOT_GERUDO_CARD"), ("shuffleMasterSword", "OOT_SWORD_MASTER")):
            if _value(settings, key):
                extra.append(item)
        if _value(settings, "ganonBossKey") == "anywhere":
            extra.append("OOT_BOSS_KEY_GANON")
        if _value(settings, "tingleShuffle") == "anywhere":
            from .prefill import TINGLE_ITEMS
            extra.extend(TINGLE_ITEMS)
        if _value(settings, "zoraKing") == "open":
            extra.append("SHARED_BOTTLE_EMPTY" if _value(settings, "sharedBottles") else "OOT_BOTTLE_EMPTY")
        elif _value(settings, "sharedBottles"):
            extra.append("SHARED_BOTTLE_RUTO_LETTER")
        if _value(settings, "sharedBottles"):
            extra.append("SHARED_BOTTLED_GOLD_DUST")
        if _value(settings, "pondFishShuffle"):
            extra.extend("OOT_FISHING_POND_" + kind for kind in POND_FISH)
        for item in extra:
            if pool[item]:
                pool[item] += 1
        for game in games:
            pieces = pool.pop(f"{game}_HEART_PIECE", 0)
            pool[f"{game}_HEART_CONTAINER"] += (pieces + 3) // 4


def transform_pool(items, settings: Settings):
    """Apply OoTMM's ordered sharing replacements, copy reductions and Lullaby modes."""
    settings = normalize_shared_items(settings)
    pool = Counter(items)
    def replace(source, target):
        count = pool.pop(source, 0)
        if count:
            pool[target] += count
    for op, source, target in _pool_operations(settings):
        if op == "replaceItem":
            replace(source, target)
        elif op == "removeItem":
            if target is None:
                pool.pop(source, None)
            else:
                pool[source] = max(0, pool[source] - target)
        elif op == "addItem":
            pool[source] += 1 if target is None else target
        elif op == "mergeMax":
            pool[source] += max(pool.pop(item, 0) for item in target)
        elif op == "divideItem":
            pool[source] //= target
        elif op == "setItem":
            pool[source] = target
        else:
            raise ValueError(f"Unknown pool operation: {op}")
    if _value(settings, "sharedSongGoron"):
        for suffix in ("GORON", "GORON_HALF"):
            replace("MM_SONG_" + suffix, "SHARED_SONG_" + suffix)
        games = ("SHARED",)
    else:
        games = ("OOT", "MM")
    for game in games:
        full, half = game + "_SONG_GORON", game + "_SONG_GORON_HALF"
        mode_game = "Mm" if game in ("MM", "SHARED") else "Oot"
        if _value(settings, "progressiveGoronLullaby" + mode_game) == "progressive":
            replace(full, half)
        else:
            pool.pop(half, None)
    return +pool


def shared_item(item: str, settings: Settings) -> str:
    # Fixed pickups also use the transformed vanilla item, without pool copy reductions.
    settings = normalize_shared_items(settings)
    for op, source, target in _pool_operations(settings):
        if op == "replaceItem" and item == source:
            item = target
    if item in ("OOT_SONG_GORON", "MM_SONG_GORON", "OOT_SONG_GORON_HALF", "MM_SONG_GORON_HALF"):
        game, suffix = item.split("_", 1)
        if game == "MM" and _value(settings, "sharedSongGoron"):
            game = "SHARED"
        mode_game = "Mm" if game in ("MM", "SHARED") else "Oot"
        if suffix == "SONG_GORON" and _value(settings, "progressiveGoronLullaby" + mode_game) == "progressive":
            suffix += "_HALF"
        item = game + "_" + suffix
    return item


def pool_items(items, settings: Settings) -> set[str]:
    rings = key_rings(settings)
    pool = transform_pool([*items, *extra_items(settings)], settings)
    if _value(settings, "pondFishShuffle"):
        pond_fish_pool(pool, None)
    return {rings.get(item, item) for item in pool}


# A condition is True, False, or a tuple: ("item", OoTMM item ID, count), ("event", event),
# ("unique", item IDs, count), ("and", conditions), ("or", conditions),
# ("time-oot" or "time-mm", allowed mask), or ("flag-on" or "flag-off", flag index).
Condition = Union[bool, tuple]

# Settings are OoTMM's: {setting key: value, "tricks": [trick keys]}.
Settings = dict[str, Any]

_nodes = ootxmm_staticdata.OOTxMMLogic["nodes"]
_areas = ootxmm_staticdata.OOTxMMLogic["areas"]
_check_info = ootxmm_staticdata.OOTxMMCheckInfo

# The check filters of run() in OoTMM's packages/logic/src/world/transform.ts (filterChecks*): setting key ->
# the check type it shuffles in its game. A setting is a toggle or none, all, overworld or dungeons.
CHECK_FILTERS = {
    "shufflePotsOot": "pot", "shufflePotsMm": "pot", "shuffleCratesOot": "crate", "shuffleCratesMm": "crate",
    "shuffleBarrelsMm": "barrel", "pondFishShuffle": "fish",
    "shuffleFreeRupeesOot": "rupee", "shuffleFreeRupeesMm": "rupee",
    "shuffleFreeHeartsOot": "heart", "shuffleFreeHeartsMm": "heart",
    "shuffleHivesOot": "hive", "shuffleHivesMm": "hive", "shuffleGrassOot": "grass", "shuffleGrassMm": "grass",
    "shuffleRocksOot": "rock", "shuffleRocksMm": "rock", "shuffleTreesOot": "tree", "shuffleTreesMm": "tree",
    "shuffleBushOot": "bush", "shuffleBushMm": "bush", "shuffleSoilOot": "soil", "shuffleSoilMm": "soil",
    "shuffleGossipFairiesOot": "gossip", "shuffleGossipBigFairiesOot": "gossip-big",
    "shuffleGossipFairiesMm": "gossip", "shuffleGossipBigFairiesMm": "gossip-big",
    "shuffleWonderItemsOot": "wonder", "shuffleWonderItemsMm": "wonder",
    "shuffleButterfliesOot": "butterfly", "shuffleButterfliesMm": "butterfly",
    "shuffleBouldersOot": "boulder", "shuffleBouldersMm": "boulder",
    "shuffleRedBouldersOot": "boulder-red", "shuffleRedBouldersMm": "boulder-red",
    "shuffleSilverBouldersOot": "boulder-silver", "shuffleSnowballsMm": "snowball",
    "shuffleIciclesOot": "icicle", "shuffleIciclesMm": "icicle", "shuffleRedIceOot": "redice",
    "fairyFountainFairyShuffleOot": "fairy", "fairyFountainFairyShuffleMm": "fairy",
    "fairySpotShuffleOot": "fairy-spot",
}

# The check settings removed_checks follows: test/test_checks.py checks that every setting raw/Meta_Options.py
# lists as ported (PORTED_SETTINGS in options.py) is one. A setting the world doesn't offer keeps OoTMM's default.
CHECK_SETTINGS = [
    *CHECK_FILTERS, "restoreBrokenActors", "shuffleMaskTrades", "divingGameRupeeShuffle",
    "shuffleSkulltulaFinalReward", "shuffleTFGrassMm", "eggShuffle",
]

def _value(settings: Settings, key: str) -> Any:
    # Settings the world doesn't offer keep OoTMM's default.
    return settings[key] if key in settings else ootxmm_staticdata.OOTxMMSettingDefaults[key]

def _set_has(value: Any, member: str) -> bool:
    # An offered set setting is a list; OoTMM's default is {type: all, none or specific, values}.
    if isinstance(value, dict):
        return value.get("type") == "all" or member in value.get("values", [])
    return member in value

def removed_checks(settings: Settings) -> set[str]:
    """The checks OoTMM leaves out with these settings, as run() in its world/transform.ts removes them."""
    removed: set[str] = set()
    if _value(settings, "strayFairyOtherShuffle") == "removed":
        removed.update(ootxmm_staticdata.OOTxMMFill["fairyLocations"]["strayFairyOtherShuffle"])
    def checks(type_: str, scene: str | None = None) -> list[str]:
        return [name for name, (t, s, _) in _check_info["checks"].items() if t == type_ and scene in (None, s)]
    for key, type_ in CHECK_FILTERS.items():
        value = _value(settings, key)
        prefix = "MM " if key.endswith("Mm") else "OOT "
        for name in checks(type_):
            in_dungeon = _check_info["checks"][name][2]
            if name.startswith(prefix) and (value in (False, "none") or (value == "overworld" and in_dungeon)
                                            or (value == "dungeons" and not in_dungeon)):
                removed.add(name)
    if not _value(settings, "restoreBrokenActors"):
        removed.update(_check_info["brokenActors"])
    if not _value(settings, "shuffleMaskTrades"):
        removed.update(_check_info["sellMasks"])
    if _value(settings, "goal") in ("triforce", "triforce3"):
        removed.update(checks("pot", "OOT_GANON_TOWER") + checks("pot", "MM_LAIR_MAJORA"))
    if not _value(settings, "shuffleTFGrassMm"):
        removed.update(checks("grass", "MM_TERMINA_FIELD"))
    # Water rocks need the Iron Boots and the Blast Mask at one age.
    blast = (_value(settings, "mmAgeReqChildMaskBlast"), _value(settings, "mmAgeReqAdultMaskBlast"))
    boots = (_value(settings, "mmAgeReqChildBootsIron"), _value(settings, "mmAgeReqAdultBootsIron"))
    if not _value(settings, "bootsIronMm") or (blast[0] and boots[1]) or (blast[1] and boots[0]):
        removed.update(_check_info["mmWaterRocks"])
    if not _value(settings, "stoneMaskOot"):
        removed.add("OOT Hyrule Castle Tree Guarded")
    if (_value(settings, "logic") == "allLocations" and "MM_GORON_BOMB_JUMP" not in _value(settings, "tricks")
            and _value(settings, "hookshotAnywhereMm") != "logical"):
        removed.update(checks("tree", "MM_GORMAN_TRACK"))
    if not _value(settings, "agelessStrength") or _set_has(_value(settings, "openDungeonsOot"), "fireChild"):
        removed.update(f"OOT Death Mountain Crater Silver Boulder {i}" for i in (1, 2, 3))
    if not _value(settings, "divingGameRupeeShuffle"):
        removed.update(f"OOT Zora Domain Diving Game {color} Rupee" for color in ("Green", "Blue", "Red", "Purple", "Huge"))
    if not _value(settings, "shuffleSkulltulaFinalReward"):
        removed.add("OOT Skulltula House 100 Tokens")
    if not _value(settings, "eggShuffle"):
        removed.update(("OOT Hatch Chicken", "OOT Hatch Pocket Cucco"))
    return removed

class _Specializer:
    """Conditions specialized to an age and the settings, with the items and events that can't happen folded to false."""
    def __init__(self, settings: Settings, items: set[str], events: set[str] | None):
        self.settings = settings
        self.tricks = set(settings["tricks"])
        self.items = items
        self.events = events  # None: every event is still possible
        self.memo: dict[tuple[int, str], Condition] = {}

    def __call__(self, node_id: int, age: str) -> Condition:
        key = (node_id, age)
        if key not in self.memo:
            self.memo[key] = self.build(_nodes[node_id], age)
        return self.memo[key]

    def build(self, node, age: str) -> Condition:
        if isinstance(node, bool):
            return node
        if node[0] == "age":
            return node[1] == age
        if node[0] == "price":
            return self.settings.get("_prices", ootxmm_staticdata.OOTxMMLogic["prices"])[node[1]] <= node[2]
        if node[0] in ("time-oot", "time-mm", "flag-on", "flag-off"):
            return tuple(node)
        if node[0] == "setting":
            # setting(key) for a toggle, setting(key, value) for the others.
            value = self.settings[node[1]]
            return bool(value) if node[2] is None else (_set_has(value, node[2]) if node[1] in KEY_RING_SETTINGS else value == node[2])
        if node[0] == "trick":
            return node[1] in self.tricks
        if node[0] == "not":
            # Only settings and tricks are negated, so the child is already true or false.
            return not self(node[1], age)
        if node[0] == "item":
            count = node[2]
            if node[1] in STRAY_FAIRY_ITEMS and count == _DEFAULT_STRAY_FAIRY_COUNT:
                count = _value(self.settings, "strayFairyRewardCount")
                if count <= 0:
                    return True
            return node[1] in self.items and ("item", node[1], count)
        if node[0] == "event":
            return (self.events is None or node[1] in self.events) and ("event", node[1])
        if node[0] == "count_unique":
            possible = tuple(i for i in node[1] if i in self.items)
            return len(possible) >= node[2] and ("unique", possible, node[2])
        is_and = node[0] == "and"
        children = []
        for child in (self(c, age) for c in node[1]):
            if child is (not is_and):
                return child
            if child is not is_and and child not in children:
                children.append(child)
        if not children:
            return is_and
        return children[0] if len(children) == 1 else (node[0], tuple(children))

def _met(cond: Condition, events: set[str]) -> bool:
    # With every pool item: only events can still be missing.
    if isinstance(cond, bool):
        return cond
    if cond[0] == "event":
        return cond[1] in events
    if cond[0] == "and":
        return all(_met(c, events) for c in cond[1])
    if cond[0] == "or":
        return any(_met(c, events) for c in cond[1])
    return True

def region_name(area: str, age: str) -> str:
    return f"{area} ({age.capitalize()})"


def can_change_age(area: str) -> bool:
    return _areas[area]["game"] == "oot" and _areas[area].get("age_change", False)


def _boss_overrides(settings: Settings) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """Return (from_area -> (old_to, new_to), eventClear -> boss_event) for shuffled boss doors."""
    entrances = settings.get("_entrances") or {}
    if not entrances:
        return {}, {}
    exit_swaps: dict[str, tuple[str, str]] = {}
    spawn_events: dict[str, str] = {}
    er_boss = _value(settings, "erBoss") != "none"
    for src_name, dst_name in entrances.items():
        src = BOSS_ENTRANCES[src_name]
        dst = BOSS_ENTRANCES[dst_name]
        exit_swaps[src["from"]] = (src["to"], dst["to"])
        if er_boss and src["eventClear"]:
            spawn_events[src["eventClear"]] = dst["event"]
    return exit_swaps, spawn_events


def _area_exits(area: str, exit_swaps: dict[str, tuple[str, str]]):
    exits = _areas[area]["exits"]
    swap = exit_swaps.get(area)
    if swap is None:
        return exits.items()
    old_to, new_to = swap
    return ((new_to if target == old_to else target, node) for target, node in exits.items())


def _explore(specialize: _Specializer, exit_swaps: dict[str, tuple[str, str]], spawn_events: dict[str, str]):
    """Regions and events reachable from the spawn with every pool item."""
    areas = ootxmm_staticdata.OOTxMMRegionData.keys()
    # Both ages start at the spawn, as in OoTMM's pathfinder.
    regions = {(ORIGIN, age) for age in AGES}
    events: set[str] = set()
    changed = True
    while changed:
        changed = False
        for area, age in list(regions):
            other = (area, "adult" if age == "child" else "child")
            if AGE_CHANGE_EVENT in events and can_change_age(area) and other not in regions:
                regions.add(other)
                changed = True
            for target, node in _area_exits(area, exit_swaps):
                if target in areas and (target, age) not in regions and _met(specialize(node, age), events):
                    regions.add((target, age))
                    changed = True
            for event, node in _areas[area]["events"].items():
                if event not in events and _met(specialize(node, age), events):
                    events.add(event)
                    changed = True
        for event_clear, boss_event in spawn_events.items():
            if event_clear not in events and boss_event in events:
                events.add(event_clear)
                changed = True
    return regions, events

def _items(cond: Condition, found: set[str]) -> None:
    if not isinstance(cond, tuple):
        return
    if cond[0] == "item":
        found.add(cond[1])
    elif cond[0] == "unique":
        found.update(cond[1])
    elif cond[0] in ("and", "or"):
        for child in cond[1]:
            _items(child, found)

class Logic:
    """The graph for one set of settings.

    exits: (area, age) -> [(target area, condition)], for every region copy that exists.
    checks, events: name -> [(area, age, condition)]: the parents a check or event can be reached from.
    items: the OoTMM item IDs some condition asks for, which are the progression items.
    """
    def __init__(self, settings: Settings, removed: set[str]):
        exit_swaps, spawn_events = _boss_overrides(settings)
        # Start from every check's item and drop those whose check turns out unreachable, until it settles.
        items = pool_items((item for name, item in ootxmm_staticdata.OOTxMMCheckItems.items() if name not in removed), settings)
        while True:
            regions, events = _explore(_Specializer(settings, items, None), exit_swaps, spawn_events)
            specialize = _Specializer(settings, items, events)
            exits = {
                (area, age): [
                    (target, cond) for target, node in _area_exits(area, exit_swaps)
                    if (target, age) in regions and (cond := specialize(node, age)) is not False
                ]
                for area, age in sorted(regions)
            }
            checks: dict[str, list[tuple[str, str, Condition]]] = {}
            event_parents: dict[str, list[tuple[str, str, Condition]]] = {}
            for area, age in sorted(regions):
                for kind, targets in (("locations", checks), ("events", event_parents)):
                    for name, node in _areas[area][kind].items():
                        if kind == "locations" and name in removed:
                            continue
                        if (cond := specialize(node, age)) is not False:
                            targets.setdefault(name, []).append((area, age, cond))
                if area == ORIGIN:
                    for event_clear, boss_event in spawn_events.items():
                        if boss_event in events:
                            event_parents.setdefault(event_clear, []).append((ORIGIN, age, ("event", boss_event)))
            # The pool is the vanilla items of the checks that exist, so it depends on which can be reached.
            pool = pool_items((ootxmm_staticdata.OOTxMMCheckItems[name] for name in checks), settings)
            if pool == items:
                break
            items = pool
        # Check filters can leave empty terminal areas, including time-limited subareas
        # reachable at only one age. They cannot contribute checks, events or a return route.
        occupied = {(area, age) for parents in (*checks.values(), *event_parents.values())
                    for area, age, _ in parents}
        age_changes = {key for key in exits if can_change_age(key[0])
                       and (key[0], "adult" if key[1] == "child" else "child") in exits
                       and AGE_CHANGE_EVENT in event_parents}
        occupied.update(age_changes)
        while empty := {key for key, targets in exits.items() if not targets and key not in occupied
                       and key[0] != ORIGIN}:
            exits = {key: [(target, cond) for target, cond in targets if (target, key[1]) not in empty]
                     for key, targets in exits.items() if key not in empty}
        self.exits = exits
        self.age_changes = age_changes
        self.regions = list(exits)
        self.checks = checks
        self.events = event_parents
        self.stay = {
            (area, age): None if _areas[area]["stay"] is None else tuple(specialize(n, age) for n in _areas[area]["stay"])
            for area, age in self.regions
        }
        self.items: set[str] = set()
        for targets in exits.values():
            for _, cond in targets:
                _items(cond, self.items)
        for parents in (*checks.values(), *event_parents.values()):
            for _, _, cond in parents:
                _items(cond, self.items)
        for conditions in self.stay.values():
            for cond in conditions or ():
                _items(cond, self.items)

# Conditions and optional pool items both change the specialized graph.
LOGIC_SETTINGS = sorted({node[1] for node in _nodes if isinstance(node, list) and node[0] == "setting"} | set(POOL_TRANSFORMS) | set(EQUIPMENT_TRANSFORMS) | ITEM_POOL_SETTINGS | set(POOL_SETTINGS) | set(OPTIONAL_ITEM_SETTINGS) | set(SHARED_ITEM_SETTINGS) | set(KEY_RING_SETTINGS) | LULLABY_SETTINGS | {"smallKeyShuffleHideout", "strayFairyRewardCount"})

_cache: dict[tuple, Logic] = {}

def build(settings: Settings) -> Logic:
    """The graph for these settings. Players with the same logic settings, tricks and checks share one."""
    settings = normalize_shared_items(settings)
    removed = removed_checks(settings)
    entrances = tuple(sorted((settings.get("_entrances") or {}).items()))
    key = (tuple(settings.get("_prices", ootxmm_staticdata.OOTxMMLogic["prices"])), entrances,
           tuple(tuple(name for name in KEY_RING_SETTINGS[k] if _set_has(_value(settings, k), name))
                 if k in KEY_RING_SETTINGS else _value(settings, k) for k in LOGIC_SETTINGS),
           tuple(sorted(settings["tricks"])), frozenset(removed))
    if key not in _cache:
        _cache[key] = Logic(settings, removed)
    return _cache[key]


def shuffle_boss_entrances(settings: Settings, random: Random) -> dict[str, str]:
    """Shuffle the 12 boss-room doors for a player (full or ownGame), ensuring full reachability."""
    mode = _value(settings, "erBoss")
    if mode == "none":
        return {}
    from .time_logic import DISPLAY_NAME, TimeLogic, evaluate

    settings = normalize_shared_items(settings)
    own_game = mode == "ownGame"
    names = sorted(BOSS_ENTRANCES)
    identity = {name: name for name in names}
    baseline = build({**settings, "_entrances": identity})
    baseline_checks = set(baseline.checks)
    baseline_goals = {event for event in ("OOT_GANON", "MM_MAJORA") if event in baseline.events}
    all_items = pool_items((ootxmm_staticdata.OOTxMMCheckItems[c] for c in baseline_checks), settings)
    all_counts = Counter({DISPLAY_NAME[item]: 100 for item in all_items if item in DISPLAY_NAME})

    # Determine which ages can reach each boss door and which ages can clear each boss room.
    specialize = _Specializer(settings, all_items, set(baseline.events))
    door_ages = {
        name: {age for age in AGES if (BOSS_ENTRANCES[name]["from"], age) in baseline.exits
               and any(target == BOSS_ENTRANCES[name]["to"]
                       for target, _ in baseline.exits[(BOSS_ENTRANCES[name]["from"], age)])}
        for name in names
    }
    boss_ages: dict[str, set[str]] = {}
    for name in names:
        entry = BOSS_ENTRANCES[name]
        boss_areas = set(entry["areas"])
        boss_checks = set(entry["locations"]) & baseline_checks
        boss_event = entry["event"]
        ages: set[str] = set()
        for age in AGES:
            reached_areas = {entry["to"]}
            local_events = set(baseline.events) - {boss_event}
            changed = True
            while changed:
                changed = False
                for area in list(reached_areas):
                    for event, node in _areas[area]["events"].items():
                        if event not in local_events and _met(specialize(node, age), local_events):
                            local_events.add(event)
                            changed = True
                    for target, node in _areas[area]["exits"].items():
                        if target in boss_areas and target not in reached_areas and _met(specialize(node, age), local_events):
                            reached_areas.add(target)
                            changed = True
            if boss_event not in local_events:
                continue
            reached_checks = {
                loc for area in reached_areas for loc, node in _areas[area]["locations"].items()
                if loc in boss_checks and _met(specialize(node, age), local_events)
            }
            if boss_checks <= reached_checks:
                ages.add(age)
        boss_ages[name] = ages

    compatible = {
        src: [dst for dst in names
              if (not own_game or BOSS_ENTRANCES[src]["game"] == BOSS_ENTRANCES[dst]["game"])
              and (door_ages[src] & boss_ages[dst])]
        for src in names
    }
    order = sorted(names, key=lambda src: (len(compatible[src]), src))

    def find_matching() -> dict[str, str] | None:
        assignment: dict[str, str] = {}
        used: set[str] = set()

        def backtrack(index: int) -> bool:
            if index == len(order):
                return True
            src = order[index]
            candidates = [dst for dst in compatible[src] if dst not in used]
            random.shuffle(candidates)
            for dst in candidates:
                assignment[src] = dst
                used.add(dst)
                if backtrack(index + 1):
                    return True
                used.remove(dst)
                del assignment[src]
            return False

        return assignment if backtrack(0) else None

    for _ in range(100):
        candidate = find_matching()
        if candidate is None:
            break
        graph = build({**settings, "_entrances": candidate})
        if not (baseline_checks <= set(graph.checks) and baseline_goals <= set(graph.events)):
            continue
        engine = TimeLogic(graph, 0)
        reached, derived = engine.solve(all_counts)
        if not all(derived.get(goal) for goal in baseline_goals):
            continue
        counts = all_counts + derived
        if all(any((area, age) in reached and evaluate(cond, reached[(area, age)], counts) is not None
                   for area, age, cond in graph.checks[check]) for check in baseline_checks):
            return candidate
    raise RuntimeError(f"Unable to find a valid boss entrance shuffle for erBoss={mode}")
