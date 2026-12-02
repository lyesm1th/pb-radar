"""Download a public, hash-checked OSM-only index, independently of app releases."""
from __future__ import annotations
from contextlib import closing
import hashlib
import json
import re
import sqlite3
from pathlib import Path

import requests
from .core import BASE_DIR
from .osm_index import INDEX_VERSION

SHARED_INDEX = BASE_DIR / "cache" / "osm-shared.sqlite3"
RELEASE = "https://github.com/lyesm1th/pb-radar/releases/download/osm-index-v3/"
MANIFEST = RELEASE + "manifest.json"
MAX_BYTES = 150_000_000


def shared_metadata(path=SHARED_INDEX):
    try:
        if not path.is_file():
            return {}
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as con:
            meta = dict(con.execute("SELECT key,value FROM meta"))
        return meta if meta.get("version") == INDEX_VERSION and meta.get("shared_asset") else {}
    except (OSError, sqlite3.Error):
        return {}


def refresh_shared(path=SHARED_INDEX, progress=None, cancel=None):
    if cancel is not None and cancel.is_set():
        raise InterruptedError()
    response = requests.get(MANIFEST, timeout=(8, 20))
    response.raise_for_status()
    manifest = response.json()
    asset, digest, size = manifest["asset"], manifest["sha256"], manifest["size"]
    if (manifest["version"] != INDEX_VERSION or not re.fullmatch(r"osm-index-\d+-\d+\.sqlite3", asset)
            or not re.fullmatch(r"[a-f0-9]{64}", digest) or not isinstance(size, int)
            or not 0 < size <= MAX_BYTES):
        raise ValueError("Некоректний маніфест OSM")
    if shared_metadata(path).get("shared_asset") == asset:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name(path.name + ".partial")
    h = hashlib.sha256()
    received = 0
    try:
        with requests.get(RELEASE + asset, stream=True, timeout=(10, 60)) as r:
            r.raise_for_status()
            with stage.open("wb") as out:
                for chunk in r.iter_content(256 * 1024):
                    if cancel is not None and cancel.is_set():
                        raise InterruptedError()
                    received += len(chunk)
                    if received > size:
                        raise ValueError("Завеликий індекс OSM")
                    h.update(chunk)
                    out.write(chunk)
                    if progress and received % (1024*1024) < len(chunk):
                        progress(f"Готовий індекс OSM: {received/1024/1024:.1f} / {size/1024/1024:.1f} МБ")
        if received != size or h.hexdigest() != digest:
            raise ValueError("Контрольна сума індексу OSM не збігається")
        with closing(sqlite3.connect(stage.resolve().as_uri() + "?mode=ro", uri=True)) as con:
            if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError("Пошкоджений індекс OSM")
            meta = dict(con.execute("SELECT key,value FROM meta"))
            if meta.get("version") != INDEX_VERSION or meta.get("shared_asset") != asset:
                raise ValueError("Несумісний індекс OSM")
            con.execute("SELECT id,name,region,categories,website,social,phones,source_url FROM leads LIMIT 1")
            con.execute("SELECT lead_id,category FROM lead_categories LIMIT 1")
        if cancel is not None and cancel.is_set():
            raise InterruptedError()
        stage.replace(path)
        return True
    finally:
        stage.unlink(missing_ok=True)
