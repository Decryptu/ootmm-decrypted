# Roadmap

What is in progress and planned. Finished work is not listed: git history has it. Add a row when work starts, delete it when the item is done ([DEVELOPMENT.md](DEVELOPMENT.md#conventions)).

## Goal
A world a group can play a full multiworld with: generation in Archipelago, a patched OoTMM ROM per player, and a client that sends and receives items in game.

## In progress

| Item | Notes |
|---|---|
| Dolphin + Virtual Console | Supported as an alternative to BizHawk: the host helper builds Dolphin patches, and OOTxMM Dolphin Setup and Client in the launcher install the ROM and connect. Item delivery in both games and game switching work. The pause screen background is wrong on the Virtual Console. Next: a full multiworld session on Dolphin. |

The hub lists every changed setting it cannot import. Newly ported settings can be imported once they are in `options.py`.

## Planned

| Item | Notes |
|---|---|
| Boss entrance shuffle (`erBoss`) | Shuffle the 12 boss-room doors as two-way pairs per player (`full` or `ownGame`). Keep those exits symbolic in the logic export and swap them in `logic.py`. Follow OoTMM's dungeon-item rules when `erBoss` is on (`randomizer/util.ts`: own-dungeon keys, boss keys and stray fairies) and tie blue-warp rewards to the boss beaten. The ROM patch must receive the pairing; check first whether `ap-patch.ts` can pass entrance overrides to OoTMM, since that may need an OoTMM patch. Add reference samples from OoTMM's solver with boss shuffle on. |

## Decisions
- Keep the game name `OOTxMM` and upstream's file layout, so Quasky's work can still be merged if AP-OOTMM resumes ([Syncing upstream](DEVELOPMENT.md#syncing-upstream)).
- Logic comes from OoTMM's data through `raw/GenerateMetadata.py`, not hand-written rules, so it follows OoTMM updates.
- Use OoTMM as released wherever possible: it is the data source for metadata (a checkout in `raw/ootmm`, ignored) and the ROM builder. Track one release at a time, currently v33.0. Change OoTMM only for what the patch or client needs, as patches in `ootmm-patches/` ([DEVELOPMENT.md](DEVELOPMENT.md#our-ootmm-changes)), and offer them upstream.
- Generate OoTMM's default world variant only: vanilla dungeons (no Master Quest) and the US Deku Palace. MQ and `jpLayouts` are not offered until the world can pick world files per option.
- Target Archipelago 0.6.8 (`archipelago.json`, CI and `tools/apworld-test.ps1` pin the same commit).
