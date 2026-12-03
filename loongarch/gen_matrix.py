#!/usr/bin/env python3
"""Generate the GitHub Actions build matrix from versions.json."""

import json
import os
import sys


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data = json.load(open(os.path.join(root, "loongarch", "versions.json")))

    selected_versions = {
        v.strip() for v in os.environ.get("INPUT_VERSIONS", "").split(",") if v.strip()
    }
    selected_abi = os.environ.get("INPUT_ABI", "both").strip().lower()
    rebuild_existing = os.environ.get("INPUT_REBUILD_EXISTING", "true").strip().lower() in {
        "1",
        "true",
        "yes",
    }

    if selected_abi not in {"both", "abi1", "abi2"}:
        raise SystemExit(f"invalid abi input: {selected_abi}")

    abis = ["abi1", "abi2"] if selected_abi == "both" else [selected_abi]

    include = []
    for version in data["versions"]:
        if selected_versions and version["version"] not in selected_versions:
            continue

        for abi in abis:
            # The ABI2 2.1.11 package already exists on lnuget. Build it for
            # artifact comparison, but never publish it.
            if abi == "abi2" and version["version"] == "2.1.11" and not rebuild_existing:
                continue

            publish = True
            if abi == "abi2" and not version.get("publish_abi2", True):
                publish = False

            include.append(
                {
                    "version": version["version"],
                    "abi": abi,
                    "publish": publish,
                    "sqlite": version["sqlite"],
                    "so_key": version.get("so_key", version["sqlite"]),
                    "tag": version.get("tag", ""),
                    "commit": version.get("commit", ""),
                }
            )

    if not include:
        raise SystemExit("the selected inputs produced an empty matrix")

    json.dump({"include": include}, sys.stdout, separators=(",", ":"))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
