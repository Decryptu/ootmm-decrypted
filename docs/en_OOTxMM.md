# OOTxMM

Play Ocarina of Time and Majora's Mask in one ROM, sharing items through an Archipelago multiworld. This world uses OoTMM v33.0's regions, checks, items and logic.

Your checks can contain items for other players, and their checks can send items into your game. Choose Ganon, Majora, either boss, or both as your goal. Boss completion is kept on the Archipelago server across client restarts.

## Supported settings

The world offers settings it reproduces in both logic and the ROM: logic and cosmetic settings, tricks, and check shuffles such as pots, grass and rocks. Other settings retain OoTMM's defaults. Maps, compasses, regular dungeon small keys and boss keys can stay in their own dungeon, shuffle anywhere across the multiworld, or be removed. Maps and compasses can also start in your inventory. Tingle maps support vanilla purchases, anywhere in the multiworld, starting inventory, or removal. All four modes retain Tingle's checks. Chest and freestanding dungeon stray fairies independently support vanilla, own dungeon, anywhere or starting inventory. Freestanding fairy checks can also be removed, granting those fairies at the start. Songs can stay on song checks or shuffle anywhere across the multiworld. Individual song notes are not offered. Dungeon rewards can stay on blue warps, shuffle into eligible dungeons across OoTMM players, or shuffle anywhere across the multiworld. Dungeon placement also offers a one-reward-per-dungeon limit. A dungeon containing a limited reward cannot contain another reward, even from another player; Stone Tower and its inverted layout count as one dungeon. Ganon’s boss key can be removed, kept in its vanilla chest, shuffled within Ganon’s Castle and Tower, or shuffled anywhere in the multiworld. Its default is removed; custom requirements are unavailable. Other dungeon items keep default restrictions; some checks keep their vanilla items.

Only vanilla dungeons and the US Deku Palace layout are supported. Master Quest and Japanese layouts are not offered. Logic tracks reachable times per area, including MM's three-day clock and conditional waiting, along with regional flag constraints. Renewable resources and item licenses are approximated by owning the item.

Gossip stones share hints from the Archipelago multiworld. Way of the Hero hints point to checks required for the group to finish. A foolish region has no progression placements. Item hints tell you where a progression item is and who receives it if it belongs to another player. A location marked `P2` is in slot 2's world. Stones can repeat hints. Archipelago's `!hint` command is also available.

## Current status

This is a development build pending a full multiworld play session. Assisted candidate tests verify actual OoT/MM checks, bidirectional item exchange, a cross-game entrance, native key/fairy counters and real Majora/Ganon victory reporting. Server progress survives a restart between the two boss victories and the both-boss slot completes. Earlier-seed tests cover native-save recovery and return travel. A complete unmodified route, wider item/ability coverage, the opposite boss order and other goal settings still need gameplay verification.

Follow the setup guide to install the world, choose settings, obtain your player's patch and connect through Archipelago's BizHawk Client, the OOTxMM Project64 Client on Luna's Project64 (Windows), or the OOTxMM Dolphin Client on Dolphin.
