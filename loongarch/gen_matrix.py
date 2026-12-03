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

    known_versions = {v["version"] for v in data["versions"]}
    missing_versions = sorted(selected_versions - known_versions)
    if missing_versions:
        raise SystemExit(
            "versions are not present in versions.json: " + ", ".join(missing_versions)
        )

    selected_abi = os.environ.get("INPUT_ABI", "both").strip().lower()

    if selected_abi not in {"both", "abi1", "abi2"}:
        raise SystemExit(f"invalid abi input: {selected_abi}")

    abis = ["abi1", "abi2"] if selected_abi == "both" else [selected_abi]

    include = []
    for version in data["versions"]:
        if selected_versions and version["version"] not in selected_versions:
            continue

        for abi in abis:
            # 2.1.11 ABI2 already exists on lnuget. Rebuild it and push it
            # without --skip-duplicate so the feed replaces the older package.
            overwrite = abi == "abi2" and version.get("overwrite_abi2", False)

            include.append(
                {
                    "version": version["version"],
                    "abi": abi,
                    "publish": True,
                    "overwrite": overwrite,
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
