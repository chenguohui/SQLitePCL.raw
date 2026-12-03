#!/usr/bin/env python3
"""Generate the native-library matrix for loongarch-full.yml."""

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

    include = []
    for version in data["versions"]:
        if selected_versions and version["version"] not in selected_versions:
            continue

        for abi in abis:
            for lib in version.get("native_libs", []):
                if lib == "e_sqlite3":
                    continue

                if lib not in version.get("native_nupkgs", {}):
                    raise SystemExit(
                        f"{version['version']} has no official nupkg metadata for {lib}"
                    )

                abi_meta = data["abis"][abi]
                include.append(
                    {
                        "version": version["version"],
                        "abi": abi,
                        "lib": lib,
                        "package_id": f"SQLitePCLRaw.lib.{lib}",
                        "native_file": f"lib{lib}.so",
                        "image": abi_meta["image"],
                        "feed_name": abi_meta["feed_name"],
                        "feed_url": abi_meta["feed_url"],
                        "api_key_secret": abi_meta["api_key_secret"],
                    }
                )

    if not include:
        raise SystemExit("the selected inputs produced an empty native-library matrix")

    json.dump({"include": include}, sys.stdout, separators=(",", ":"))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
