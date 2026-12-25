from collections import Counter
import json
import os
import pkgutil
import tempfile
import unittest
from unittest.mock import patch

from .. import logic, prefill
from ..items import ITEM_BY_NAME, ITEM_BY_SYMBOLIC_ID
from ..time_logic import TimeLogic
from .test_options import OOTxMMTestBase


class TestBossErReferenceSamples(unittest.TestCase):
    def test_matches_upstream_boss_er_events_and_clear_states(self) -> None:
        samples = json.loads(pkgutil.get_data(__name__, "time_samples.json").decode("utf-8"))
        boss_samples = [s for s in samples if "erBoss" in s["settings"]]
        self.assertGreaterEqual(len(boss_samples), 6)
        clear_events = {entry["eventClear"] for entry in logic.BOSS_ENTRANCES.values() if entry["eventClear"]}
        boss_events = {entry["event"] for entry in logic.BOSS_ENTRANCES.values()}
        for sample in boss_samples:
            with self.subTest(erBoss=sample["settings"]["erBoss"], removed=sample["removed"]):
                graph = logic.build({**logic.ootxmm_staticdata.OOTxMMSettingDefaults, **sample["settings"]})
                counts = Counter({ITEM_BY_SYMBOLIC_ID[s].display_name: n for s, n in sample["counts"].items()})
                _, derived = TimeLogic(graph, 1).solve(counts)
                expected_events = set(sample["events"])
                for event in clear_events | boss_events:
                    self.assertEqual(bool(derived.get(event)), event in expected_events, event)


class TestBossErOwnGame(OOTxMMTestBase):
    options = {
        "erBoss": "ownGame",
        "smallKeyShuffleOot": "ownDungeon",
        "smallKeyShuffleMm": "ownDungeon",
        "bossKeyShuffleOot": "ownDungeon",
        "bossKeyShuffleMm": "ownDungeon",
        "strayFairyChestShuffle": "ownDungeon",
        "strayFairyOtherShuffle": "ownDungeon",
        "dungeonRewardShuffle": "dungeonBlueWarps",
    }

    def test_own_game_bijection_and_outputs(self) -> None:
        entrances = self.world.entrances
        self.assertEqual(set(entrances), set(logic.BOSS_ENTRANCES))
        self.assertEqual(set(entrances.values()), set(logic.BOSS_ENTRANCES))
        for src, dst in entrances.items():
            self.assertEqual(logic.BOSS_ENTRANCES[src]["game"], logic.BOSS_ENTRANCES[dst]["game"])
            src_from = logic.BOSS_ENTRANCES[src]["from"]
            dst_to = logic.BOSS_ENTRANCES[dst]["to"]
            targets = {t for age in logic.AGES for t, _ in self.world.logic.exits.get((src_from, age), ())}
            self.assertIn(dst_to, targets)
            if logic.BOSS_ENTRANCES[src]["eventClear"]:
                clear = logic.BOSS_ENTRANCES[src]["eventClear"]
                parents = self.world.logic.events[clear]
                self.assertTrue(any(cond == ("event", logic.BOSS_ENTRANCES[dst]["event"]) for _, _, cond in parents))

        slot_data = self.world.fill_slot_data()
        self.assertEqual(slot_data["entrances"], entrances)

        with tempfile.TemporaryDirectory() as tmp:
            with patch(f"{self.world.__module__}.display_item", return_value=["OOT_RUPEE_GREEN", True]):
                self.world.generate_output(tmp)
            files = [f for f in os.listdir(tmp) if f.endswith(".ootxmm.json")]
            self.assertEqual(len(files), 1)
            with open(os.path.join(tmp, files[0]), encoding="utf-8") as handle:
                payload = json.load(handle)
            self.assertEqual(payload["entrances"], entrances)
            self.assertEqual(payload["settings"]["erBoss"], "ownGame")

    def test_own_dungeon_items_respect_swapped_boss_rooms(self) -> None:
        dungeons = prefill._dungeon_locations(self.world)
        for dungeon, items in prefill._fill["dungeonItems"].items():
            allowed = set(dungeons[dungeon])
            if dungeon == "ST":
                allowed |= dungeons["IST"]
            if dungeon == "Ganon":
                allowed |= dungeons["Tower"]
            for location in self.multiworld.get_filled_locations(self.player):
                if location.address is None or location.item.player != self.player:
                    continue
                symbolic = ITEM_BY_NAME[location.item.name].symbolic_id
                if symbolic in items:
                    self.assertIn(location.name, allowed, f"{symbolic} placed at {location.name}")


class TestBossErFull(OOTxMMTestBase):
    options = {
        "erBoss": "full",
        "dungeonRewardShuffle": "dungeonsLimited",
        "shuffleGrassOot": "dungeons",
        "shuffleGrassMm": "dungeons",
    }

    def test_full_bijection_and_limited_rewards(self) -> None:
        entrances = self.world.entrances
        self.assertEqual(set(entrances), set(logic.BOSS_ENTRANCES))
        self.assertEqual(set(entrances.values()), set(logic.BOSS_ENTRANCES))

        dungeons = prefill._dungeon_locations(self.world)
        for dungeon in prefill._fill["rewardDungeons"]:
            names = set(dungeons[dungeon])
            if dungeon == "ST":
                names |= dungeons["IST"]
            rewards = [
                loc for loc in self.multiworld.get_filled_locations(self.player)
                if loc.address is not None and loc.name in names
                and ITEM_BY_NAME[loc.item.name].symbolic_id in prefill.REWARD_ITEMS
            ]
            self.assertLessEqual(len(rewards), 1, f"Multiple rewards in {dungeon}: {[r.name for r in rewards]}")


class TestBossErUniversalTrackerPassthrough(OOTxMMTestBase):
    options = {
        "erBoss": "full",
        "priceOotShops": "weighted",
        "priceMmShops": "uniform",
    }

    def test_ut_passthrough_preserves_entrances_and_prices(self) -> None:
        slot_data = self.world.fill_slot_data()
        self.multiworld.re_gen_passthrough = {"OOTxMM": slot_data}
        try:
            self.world.generate_early()
            self.assertEqual(self.world.entrances, slot_data["entrances"])
            self.assertEqual(self.world.prices, slot_data["prices"])
        finally:
            del self.multiworld.re_gen_passthrough
