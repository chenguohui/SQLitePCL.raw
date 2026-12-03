#!/usr/bin/env python3
"""Generate a versions.json entry for a new SQLitePCLRaw 2.1.x release.

The script downloads the official SQLitePCLRaw.lib.e_sqlite3 package, reads the
SQLite version/source id from its linux-x64 shared library, derives the
matching sqlite.org amalgamation URL (and its SHA256), checks which managed
packages exist for that version on nuget.org, and prints a JSON entry (or
appends it to loongarch/versions.json with --apply).

Usage:
    ./loongarch/add_version.py 2.1.15
    ./loongarch/add_version.py 2.1.15 --apply
    ./loongarch/add_version.py 2.1.15 --work /tmp/my-work --skip-amalgamation
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSIONS_JSON = os.path.join(ROOT, "loongarch", "versions.json")
PACKAGE_ID = "SQLitePCLRaw.lib.e_sqlite3"

MANAGED_CANDIDATES = [
    "SQLitePCLRaw.core",
    "SQLitePCLRaw.ugly",
    "SQLitePCLRaw.provider.dynamic_cdecl",
    "SQLitePCLRaw.provider.dynamic_stdcall",
    "SQLitePCLRaw.provider.internal",
    "SQLitePCLRaw.provider.winsqlite3",
    "SQLitePCLRaw.provider.e_sqlite3",
    "SQLitePCLRaw.provider.e_sqlcipher",
    "SQLitePCLRaw.provider.e_sqlite3mc",
    "SQLitePCLRaw.provider.sqlite3",
    "SQLitePCLRaw.provider.sqlcipher",
    "SQLitePCLRaw.provider.sqlite3mc",
    "SQLitePCLRaw.bundle_green",
    "SQLitePCLRaw.bundle_e_sqlite3",
    "SQLitePCLRaw.bundle_e_sqlcipher",
    "SQLitePCLRaw.bundle_e_sqlite3mc",
    "SQLitePCLRaw.bundle_zetetic",
    "SQLitePCLRaw.bundle_winsqlite3",
    "SQLitePCLRaw.bundle_sqlite3",
]

# cb source pins for the releases whose SQLCipher/SQLite3MC packages exist.
CB_META = {
    "2.1.9": {
        "cb_scripts_commit": "cd2922b8867e4360f0976601414bd24a3ad613d8",
        "cb_sqlcipher_commit": "b518962788d090e4daa00341f2141b0e607c577f",
        "cb_sqlite3mc_commit": "66b9225fdcf00dc40fe48ccf9c0a0331432af962",
        "libtomcrypt_commit": "5a3a12c9b343e219a0a1cbc3c47e997e5a39ffa6",
    },
    "2.1.10": {
        "cb_scripts_commit": "cd2922b8867e4360f0976601414bd24a3ad613d8",
        "cb_sqlcipher_commit": "b518962788d090e4daa00341f2141b0e607c577f",
        "cb_sqlite3mc_commit": "b3ad80b7354a12633f3148339b0f0df305c70d52",
        "libtomcrypt_commit": "5a3a12c9b343e219a0a1cbc3c47e997e5a39ffa6",
    },
    "2.1.11": {
        "cb_scripts_commit": "cd2922b8867e4360f0976601414bd24a3ad613d8",
        "cb_sqlcipher_commit": "b518962788d090e4daa00341f2141b0e607c577f",
        "cb_sqlite3mc_commit": "b0f90da0f67a530dd89f9df90b4034b1693acdfb",
        "libtomcrypt_commit": "5a3a12c9b343e219a0a1cbc3c47e997e5a39ffa6",
    },
}


def run(command, **kwargs):
    return subprocess.run(command, check=True, text=True, **kwargs)


def curl_json(url):
    result = run(
        ["curl", "-fsSL", "-m", "60", "-H", "Accept: application/json", url],
        capture_output=True,
    )
    return json.loads(result.stdout)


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


def nuget_versions(package_id):
    url = f"https://api.nuget.org/v3-flatcontainer/{package_id.lower()}/index.json"
    try:
        data = curl_json(url)
    except Exception:
        return []
    return data.get("versions", [])


def nuget_has(package_id, version):
    return version in nuget_versions(package_id)


def sqlite_version_code(version):
    parts = [int(x) for x in version.split(".")]
    while len(parts) < 3:
        parts.append(0)
    return parts[0] * 1_000_000 + parts[1] * 10_000 + parts[2] * 100


def github_tag_commit(tag):
    url = f"https://api.github.com/repos/ericsink/SQLitePCL.raw/commits/{tag}"
    try:
        data = curl_json(url)
    except Exception:
        return None
    return data.get("sha")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="SQLitePCLRaw version, e.g. 2.1.15")
    parser.add_argument(
        "--work",
        default=None,
        help="download directory (default: /tmp/loongarch-add-<version>)",
    )
    parser.add_argument(
        "--skip-amalgamation",
        action="store_true",
        help="do not download the sqlite.org zip; leave amalgamation_sha256 empty",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="append the generated entry to loongarch/versions.json",
    )
    args = parser.parse_args()

    version = args.version
    work = args.work or f"/tmp/loongarch-add-{version}"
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

    managed = [pkg for pkg in MANAGED_CANDIDATES if nuget_has(pkg, version)]
    if "SQLitePCLRaw.bundle_e_sqlite3" not in managed:
        print(
            "WARNING: SQLitePCLRaw.bundle_e_sqlite3 is not published for this version",
            file=sys.stderr,
        )

    native_libs = ["e_sqlite3"]
    native_nupkgs = {}
    for lib in ("e_sqlcipher", "e_sqlite3mc"):
        package = f"SQLitePCLRaw.lib.{lib}"
        if not nuget_has(package, version):
            continue
        native_libs.append(lib)
        nupkg = os.path.join(work, f"{package}.{version}.nupkg")
        curl_file(
            f"https://www.nuget.org/api/v2/package/{package}/{version}", nupkg
        )
        native_nupkgs[lib] = {
            "url": f"https://www.nuget.org/api/v2/package/{package}/{version}",
            "sha256": sha256(nupkg),
        }

    tag = f"v{version}"
    commit = github_tag_commit(tag)
    if commit is None:
        print(
            f"WARNING: upstream tag {tag} not found; tag/commit left empty",
            file=sys.stderr,
        )

    entry = {
        "version": version,
        "sqlite": sqlite_version,
        "so_key": sqlite_version,
        "tag": tag if commit else "",
        "commit": commit or "",
        "amalgamation_url": amalgamation_url,
        "amalgamation_sha256": amalgamation_sha,
        "official_nupkg_url": official_url,
        "official_nupkg_sha256": official_sha,
        "native_libs": native_libs,
        "managed_packages": managed,
    }

    if native_nupkgs:
        entry["native_nupkgs"] = native_nupkgs
        cb_meta = CB_META.get(version)
        if cb_meta:
            entry.update(cb_meta)
        else:
            print(
                "WARNING: sqlcipher/sqlite3mc official packages exist, but cb "
                "commit pins are not known for this version; fill them manually",
                file=sys.stderr,
            )

    print(json.dumps(entry, indent=2))

    if args.apply:
        data = json.load(open(VERSIONS_JSON))
        if any(v["version"] == version for v in data["versions"]):
            raise SystemExit(f"versions.json already contains {version}")
        data["versions"].append(entry)
        with open(VERSIONS_JSON, "w") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
        print(f"appended {version} to {VERSIONS_JSON}", file=sys.stderr)
    else:
        print(
            f"dry run; add --apply to append {version} to versions.json",
            file=sys.stderr,
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
