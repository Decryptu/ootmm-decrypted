from __future__ import annotations
from typing import TYPE_CHECKING

from BaseClasses import Location, Region

from . import items, logic, ootxmm_staticdata, rules

if TYPE_CHECKING:
    from .world import OOTxMM

class OOTxMMLocation(Location):
    game = "OOTxMM"

# Every check in the world dump has an ID, from the registry raw/GenerateMetadata.py keeps, so IDs stay
# the same across OoTMM releases. Checks no region can reach at either age are not created.
LOCATION_NAME_TO_ID = {
    name: ootxmm_staticdata.OOTxMMLocationIDs[name]
    for regiondata in ootxmm_staticdata.OOTxMMRegionData.values()
    for name in regiondata.get("locations") or {}
}

def create_all_locations(world: OOTxMM) -> None:
    for name, parents in world.logic.checks.items():
        location = OOTxMMLocation(world.player, name, LOCATION_NAME_TO_ID[name])
        place(world, location, parents, "check")
    # The clock solver (time_logic.py) derives OoTMM's events itself. Only the ones the goal asks for become event
    # items, on locations of the same name: Archipelago's spoiler playthrough tests every advancement location, so
    # the hundreds of others made it several times slower.
    for event in rules.GOAL_EVENTS:
        parents = world.logic.events.get(event)
        if parents is None:
            continue
        location = OOTxMMLocation(world.player, event, None)
        location.place_locked_item(items.OOTxMMItem(event, items.ItemClassification.progression, None, world.player))
        place(world, location, parents, "event")

def place(world: OOTxMM, location: OOTxMMLocation, parents: list, kind: str) -> None:
    # A location has one region. OoTMM can list it under several regions and ages, meaning reachable from
    # any of them: it then gets its own region, entered from each parent with that parent's condition.
    if len(parents) == 1:
        area, age, cond = parents[0]
        region = world.get_region(logic.region_name(area, age))
        rule = world.time_logic.rule(area, age, cond)
        if rule:
            location.access_rule = rule
    else:
        region = Region(f"{location.name} ({kind})", world.player, world.multiworld)
        world.multiworld.regions.append(region)
        for area, age, cond in parents:
            parent = world.get_region(logic.region_name(area, age))
            parent.connect(region, f"{parent.name} to {location.name}", world.time_logic.rule(area, age, cond))
    location.parent_region = region
    region.locations.append(location)
