"""Device-side sync + match client for OSM tiles.

Per the binding architecture rule, the device talks to exactly one host:
app.europilot.eu. The cold path (`sync`/`poll`) fetches the signed manifest for
the current 2-degree group, verifies the gateway's Ed25519 signature against a
pinned key, and downloads only the tiles whose content hash changed -- checking
each download's sha256 against the signed manifest. The hot path (`match`) runs
against the in-memory roads and never blocks or hits the network.

Fails closed at every step: an unverifiable manifest, a hash mismatch, or a
missing tile leaves the old data in place (or none), and `match` returns
Advisory.none() so the caller falls back to its other sources.

Disk cache: every verified manifest and tile is also written under `cache_dir`
(on the device /data/media/0/europilot/osm-cache). On start the cache is loaded
before the network sync, nearest tile first, so the map is there within seconds
instead of after a full re-download over LTE. Nothing on disk is trusted as-is:
the cached manifest is re-verified against the pinned key and every cached tile
against that manifest's hash, exactly like a download. The background sync
afterwards replaces whatever changed.
"""

import json
import os
import threading
import time
import urllib.error
import urllib.request

from europilot.osm.match import match as match_pose
from europilot.osm.tile import decode_tile
from europilot.osm.types import Advisory
from gateway.osm.grid import group_of, tile_of
from gateway.osm.manifest import content_hash, manifest_etag, tiles_to_fetch, verify_manifest

# The gateway's tile-signing public key (Ed25519), separate from flags.py's key.
# Its private half lives only on the gateway as EUROPILOT_OSM_SIGNING_KEY; the
# device verifies every manifest against this pinned public half and trusts no
# unsigned feed. Rotating it here strands any device still pinned to the old key,
# so change it only in a deliberate key rotation.
OSM_TILE_PUBKEY_B64 = "Pw0CvtpvxfI3G6skI3LMtILJpfvZ/AyH19Vr4HvOUmU="

REFRESH_INTERVAL_S = 300.0
DEVICE_CACHE_DIR = "/data/media/0/europilot/osm-cache"
REQUEST_TIMEOUT_S = 10.0

# Decoded roads are big Python object graphs. Keeping a whole 2-degree group
# (64 tiles of 0.25 deg) decoded -- and never dropping a group once you drive out
# of it -- grew europilot.osm.d to 1.7 GB on a 3.6 GB comma four and tripped
# "Low Memory" on long drives (EUROPILOT-73). Only the tiles within this
# Chebyshev radius of the car stay decoded; the rest lives verified on disk and
# is decoded again when the car gets near.
RESIDENT_RADIUS = 1


def default_cache_dir() -> str | None:
    """Where tiles persist across restarts: env override, else /data on a device, else none."""
    env = os.getenv("EUROPILOT_OSM_CACHE_DIR")
    if env is not None:
        return env or None   # empty string disables the cache
    return DEVICE_CACHE_DIR if os.path.isdir("/data/media/0") else None


def _nearest_first(refs, tile: tuple[int, int] | None):
    """The tile under the car first, then outward -- so the map is usable early."""
    if tile is None:
        return list(refs)
    return sorted(refs, key=lambda r: max(abs(r.tile_lat - tile[0]), abs(r.tile_lon - tile[1])))


def gateway_host() -> str:
    return os.getenv("EUROPILOT_API_HOST", "https://app.europilot.eu").rstrip("/")


def _http_get(url: str, headers: dict) -> tuple[int, bytes, str]:
    """(status, body, etag). status 0 on transport failure; 304 carries no body."""
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as resp:
            return resp.status, resp.read(), (resp.headers.get("ETag") or "").strip('"')
    except urllib.error.HTTPError as e:
        return e.code, b"", (e.headers.get("ETag") or "").strip('"')
    except Exception:
        return 0, b"", ""


class OsmTileClient:
    def __init__(self, host: str | None = None, pubkey_b64: str = OSM_TILE_PUBKEY_B64,
                 transport=None, cache_dir: str | None = ""):
        self._cache_dir = default_cache_dir() if cache_dir == "" else cache_dir
        self._cache_loaded: set[tuple[int, int]] = set()
        self._host = host or gateway_host()
        self._pubkey = pubkey_b64
        self._get = transport or _http_get
        self._lock = threading.Lock()
        self._roads: dict[tuple[int, int], list] = {}
        self._hash: dict[tuple[int, int], str] = {}
        self._group_etag: dict[tuple[int, int], str] = {}
        self._synced_at: dict[tuple[int, int], float] = {}
        self._refreshing = False
        self._center: tuple[int, int] | None = None
        self._fill_needed = False

    # --- cold path -------------------------------------------------------

    def _local_group_hashes(self, group: tuple[int, int]) -> dict[tuple[int, int], str]:
        with self._lock:
            return {t: h for t, h in self._hash.items() if group_of(*t) == group}

    # --- residency -------------------------------------------------------

    def _resident(self, t: tuple[int, int]) -> bool:
        """Whether tile t may stay decoded in memory (caller holds the lock).

        Without a disk cache an evicted tile could not come back, so then every
        tile stays (the old behavior); with no position yet, nothing is dropped.
        """
        if not self._cache_dir or self._center is None:
            return True
        return max(abs(t[0] - self._center[0]), abs(t[1] - self._center[1])) <= RESIDENT_RADIUS

    def _store_roads(self, t: tuple[int, int], roads, h: str) -> None:
        """Record a verified tile: its hash always, its decoded roads only if resident."""
        with self._lock:
            self._hash[t] = h
            if self._resident(t):
                self._roads[t] = roads
            else:
                self._roads.pop(t, None)

    def _set_center(self, tile: tuple[int, int]) -> None:
        """Move the residency window and drop decoded tiles outside it (lock held)."""
        self._center = tile
        for t in [t for t in self._roads if not self._resident(t)]:
            del self._roads[t]
        self._fill_needed = True

    def _fill_resident(self) -> int:
        """Decode, from the verified disk cache, resident tiles not yet in memory."""
        with self._lock:
            self._fill_needed = False
            todo = [(t, h) for t, h in self._hash.items()
                    if t not in self._roads and self._resident(t)]
        loaded = 0
        for t, h in todo:
            gdir = self._group_dir(group_of(*t))
            if gdir is None:
                continue
            try:
                with open(self._tile_path(gdir, *t), "rb") as f:
                    body = f.read()
            except OSError:
                continue
            if content_hash(body) != h:
                continue
            try:
                roads = decode_tile(body)
            except Exception:
                continue
            with self._lock:
                if self._hash.get(t) == h and self._resident(t):
                    self._roads[t] = roads
                    loaded += 1
        return loaded

    # --- disk cache ------------------------------------------------------

    def _group_dir(self, group: tuple[int, int]) -> str | None:
        if not self._cache_dir:
            return None
        return os.path.join(self._cache_dir, f"{group[0]}_{group[1]}")

    def _tile_path(self, gdir: str, tile_lat: int, tile_lon: int) -> str:
        return os.path.join(gdir, f"{tile_lat}_{tile_lon}.bin")

    @staticmethod
    def _write_atomic(path: str, data: bytes) -> None:
        tmp = f"{path}.tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)

    def _cache_write_tile(self, ref, body: bytes) -> None:
        gdir = self._group_dir(group_of(ref.tile_lat, ref.tile_lon))
        if gdir is None:
            return
        try:
            os.makedirs(gdir, exist_ok=True)
            self._write_atomic(self._tile_path(gdir, ref.tile_lat, ref.tile_lon), body)
        except OSError:
            pass   # a full or read-only disk only costs the cache, never the map

    def _cache_write_manifest(self, group: tuple[int, int], manifest: dict) -> None:
        gdir = self._group_dir(group)
        if gdir is None:
            return
        try:
            os.makedirs(gdir, exist_ok=True)
            self._write_atomic(os.path.join(gdir, "manifest.json"), json.dumps(manifest).encode())
            keep = {f"{t['tileLat']}_{t['tileLon']}.bin" for t in manifest.get("tiles", [])}
            for name in os.listdir(gdir):
                if name.endswith(".bin") and name not in keep:
                    os.remove(os.path.join(gdir, name))
        except OSError:
            pass

    def load_cache(self, lat: float, lon: float) -> int:
        """Load this group's tiles from disk (verified), nearest first. Returns tiles loaded.

        Only ever fills tiles not already in memory, and never marks the group
        synced: the network sync still runs right after and wins on any change.
        """
        tile = tile_of(lat, lon)
        group = group_of(*tile)
        gdir = self._group_dir(group)
        with self._lock:
            if gdir is None or group in self._cache_loaded:
                return 0
            self._cache_loaded.add(group)
        try:
            with open(os.path.join(gdir, "manifest.json"), "rb") as f:
                manifest = json.loads(f.read())
        except (OSError, ValueError):
            return 0
        if not verify_manifest(manifest, self._pubkey):
            return 0
        loaded = 0
        for ref in _nearest_first(tiles_to_fetch({}, manifest), tile):
            with self._lock:
                if (ref.tile_lat, ref.tile_lon) in self._hash:
                    continue
            try:
                with open(self._tile_path(gdir, ref.tile_lat, ref.tile_lon), "rb") as f:
                    body = f.read()
            except OSError:
                continue
            if content_hash(body) != ref.content_hash:
                continue
            try:
                roads = decode_tile(body)
            except Exception:
                continue
            with self._lock:
                if (ref.tile_lat, ref.tile_lon) in self._hash:
                    continue
            self._store_roads((ref.tile_lat, ref.tile_lon), roads, ref.content_hash)
            loaded += 1
        return loaded

    # --- network sync ----------------------------------------------------

    def sync(self, lat: float, lon: float) -> bool:
        """Fetch and verify the current group's manifest, pull changed tiles.

        Returns True if the local cache is up to date afterwards (including a 304
        no-change), False if the sync could not be trusted or reached.
        """
        group = group_of(*tile_of(lat, lon))
        headers = {}
        with self._lock:
            etag = self._group_etag.get(group)
        if etag:
            headers["If-None-Match"] = f'"{etag}"'

        status, body, _ = self._get(
            f"{self._host}/osm/manifest?group_lat={group[0]}&group_lon={group[1]}", headers)
        if status == 304:
            self._mark_synced(group)
            return True
        if status != 200 or not body:
            return False

        try:
            manifest = json.loads(body)
        except (json.JSONDecodeError, ValueError):
            return False
        if not verify_manifest(manifest, self._pubkey):
            return False   # unsigned or tampered -- do not trust

        wanted = _nearest_first(tiles_to_fetch(self._local_group_hashes(group), manifest),
                                tile_of(lat, lon))
        for ref in wanted:
            self._fetch_tile(ref)

        self._prune(group, manifest)
        self._cache_write_manifest(group, manifest)
        with self._lock:
            self._group_etag[group] = manifest_etag(manifest)
        self._mark_synced(group)
        return True

    def _fetch_tile(self, ref) -> None:
        status, body, _ = self._get(
            f"{self._host}/osm/tile?tile_lat={ref.tile_lat}&tile_lon={ref.tile_lon}", {})
        if status != 200 or not body:
            return
        if content_hash(body) != ref.content_hash:
            return   # integrity check against the signed manifest failed
        try:
            roads = decode_tile(body)
        except Exception:
            return
        self._cache_write_tile(ref, body)   # disk first: an evicted tile must come back
        self._store_roads((ref.tile_lat, ref.tile_lon), roads, ref.content_hash)

    def _prune(self, group: tuple[int, int], manifest: dict) -> None:
        """Drop cached tiles that left the group's manifest."""
        keep = {(t["tileLat"], t["tileLon"]) for t in manifest.get("tiles", [])}
        with self._lock:
            for t in [t for t in self._hash if group_of(*t) == group and t not in keep]:
                self._roads.pop(t, None)
                self._hash.pop(t, None)

    def _mark_synced(self, group: tuple[int, int]) -> None:
        with self._lock:
            self._synced_at[group] = time.monotonic()

    def _group_fresh(self, group: tuple[int, int]) -> bool:
        """Whether this group was synced recently enough to skip a refresh.

        Freshness is per-group, not global: crossing a 2-degree group boundary
        must trigger a sync for the new group even though the old one was synced a
        moment ago. (The single global timestamp this replaces left the new group
        unsynced -- and the OSM advisory silently dead -- for up to
        REFRESH_INTERVAL_S after every boundary crossing.)
        """
        ts = self._synced_at.get(group)
        return ts is not None and (time.monotonic() - ts) < REFRESH_INTERVAL_S

    def poll(self, lat: float, lon: float) -> None:
        """Low-rate cold-path trigger: refresh in the background when stale."""
        tile = tile_of(lat, lon)
        group = group_of(*tile)
        with self._lock:
            if tile != self._center:
                self._set_center(tile)      # cheap: evicts now, decoding happens below
            stale = not self._group_fresh(group)
            if self._refreshing or not (stale or self._fill_needed):
                return
            self._refreshing = True

        def run():
            try:
                if stale:
                    self.load_cache(lat, lon)   # disk first: map within seconds of start
                    self.sync(lat, lon)
                self._fill_resident()
            finally:
                with self._lock:
                    self._refreshing = False

        threading.Thread(target=run, daemon=True).start()

    # --- hot path --------------------------------------------------------

    def match(self, lat: float, lon: float, heading: float | None = None,
              side: str | None = None, edge: frozenset = frozenset()) -> Advisory:
        """Advisory for the current pose. Never blocks; Advisory.none() if no data."""
        tile = tile_of(lat, lon)
        with self._lock:
            roads = self._roads.get(tile)
        if not roads:
            return Advisory.none()
        return match_pose((lat, lon), heading, roads, side, edge)
