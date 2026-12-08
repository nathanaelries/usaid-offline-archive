# USAID Offline Archive

Browse archived USAID websites and their captured downloads without internet access. The public release starts with the January 15–16, 2025 Webrecorder collection. Coverage varies by site and date. [Coverage and sources](COVERAGE.md)

## Get the files

1. Download `usaid-replay-kit.zip` and `pywb-2.10.1-linux-amd64.tar.gz` from the [GitHub release](https://github.com/nathanaelries/usaid-offline-archive/releases/tag/2026-12-08).
2. Extract the kit to its own folder. Make a `downloads` folder inside it and put the pywb image file there.
3. Download the seven historical `.wacz` files. Either open `usaid-baseline-2025-01.torrent` in your BitTorrent client and use the kit's `downloads` directory as its save path, or run `python3 archive.py fetch-baseline` in the kit directory to download directly from Webrecorder over HTTPS. The torrent uses the publisher's folder name, `downloads/75f05fd9-ffe0-447d-be70-66d1e4bc4b6d/`. Its HTTPS web seed can supply pieces while peers are scarce. Use the `.torrent` file to include the web seed. The HTTPS command needs `curl`, resumes partial transfers, and verifies the publisher's SHA-256 checksums.
4. Keep all seven files together in the torrent folder or in `downloads/usaid-baseline-2025-01/`. You can also copy them from an existing Webrecorder download. [Webrecorder collection](https://app.browsertrix.com/explore/usgov-archive/collections/usaid)

The seven captures are about 32.2 GB. Allow about **70 GB of free disk space** for both the downloads and the extracted replay files. Avoid FAT32 because some files exceed 4 GB.

## Open it offline

For a unified Wayback-style calendar, install Python 3.11 or newer and Podman or Docker before disconnecting. The supplied container is Linux x86-64. Podman on Linux was used for release verification.

From the kit directory, run:

```sh
python3 archive.py prepare
python3 archive.py start
```

Open `http://127.0.0.1:8097/` in your browser. Use the calendar to select a capture or expand **January 2025 captured downloads** for direct local file links. Preparation checks every WACZ's SHA-256 and extracts the WARCs into a separate `replay` directory. The server binds to loopback, loads its image from disk when needed, and uses an internal container network.

- To stop the server, run `python3 archive.py stop`.
- If port 8097 is in use, run `python3 archive.py start --port 18097` and open `http://127.0.0.1:18097/`.
- To rebuild from a differently located download directory, put `--downloads PATH` and, optionally, `--state PATH` before the command. Pick a fresh state directory when rebuilding.
- To check the baseline files without extracting them, run `python3 archive.py verify` or use `SHA256SUMS` from inside the seven-file folder.

You can also open individual `.wacz` files in ReplayWeb.page without extracting anything. Install its desktop app or browser app before going offline. [ReplayWeb.page offline instructions](https://replayweb.page/docs/user-guide/offline-use/)

## Apply an update

The release also offers `usaid-oig-2026-12-08.zip`, a small capture of the Office of Inspector General site that includes the Global Health page. Extract the ZIP, then pass the resulting `usaid-oig-2026-12-08` directory to `--update`. A dated update includes its own `manifest.json`; keep its files together. Stop the old replay and prepare a fresh state directory. Repeat `--update PATH` for updates you want to include.

```sh
python3 archive.py stop
python3 archive.py --state replay-updated prepare --update /path/to/dated-update
python3 archive.py --state replay-updated start
```

Existing `.wacz` files can be reused. The setup verifies an update's contents before importing it. The release catalog only lists publicly distributed packages.

## Verify the kit itself

GitHub Releases lists SHA-256 digests for the attached files. `KIT-SHA256SUMS` also lists the small replay kit, runtime, and torrent metadata. `SHA256SUMS` covers the seven WACZ files. [GitHub release](https://github.com/nathanaelries/usaid-offline-archive/releases/tag/2026-12-08)
