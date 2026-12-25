"""Support bundle exporter and non-blocking GitHub Releases update checker for OOTxMM."""

from __future__ import annotations

import json
import logging
import os
import platform
import sys
import threading
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger("Client")

RELEASES_API = "https://api.github.com/repos/Decryptu/ootmm-decrypted/releases/latest"
_update_check_started = False


def current_world_version() -> str:
    try:
        manifest = Path(__file__).resolve().parent / "archipelago.json"
        if manifest.is_file():
            data = json.loads(manifest.read_text(encoding="utf-8"))
            return str(data.get("world_version") or "").strip()
    except Exception:
        pass
    return ""


def _parse_semver(raw: str) -> tuple[int, int, int] | None:
    if not raw:
        return None
    core = raw.strip().lstrip("vV").split("-", 1)[0].split("+", 1)[0]
    parts = core.split(".")
    if len(parts) < 2:
        return None
    try:
        return (int(parts[0]), int(parts[1]), int(parts[2]) if len(parts) >= 3 else 0)
    except ValueError:
        return None


def start_update_check_once() -> None:
    global _update_check_started
    if _update_check_started:
        return
    _update_check_started = True
    current = current_world_version()
    if not current:
        return

    def _worker() -> None:
        try:
            req = urllib.request.Request(
                RELEASES_API,
                headers={
                    "User-Agent": f"OoTMMDecrypted/{current}",
                    "Accept": "application/vnd.github+json",
                },
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if data.get("draft") or data.get("prerelease"):
                return
            tag = str(data.get("tag_name") or "").strip().lstrip("vV")
            url = str(data.get("html_url") or "").strip()
            cand = _parse_semver(tag)
            curr = _parse_semver(current)
            if cand and curr and cand > curr:
                logger.info(
                    "Update available: OoTMM Decrypted v%s (you have v%s) — %s",
                    tag,
                    current,
                    url,
                )
        except Exception as exc:
            logger.debug("OoTMM update check skipped: %s", exc)

    threading.Thread(target=_worker, name="OOTxMMUpdateCheck", daemon=True).start()


def export_support_bundle(client, ctx) -> str:
    import Utils

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ")
    out_dir = os.path.join(Utils.user_path("logs"), "support_bundles")
    os.makedirs(out_dir, exist_ok=True)
    zip_path = os.path.join(out_dir, f"ootmm-support-{stamp}.zip")

    slot_data = ctx.slot_data if isinstance(getattr(ctx, "slot_data", None), dict) else {}
    diag = {
        "exported_utc": datetime.now(timezone.utc).isoformat(),
        "world_version": current_world_version(),
        "platform": platform.platform(),
        "python": sys.version,
        "server_address": str(getattr(ctx, "server_address", "") or "").split("@")[-1],
        "slot": getattr(ctx, "slot", None),
        "team": getattr(ctx, "team", None),
        "seed": getattr(ctx, "server_seed_name", None),
        "tags": sorted(str(t) for t in getattr(ctx, "tags", ())),
        "mailbox": hex(client.mailbox) if client.mailbox is not None else None,
        "rom_mailboxes": [hex(a) for a in getattr(client, "rom_mailboxes", ())],
        "known_mailboxes": [hex(a) for a in getattr(client, "known_mailboxes", ())],
        "last_query": getattr(client, "last_query", None),
        "goals": sorted(getattr(client, "goals", ())),
        "finished_game": getattr(ctx, "finished_game", False),
        "checked_count": len(getattr(ctx, "checked_locations", ())),
        "total_locations": len(getattr(ctx, "server_locations", ())),
        "items_received_count": len(getattr(ctx, "items_received", ())),
        "run_stats": getattr(client, "run_stats", {}),
        "settings": slot_data.get("settings"),
    }

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("diagnostics.json", json.dumps(diag, indent=2, default=str))
        logs_dir = Utils.user_path("logs")
        if os.path.isdir(logs_dir):
            log_files = sorted(
                (
                    os.path.join(logs_dir, name)
                    for name in os.listdir(logs_dir)
                    if name.endswith(".txt")
                ),
                key=lambda p: os.path.getmtime(p),
                reverse=True,
            )
            for log_file in log_files[:2]:
                try:
                    with open(log_file, "rb") as f:
                        f.seek(0, os.SEEK_END)
                        sz = f.tell()
                        f.seek(max(0, sz - 512 * 1024))
                        zf.writestr(f"logs/{os.path.basename(log_file)}", f.read())
                except OSError:
                    pass
    return zip_path
