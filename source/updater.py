"""Version checking and force-update evaluation for Media Converter."""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_UPDATE_URL = "https://raw.githubusercontent.com/Ender909v1/Media-Converter/main/version.json"
FALLBACK_RELEASE_URL = "https://api.github.com/repos/Ender909v1/Media-Converter/releases/latest"
DEFAULT_DOWNLOAD_PAGE = "https://github.com/Ender909v1/Media-Converter/releases/latest"
ALLOWED_DOWNLOAD_PREFIX = "https://github.com/Ender909v1/Media-Converter/"
CACHE_TTL_SECONDS = 600  # 10 minutes

_cache_lock = threading.Lock()
_cache: dict[str, tuple[float, dict]] = {}


def parse_version(version_str: str) -> tuple[int, ...]:
    """Parse a semantic-ish version string like 'v3.0.1' into a tuple of ints."""
    cleaned = str(version_str or "").strip().lstrip("vV")
    nums = [int(n) for n in re.findall(r"\d+", cleaned)]
    return tuple(nums) if nums else (0,)


def compare_versions(a: str, b: str) -> int:
    """Compare two version strings. Returns -1 if a < b, 0 if a == b, 1 if a > b."""
    pa = list(parse_version(a))
    pb = list(parse_version(b))
    length = max(len(pa), len(pb))
    pa.extend([0] * (length - len(pa)))
    pb.extend([0] * (length - len(pb)))
    if pa < pb:
        return -1
    if pa > pb:
        return 1
    return 0


def sanitize_download_url(url: str | None) -> str:
    """Allow update downloads only from this repository on GitHub."""
    cleaned = str(url or "").strip()
    if cleaned.startswith(ALLOWED_DOWNLOAD_PREFIX):
        return cleaned
    return DEFAULT_DOWNLOAD_PAGE


def is_valid_pe_exe(path: Path) -> bool:
    """Verify the downloaded file exists and begins with the Windows PE 'MZ' header."""
    try:
        if not path.is_file() or path.stat().st_size < 2:
            return False
        with path.open("rb") as f:
            return f.read(2) == b"MZ"
    except OSError:
        return False


def build_windows_updater_script(target_exe: Path, new_exe: Path) -> str:
    """Build a self-deleting batch script that replaces target_exe once unlocked and restarts it."""
    target = str(target_exe)
    new_path = str(new_exe)
    return "\r\n".join([
        "@echo off",
        "setlocal",
        f'set "TARGET={target}"',
        f'set "NEW={new_path}"',
        "for /L %%i in (1,1,40) do (",
        '  move /Y "%NEW%" "%TARGET%" >nul 2>&1 && goto launched',
        "  timeout /t 1 /nobreak >nul",
        ")",
        "goto done",
        ":launched",
        'start "" "%TARGET%"',
        ":done",
        'del "%~f0" >nul 2>&1',
        "",
    ])


def evaluate_manifest(current_version: str, manifest: dict, platform: str = "windows") -> dict:
    """Evaluate a parsed version.json manifest against current_version."""
    latest = str(manifest.get("latest_version") or current_version).strip()
    min_ver = str(manifest.get("min_version") or current_version).strip()
    update_available = compare_versions(current_version, latest) < 0
    force_update = update_available or (compare_versions(current_version, min_ver) < 0)

    urls = manifest.get("download_urls") or {}
    raw_url = (
        (urls.get(platform) if isinstance(urls, dict) else None)
        or manifest.get("download_url")
        or DEFAULT_DOWNLOAD_PAGE
    )
    download_url = sanitize_download_url(raw_url)

    return {
        "current_version": current_version,
        "latest_version": latest,
        "min_version": min_ver,
        "update_available": update_available,
        "force_update": force_update,
        "release_notes": str(manifest.get("release_notes") or ""),
        "download_url": str(download_url),
        "error": None,
    }


def _fetch_json(url: str, current_version: str) -> dict:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"Media-Converter/{current_version}"},
    )
    with urllib.request.urlopen(req, timeout=4) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_for_update(
    current_version: str,
    platform: str = "windows",
    force_refresh: bool = False,
    url_override: str | None = None,
) -> dict:
    """Fetch version.json (with fallback to GitHub releases) and evaluate update status.

    Fails open on network/404 errors so the app remains usable offline or before
    the repository is renamed/pushed.
    """
    frozen = getattr(sys, "frozen", False)
    env_url = "" if frozen else os.environ.get("MEDIA_CONVERTER_UPDATE_URL", "").strip()
    target_url = (url_override or env_url or DEFAULT_UPDATE_URL).strip()
    use_cache = not force_refresh and not url_override and not env_url
    cache_key = f"{current_version}:{platform}:{target_url}"

    if use_cache:
        with _cache_lock:
            entry = _cache.get(cache_key)
            if entry and (time.time() - entry[0]) < CACHE_TTL_SECONDS:
                return dict(entry[1])

    result: dict | None = None
    last_error: str | None = None

    try:
        manifest = _fetch_json(target_url, current_version)
        if isinstance(manifest, dict) and ("latest_version" in manifest or "min_version" in manifest):
            result = evaluate_manifest(current_version, manifest, platform)
        else:
            last_error = "Invalid version manifest format."
    except Exception as exc:
        last_error = str(exc)

    if result is None and target_url == DEFAULT_UPDATE_URL:
        try:
            release = _fetch_json(FALLBACK_RELEASE_URL, current_version)
            tag = str(release.get("tag_name") or "").strip()
            if tag:
                manifest = {
                    "latest_version": tag.lstrip("vV"),
                    "min_version": current_version,
                    "force_update": False,
                    "release_notes": str(release.get("body") or ""),
                    "download_url": str(release.get("html_url") or DEFAULT_DOWNLOAD_PAGE),
                }
                result = evaluate_manifest(current_version, manifest, platform)
        except Exception as exc:
            last_error = str(exc)

    if result is None:
        result = {
            "current_version": current_version,
            "latest_version": current_version,
            "min_version": current_version,
            "update_available": False,
            "force_update": False,
            "release_notes": "",
            "download_url": DEFAULT_DOWNLOAD_PAGE,
            "error": last_error,
        }

    if use_cache:
        with _cache_lock:
            _cache[cache_key] = (time.time(), dict(result))

    return result
