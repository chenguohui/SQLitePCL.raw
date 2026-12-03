#!/usr/bin/env python3
"""Generate the native and managed-mirror matrices for loongarch.yml."""

import json
import os
import sys


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data = json.load(open(os.path.join(root, "loongarch", "versions.json")))

    selected_versions = {
        v.strip() for v in os.environ.get("INPUT_VERSIONS", "").split(",") if v.strip()
    }
    known_versions = {v["version"] for v in data["versions"]}
    missing = sorted(selected_versions - known_versions)
    if missing:
        raise SystemExit("versions are not present in versions.json: " + ", ".join(missing))

    selected_abi = os.environ.get("INPUT_ABI", "both").strip().lower()
    if selected_abi not in {"both", "abi1", "abi2"}:
        raise SystemExit(f"invalid abi input: {selected_abi}")

    abis = ["abi1", "abi2"] if selected_abi == "both" else [selected_abi]

    native = []
    mirror = []

    for version in data["versions"]:
        if selected_versions and version["version"] not in selected_versions:
            continue

        for abi in abis:
            abi_meta = data["abis"][abi]
            mirror.append(
                {
                    "version": version["version"],
                    "abi": abi,
                    "feed_name": abi_meta["feed_name"],
                    "feed_url": abi_meta["feed_url"],
                    "api_key_secret": abi_meta["api_key_secret"],
                }
            )

            for lib in version.get("native_libs", []):
                if lib == "e_sqlite3":
                    kind = "source"
                    package_id = "SQLitePCLRaw.lib.e_sqlite3"
                    native_file = "libe_sqlite3.so"
                else:
                    kind = "cb"
                    package_id = f"SQLitePCLRaw.lib.{lib}"
                    native_file = f"lib{lib}.so"

                native.append(
                    {
                        "version": version["version"],
                        "abi": abi,
                        "lib": lib,
                        "kind": kind,
                        "package_id": package_id,
                        "native_file": native_file,
                        "image": abi_meta["image"],
                        "feed_name": abi_meta["feed_name"],
                        "feed_url": abi_meta["feed_url"],
                        "api_key_secret": abi_meta["api_key_secret"],
                        "tag": version.get("tag", ""),
                        "commit": version.get("commit", ""),
                    }
                )

    if not native:
        raise SystemExit("the selected inputs produced an empty native matrix")

    json.dump({"native": native, "mirror": mirror}, sys.stdout, separators=(",", ":"))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
