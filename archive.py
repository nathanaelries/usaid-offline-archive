#!/usr/bin/env python3
"""Verify archive files and stand up the local offline replay server."""
import argparse
import hashlib
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlsplit
from urllib.request import urlopen
from urllib.request import urlopen
from zipfile import ZipFile

KIT = Path(__file__).resolve().parent
BASE = "usaid-baseline-2025-01"
TORRENT_FOLDER = "75f05fd9-ffe0-447d-be70-66d1e4bc4b6d"
IMAGE = "docker.io/webrecorder/pywb:2.10.1"
RUNTIME = "pywb-2.10.1-linux-amd64.tar.gz"
IMAGE_ID = "sha256:42d2030f932eee2a9103bd72e8d2d2aa4cc9d335e57df488fb3f3f1be6419767"
CONTAINER = "usaid-portable-replay"
NETWORK = "usaid-portable-offline"
FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def manifest(directory):
    data = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if data["format"] != 1 or data["kind"] not in {"baseline", "update"}:
        raise ValueError(f"Unsupported manifest in {directory}")
    for name, info in data["files"].items():
        if not FILENAME.fullmatch(name) or info["size"] < 1 or not re.fullmatch(r"[0-9a-f]{64}", info["sha256"]):
            raise ValueError(f"Invalid file entry in {directory}: {name}")
    return data


def check_file(path, info):
    if path.stat().st_size != info["size"]:
        raise ValueError(f"Size mismatch: {path}")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != info["sha256"]:
            raise ValueError(f"SHA-256 mismatch: {path}")


def verify(directory, data):
    for name, info in data["files"].items():
        check_file(directory / name, info)
        print(f"Verified {name}", flush=True)


def fetch_baseline(directory):
    data = manifest(KIT / "baseline")
    directory.mkdir(parents=True, exist_ok=True)
    for name, info in data["files"].items():
        destination = directory / name
        if destination.is_file():
            check_file(destination, info)
            continue
        partial = destination.with_suffix(".wacz.part")
        if not partial.exists() or partial.stat().st_size != info["size"]:
            for _ in range(2):
                with urlopen(data["source"], timeout=45) as response:
                    upstream = {record["name"]: record for record in json.load(response)["resources"]}
                asset = upstream[name]
                url = urlsplit(asset["path"])
                expected_path = f"/crawls/{TORRENT_FOLDER}/{name}"
                if (url.scheme != "https" or url.hostname != "files.browsertrix.com"
                        or url.path != expected_path or asset["hash"] != info["sha256"] or asset["size"] != info["size"]):
                    raise ValueError(f"Unexpected publisher URL, size or hash for {name}")
                result = subprocess.run(["curl", "--fail", "--location", "--retry", "4", "--continue-at", "-",
                                         "--connect-timeout", "25", "--output", str(partial), asset["path"]])
                if result.returncode == 0:
                    break
            else:
                raise ValueError(f"Publisher download failed for {name}. Rerun fetch-baseline to resume it.")
        check_file(partial, info)
        partial.replace(destination)
        print(f"Downloaded and verified {name}", flush=True)


def unpack_wacz(path, target):
    with ZipFile(path) as package:
        # The published replay index uses the original local import's archive
        # stem and WACZ member order as its filename convention.
        members = [item for item in package.infolist()
                   if item.filename.startswith("archive/") and item.filename.endswith(".warc.gz")]
        if not members:
            raise ValueError(f"No WARCs in {path.name}")
        for number, info in enumerate(members, start=1):
            name = f"{path.stem}-{number:04}.warc.gz"
            with package.open(info) as reader, (target / name).open("xb") as writer:
                shutil.copyfileobj(reader, writer, 1024 * 1024)


def unpack_update(directory, data, archive, indexes):
    for name in data["files"]:
        if name.endswith((".warc", ".warc.gz")):
            target = archive
        elif name.endswith(".cdxj"):
            target = indexes
        else:
            continue
        if (target / name).exists():
            check_file(target / name, data["files"][name])
            continue
        with (directory / name).open("rb") as source, (target / name).open("xb") as dest:
            shutil.copyfileobj(source, dest, 1024 * 1024)


def prepare(baseline, updates, state):
    if state.exists():
        raise ValueError(f"Replay directory already exists: {state}. Choose a new --state directory to rebuild.")
    base_data = manifest(KIT / "baseline")
    verify(baseline, base_data)
    update_data = [(path, manifest(path)) for path in updates]
    for path, data in update_data:
        if data["kind"] != "update":
            raise ValueError(f"Expected an update manifest in {path}")
        verify(path, data)
    state.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".usaid-", dir=state.parent) as transient:
        root = Path(transient) / "replay"
        archive = root / "collections/usaid/archive"
        indexes = root / "collections/usaid/indexes"
        assets = root / "assets"
        for path in (archive, indexes, assets):
            path.mkdir(parents=True)
        shutil.copy2(KIT / "config.yaml", root)
        shutil.copytree(KIT / "templates", root / "templates")
        with ZipFile(KIT / "baseline" / "indexes.zip") as package:
            for info in package.infolist():
                if not FILENAME.fullmatch(info.filename) or not info.filename.endswith(".cdxj"):
                    raise ValueError(f"Unexpected index entry: {info.filename}")
                with package.open(info) as source, (indexes / info.filename).open("xb") as dest:
                    shutil.copyfileobj(source, dest)
        for name in base_data["files"]:
            unpack_wacz(baseline / name, archive)
        lists = {"release-downloads.json": {}, "oig-downloads.json": {}}
        for path, data in update_data:
            unpack_update(path, data, archive, indexes)
            for name, links in lists.items():
                if name not in data["files"]:
                    continue
                for row in json.loads((path / name).read_text(encoding="utf-8")):
                    key = (row["timestamp"], row["url"])
                    if key in links and links[key] != row:
                        raise ValueError(f"Updates disagree about {row['url']}")
                    links[key] = row
        for name, links in lists.items():
            if links:
                (assets / name).write_text(
                    json.dumps(sorted(links.values(), key=lambda row: row["label"].casefold())), encoding="utf-8")
        validate_indexes(indexes, archive)
        generate_landing_page(root, assets / "release-downloads.json", assets / "oig-downloads.json")
        root.rename(state)
    print(f"Prepared replay at {state}")


def validate_indexes(indexes, archive):
    sizes = {path.name: path.stat().st_size for path in archive.iterdir()}
    for path in sorted(indexes.glob("*.cdxj")):
        with path.open("rb") as stream:
            for line in stream:
                row = json.loads(line.split(b" ", 2)[2])
                filename = row["filename"]
                offset, length = int(row["offset"]), int(row["length"])
                if offset < 0 or length < 1 or offset + length > sizes.get(filename, 0):
                    raise ValueError(f"Invalid WARC extent in {path.name} for {filename}")


def generate_landing_page(state, release_list, oig_list=None):
    import html
    from urllib.parse import quote
    template = state / "templates" / "index.html"
    sections = []
    historic = json.loads((KIT / "baseline" / "historical-downloads.json").read_text(encoding="utf-8"))
    if release_list.exists():
        sections.append(("November–December 2026 downloads", json.loads(release_list.read_text(encoding="utf-8"))))
    if oig_list and oig_list.exists():
        sections.append(("Office of Inspector General downloads", json.loads(oig_list.read_text(encoding="utf-8"))))
    sections.append(("January 2025 captured downloads", historic))
    def escape(text):
        return html.escape(text, quote=True).replace("{", "&#123;").replace("}", "&#125;")

    content = []
    for title, links in sections:
        content.append(f"<details><summary>{title} ({len(links)})</summary><ul>")
        for row in links:
            url = quote(row["url"], safe=":/?&=%+;@,$!()*'[]~-._")
            route = f"/usaid/{row['timestamp']}id_/{url}"
            content.append(f'<li><a href="{escape(route)}">{escape(row["label"])}</a></li>')
        content.append("</ul></details>")
    source = template.read_text(encoding="utf-8")
    update_links = []
    if release_list.exists():
        update_links.append('<li><a href="/usaid/20261208035451/https://www.usaid.gov/">December 2026 USAID Files capture</a></li>')
    if release_list.exists() or (oig_list and oig_list.exists()):
        update_links.append('<li><a href="/usaid/*/https://oig.usaid.gov/">Office of Inspector General calendar</a></li>')
    source = source.replace("<!-- UPDATE_PAGE -->", "\n".join(update_links))
    template.write_text(source.replace("<!-- DOWNLOADS -->", "\n".join(content)), encoding="utf-8")


def engine_name(choice):
    engine = choice or next((name for name in ("podman", "docker") if shutil.which(name)), None)
    if not engine:
        raise ValueError("Install Podman or Docker before starting replay.")
    return engine


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def start(args):
    engine = engine_name(args.engine)
    if not (args.state / "config.yaml").is_file():
        raise ValueError("Run prepare before starting replay.")
    inspected = subprocess.run([engine, "image", "inspect", "--format", "{{.Id}}", IMAGE],
                               capture_output=True, text=True)
    if inspected.stdout.strip().removeprefix("sha256:") != IMAGE_ID.removeprefix("sha256:"):
        runtime = json.loads((KIT / "runtime.json").read_text(encoding="utf-8"))
        check_file(args.downloads / RUNTIME, runtime)
        run(engine, "load", "--input", str(args.downloads / RUNTIME))
        loaded = run(engine, "image", "inspect", "--format", "{{.Id}}", IMAGE, capture_output=True, text=True)
        if loaded.stdout.strip().removeprefix("sha256:") != IMAGE_ID.removeprefix("sha256:"):
            raise ValueError("Loaded image ID differs from the release image.")
    network = run(engine, "network", "ls", "--format", "{{.Name}}", capture_output=True, text=True)
    if NETWORK not in network.stdout.splitlines():
        run(engine, "network", "create", "--internal", NETWORK)
    mode = run(engine, "network", "inspect", "--format", "{{.Internal}}", NETWORK,
               capture_output=True, text=True)
    if mode.stdout.strip() != "true":
        raise ValueError(f"Network {NETWORK} must be internal.")
    volume = f"{args.state.resolve()}:/archive:ro"
    if sys.platform == "linux" and Path("/sys/fs/selinux/enforce").exists():
        volume += ",z"
    run(engine, "run", "--detach", "--rm", "--name", CONTAINER, "--pull", "never",
        "--network", NETWORK, "--publish", f"127.0.0.1:{args.port}:8097",
        "--volume", volume, "--workdir", "/archive", "--entrypoint", "wayback", IMAGE_ID,
        "--bind", "0.0.0.0", "--port", "8097")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        connection = HTTPConnection("127.0.0.1", args.port, timeout=2)
        try:
            connection.request("GET", "/")
            if connection.getresponse().status == 200:
                print(f"Open http://127.0.0.1:{args.port}/")
                return
        except (OSError, HTTPException):
            pass
        finally:
            connection.close()
        time.sleep(0.25)
    raise ValueError(f"The replay server did not respond. Check {engine} logs {CONTAINER}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--downloads", type=Path, default=KIT / "downloads")
    parser.add_argument("--state", type=Path, default=KIT / "replay")
    parser.add_argument("--engine", choices=("podman", "docker"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fetch-baseline", help="Download the seven baseline files from their publisher.")
    verify_parser = commands.add_parser("verify")
    verify_parser.add_argument("--update", type=Path, action="append", default=[])
    prep = commands.add_parser("prepare")
    prep.add_argument("--update", type=Path, action="append", default=[])
    start_parser = commands.add_parser("start")
    start_parser.add_argument("--port", type=int, default=8097)
    commands.add_parser("stop")
    args = parser.parse_args()
    base = args.downloads / BASE
    torrent_base = args.downloads / TORRENT_FOLDER
    if args.command != "fetch-baseline" and torrent_base.is_dir():
        files = manifest(KIT / "baseline")["files"]
        if not all((base / name).is_file() and (base / name).stat().st_size == files[name]["size"] for name in files):
            base = torrent_base
    if args.command == "fetch-baseline":
        fetch_baseline(base)
    elif args.command == "verify":
        verify(base, manifest(KIT / "baseline"))
        for path in args.update:
            verify(path, manifest(path))
    elif args.command == "prepare":
        prepare(base, args.update, args.state)
    elif args.command == "start":
        start(args)
    elif args.command == "stop":
        run(engine_name(args.engine), "stop", CONTAINER)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
