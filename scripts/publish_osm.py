"""CI-only publisher: never reads a manager database or CRM credentials."""
import hashlib
import json
import os
import sqlite3
import subprocess
from pathlib import Path

from osmium.replication import get_replication_header
from pbradar.discovery import OSM_URL, resolve_osm_url, download_file, RegionIndex, ensure_regions
from pbradar.osm_index import INDEX_VERSION, build_osm_index

CACHE = Path(".osm-cache")
PBF = CACHE / "ukraine.osm.pbf"
OUT = Path("osm-publish")


def valid_header(path):
    h = get_replication_header(str(path))
    if (h.sequence is None or h.timestamp is None or not h.url or
            h.url.rstrip("/") not in {
                "https://download.geofabrik.de/europe/ukraine-updates",
                "https://download.geofabrik.de/europe/ukraine/updates"}):
        raise ValueError("Expected Ukraine Geofabrik replication header")
    return h


def update_source():
    CACHE.mkdir(exist_ok=True)
    if PBF.is_file():
        try:
            before = valid_header(PBF)
            for _ in range(5):
                rc = subprocess.run(["pyosmium-up-to-date", "--size", "200", str(PBF)],
                                    timeout=1200).returncode
                if rc not in (0, 1):
                    raise RuntimeError(f"Replication failed: {rc}")
                after = valid_header(PBF)
                if after.sequence < before.sequence or (rc == 1 and after.sequence <= before.sequence):
                    raise RuntimeError("Replication did not advance")
                if rc == 0:
                    print(f"Replication {before.sequence} -> {after.sequence}", flush=True)
                    return after
                before = after
            raise RuntimeError("Replication backlog too large")
        except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
            print(f"Diff unavailable, bootstrapping snapshot: {exc}", flush=True)
    fresh = CACHE / "fresh.osm.pbf"
    try:
        try:
            download_file(OSM_URL, fresh, progress=print, validate_pbf=True)
        except (OSError, ValueError, RuntimeError, __import__("requests").RequestException):
            download_file(resolve_osm_url(progress=print), fresh, progress=print, validate_pbf=True)
        h = valid_header(fresh)
        fresh.replace(PBF)
        return h
    finally:
        fresh.unlink(missing_ok=True)


def main():
    h = update_source()
    OUT.mkdir(exist_ok=True)
    asset = f"osm-index-{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}.sqlite3"
    db = OUT / asset
    count = build_osm_index(PBF, RegionIndex(ensure_regions()), progress=print, db_path=db)
    if count < 100:
        raise RuntimeError("Refusing to publish unexpectedly small national index")
    with sqlite3.connect(db) as con:
        con.executemany("INSERT OR REPLACE INTO meta(key,value) VALUES (?,?)",
                        [("shared_asset", asset), ("osm_timestamp", h.timestamp.isoformat()),
                         ("osm_sequence", str(h.sequence)), ("attribution", "© OpenStreetMap contributors; ODbL 1.0")])
        if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("Index integrity check failed")
    with db.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    (OUT / "manifest.json").write_text(json.dumps({
        "version": INDEX_VERSION, "asset": asset, "size": db.stat().st_size,
        "sha256": digest, "timestamp": h.timestamp.isoformat(),
        "sequence": h.sequence, "contactable_candidates": count,
        "attribution": "© OpenStreetMap contributors; ODbL 1.0",
        "license": "https://www.openstreetmap.org/copyright"
    }), encoding="utf-8")


if __name__ == "__main__":
    main()
