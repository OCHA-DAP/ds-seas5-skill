"""Sync the rendered ENSO slides between the local repo and the dev blob.

The slides (~730 MB of per-country SVGs + PDFs) are too heavy for git or for
the Pages artifact, so pages/enso/slides/ is gitignored and they live in the
dev `projects` container under {PROJECT_PREFIX}/processed/enso_slides/. The
/enso/ page reads them straight from there through the team's token issuer
(chd-ds-token-issuer, app `seas5-skill`, tier `enso-slides`: a read-only SAS
for this folder alone, valid 24 h).

Layout (one folder per upload, so a new set switches over in one step):

    <version>/{ISO3}_slide{1,2}[_fr].svg   gzip-compressed, Content-Encoding: gzip
    <version>/{ISO3}[_fr].pdf
    <version>/_bundle.json                 names, sizes and sha256 of the files
    current.json                           the page's list of countries and
                                           issuance (countries.json) + "version"

<version> is the upload time in UTC (YYYYMMDDTHHMMSSZ). Files in a version
folder never change, so browsers may keep them a year; current.json is
"no-cache". `upload` writes current.json last: until then the page keeps
reading the previous version, and a failed upload never shows. Old version
folders stay (a page left open still reads its version); delete them by hand.

The flat files directly under enso_slides/ (*.svg, *.pdf, countries.json,
_bundle.json) are the layout before December 2026, which the Pages deploy
used to download. Nothing reads them once the token-issuer page is live.

    uv run python pipeline/sync_enso_slides.py upload
    uv run python pipeline/sync_enso_slides.py download [--dest DIR]

Upload needs DSCI_AZ_BLOB_DEV_SAS_WRITE; download only the read SAS
(DSCI_AZ_BLOB_DEV_SAS).
"""

import argparse
import gzip
import hashlib
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import ocha_stratus as stratus
from azure.storage.blob import ContentSettings

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from src.constants import PROJECT_PREFIX  # noqa: E402

BLOB_PREFIX = f"{PROJECT_PREFIX}/processed/enso_slides/"
CURRENT = "current.json"
LOCAL = HERE.parent / "pages" / "enso" / "slides"
MANIFEST_LOCAL = HERE.parent / "pages" / "enso" / "countries.json"
WORKERS = 12
TYPES = {".svg": "image/svg+xml", ".pdf": "application/pdf",
         ".json": "application/json"}
GZIP = {".svg", ".json"}              # PDFs are compressed already
IMMUTABLE = "public, max-age=31536000, immutable"
NO_CACHE = "no-cache"


def _files_to_upload() -> list[Path]:
    files = sorted(p for p in LOCAL.iterdir()
                   if p.suffix in (".svg", ".pdf") and p.is_file())
    if not files:
        raise SystemExit(f"nothing to upload in {LOCAL}")
    if not MANIFEST_LOCAL.is_file():
        raise SystemExit(f"missing {MANIFEST_LOCAL}")
    return files


def _put(cc, name: str, raw: bytes, suffix: str, cache: str) -> None:
    """Upload one file with its type, gzip where it helps, and retry twice."""
    zipped = suffix in GZIP
    data = gzip.compress(raw, mtime=0) if zipped else raw
    settings = ContentSettings(content_type=TYPES[suffix],
                               content_encoding="gzip" if zipped else None,
                               cache_control=cache)
    for attempt in range(3):
        try:
            cc.get_blob_client(f"{BLOB_PREFIX}{name}").upload_blob(
                data, overwrite=True, content_settings=settings)
            return
        except Exception:  # noqa: BLE001 — network or service error: retry
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def _get(name: str) -> bytes:
    data = stratus.load_blob_data(f"{BLOB_PREFIX}{name}", stage="dev",
                                  container_name="projects")
    # gzip-stored files come back compressed unless the SDK decoded them
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def upload() -> None:
    files = _files_to_upload()
    manifest = json.loads(MANIFEST_LOCAL.read_text())
    if isinstance(manifest, list):          # older renders wrote a bare list
        manifest = {"countries": manifest}
    version = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    # names + sizes + hashes of the uncompressed files, so download can verify
    bundle = {
        f.name: {"bytes": f.stat().st_size,
                 "sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
        for f in files
    }
    print(f"Uploading {len(files)} files "
          f"({sum(v['bytes'] for v in bundle.values()) / 1e6:.0f} MB "
          f"before compression) to dev:projects/{BLOB_PREFIX}{version}/")
    cc = stratus.get_container_client(container_name="projects", stage="dev",
                                      write=True)

    def _up(f: Path) -> str:
        _put(cc, f"{version}/{f.name}", f.read_bytes(), f.suffix, IMMUTABLE)
        return f.name

    # Any failure raises here, before current.json changes: the page keeps
    # reading the previous version.
    with ThreadPoolExecutor(WORKERS) as ex:
        for i, _ in enumerate(ex.map(_up, files), 1):
            if i % 100 == 0:
                print(f"  {i}/{len(files)}")
    _put(cc, f"{version}/_bundle.json", json.dumps(bundle).encode(), ".json",
         IMMUTABLE)
    manifest["version"] = version
    _put(cc, CURRENT, json.dumps(manifest, ensure_ascii=False).encode(),
         ".json", NO_CACHE)
    print(f"upload done: version {version} is live")


def download(dest: Path) -> None:
    current = json.loads(_get(CURRENT))
    version = current["version"]
    bundle = json.loads(_get(f"{version}/_bundle.json"))
    dest.mkdir(parents=True, exist_ok=True)
    names = sorted(bundle)
    print(f"Downloading version {version}: {len(names)} files "
          f"({sum(v['bytes'] for v in bundle.values()) / 1e6:.0f} MB)")

    def _down(name: str) -> None:
        data = _get(f"{version}/{name}")
        if hashlib.sha256(data).hexdigest() != bundle[name]["sha256"]:
            raise RuntimeError(f"{name}: hash mismatch")
        (dest / name).write_bytes(data)

    with ThreadPoolExecutor(WORKERS) as ex:
        for i, _ in enumerate(ex.map(_down, names), 1):
            if i % 100 == 0:
                print(f"  {i}/{len(names)}")
    # the page's list of countries sits one level up from the slides dir
    (dest.parent / "countries.json").write_text(
        json.dumps(current, ensure_ascii=False))
    print(f"download done -> {dest}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["upload", "download"])
    ap.add_argument("--dest", type=Path, default=LOCAL,
                    help="download target dir (default: pages/enso/slides)")
    args = ap.parse_args()
    if args.action == "upload":
        upload()
    else:
        download(args.dest)
