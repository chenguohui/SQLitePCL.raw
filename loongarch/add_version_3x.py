#!/usr/bin/env python3
"""Generate a versions-3x.json entry for a new SQLite package version.

The SQLite package is versioned by the SQLite library version (3.53.4,
3.54.0, ...).  This script downloads the official package, reads the SQLite
version/source id from its linux-x64 shared library, derives the matching
sqlite.org amalgamation URL (and its SHA256), and prints a JSON entry (or
appends it to loongarch/versions-3x.json with --apply).
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSIONS_JSON = os.path.join(ROOT, "loongarch", "versions-3x.json")
PACKAGE_ID = "SQLite"


def run(command, **kwargs):
    return subprocess.run(command, check=True, text=True, **kwargs)


def curl_file(url, path):
    if os.path.isfile(path) and os.path.getsize(path) > 0:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    run(
        [
            "curl",
            "-fL",
            "--retry",
            "5",
            "--retry-all-errors",
            "--connect-timeout",
            "30",
            "-C",
            "-",
            "-m",
            "900",
            "-o",
            path,
            url,
        ]
    )


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sqlite_version_code(version):
    parts = [int(x) for x in version.split(".")]
    while len(parts) < 3:
        parts.append(0)
    return parts[0] * 1_000_000 + parts[1] * 10_000 + parts[2] * 100


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="SQLite package version, e.g. 3.54.1")
    parser.add_argument(
        "--work",
        default=None,
        help="download directory (default: /tmp/loongarch-add-3x-<version>)",
    )
    parser.add_argument(
        "--skip-amalgamation",
        action="store_true",
        help="do not download the sqlite.org zip; leave amalgamation_sha256 empty",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="append the generated entry to loongarch/versions-3x.json",
    )
    args = parser.parse_args()

    version = args.version
    work = args.work or f"/tmp/loongarch-add-3x-{version}"
    os.makedirs(work, exist_ok=True)

    official_url = f"https://www.nuget.org/api/v2/package/{PACKAGE_ID}/{version}"
    official_nupkg = os.path.join(work, f"{PACKAGE_ID}.{version}.nupkg")
    curl_file(official_url, official_nupkg)
    official_sha = sha256(official_nupkg)

    linux_x64_so = os.path.join(work, "libe_sqlite3.linux-x64.so")
    with open(linux_x64_so, "wb") as handle:
        run(
            [
                "unzip",
                "-p",
                official_nupkg,
                "runtimes/linux-x64/native/libe_sqlite3.so",
            ],
            stdout=handle,
        )

    text = run(["strings", "-a", linux_x64_so], capture_output=True).stdout
    versions = sorted(set(re.findall(r"^3\.\d+\.\d+$", text, re.M)))
    if not versions:
        raise SystemExit("could not find the SQLite version in the official .so")
    sqlite_version = versions[-1]
    if sqlite_version != version:
        print(
            f"WARNING: package version {version} contains SQLite {sqlite_version}",
            file=sys.stderr,
        )

    source_ids = re.findall(
        r"^(20\d\d-\d\d-\d\d \d\d:\d\d:\d\d [0-9a-f]{60,64})", text, re.M
    )
    source_id = source_ids[0] if source_ids else None
    year = source_id[:4] if source_id else "unknown"

    code = sqlite_version_code(sqlite_version)
    amalgamation_url = (
        f"https://www.sqlite.org/{year}/sqlite-amalgamation-{code}.zip"
    )
    amalgamation_sha = ""
    if not args.skip_amalgamation:
        amalgamation_zip = os.path.join(work, f"sqlite-amalgamation-{code}.zip")
        curl_file(amalgamation_url, amalgamation_zip)
        amalgamation_sha = sha256(amalgamation_zip)
    else:
        print("WARNING: --skip-amalgamation leaves amalgamation_sha256 empty", file=sys.stderr)

    entry = {
        "version": version,
        "sqlite": sqlite_version,
        "so_key": sqlite_version,
        "amalgamation_url": amalgamation_url,
        "amalgamation_sha256": amalgamation_sha,
        "official_nupkg_url": official_url,
        "official_nupkg_sha256": official_sha,
        "native_file": "libe_sqlite3.so",
        "skip_targets": True,
    }

    print(json.dumps(entry, indent=2))

    if args.apply:
        data = json.load(open(VERSIONS_JSON))
        if any(v["version"] == version for v in data["versions"]):
            raise SystemExit(f"versions-3x.json already contains {version}")
        data["versions"].append(entry)
        data["versions"].sort(
            key=lambda v: [int(x) for x in re.findall(r"\d+", v["version"])]
        )
        with open(VERSIONS_JSON, "w") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
        print(f"appended {version} to {VERSIONS_JSON}", file=sys.stderr)
    else:
        print(
            f"dry run; add --apply to append {version} to versions-3x.json",
            file=sys.stderr,
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
