#!/usr/bin/env python3
"""Generate the native and managed-mirror matrices for loongarch-3x.yml."""

import json
import os
import sys


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data = json.load(open(os.path.join(root, "loongarch", "versions-3x.json")))

    selected_versions = {
        v.strip()
        for v in os.environ.get("INPUT_SQLITE_VERSIONS", "").split(",")
        if v.strip()
    }
    known_versions = {v["version"] for v in data["versions"]}
    missing = sorted(selected_versions - known_versions)
    if missing:
        raise SystemExit(
            "versions are not present in versions-3x.json: " + ", ".join(missing)
        )

    selected_abi = os.environ.get("INPUT_ABI", "both").strip().lower()
    if selected_abi not in {"both", "abi1", "abi2"}:
        raise SystemExit(f"invalid abi input: {selected_abi}")

    abis = ["abi1", "abi2"] if selected_abi == "both" else [selected_abi]
    bundle_version = data["bundle_version"]

    mirror = []
    for abi in abis:
        meta = data["abis"][abi]
        mirror.append(
            {
                "abi": abi,
                "managed_version": bundle_version,
                "feed_name": meta["feed_name"],
                "feed_url": meta["feed_url"],
                "api_key_secret": meta["api_key_secret"],
            }
        )

    native = []
    for version in data["versions"]:
        if selected_versions and version["version"] not in selected_versions:
            continue

        extra_defines = " ".join(
            version.get("extra_defines", data.get("extra_defines", []))
        )
        expect_symbols = " ".join(
            version.get("expect_symbols", data.get("expect_symbols", []))
        )
        expect_options = " ".join(
            version.get(
                "expect_compile_options", data.get("expect_compile_options", [])
            )
        )

        for abi in abis:
            meta = data["abis"][abi]
            native.append(
                {
                    "version": version["version"],
                    "abi": abi,
                    "musl": abi == "abi2" and "musl" in data,
                    "package_id": data["package_id"],
                    "native_file": version.get("native_file", "libe_sqlite3.so"),
                    "skip_targets": bool(
                        version.get("skip_targets", data.get("skip_targets", True))
                    ),
                    "bundle_version": bundle_version,
                    "extra_defines": extra_defines,
                    "expect_symbols": expect_symbols,
                    "expect_compile_options": expect_options,
                    "image": meta["image"],
                    "feed_name": meta["feed_name"],
                    "feed_url": meta["feed_url"],
                    "api_key_secret": meta["api_key_secret"],
                }
            )

    if not native:
        raise SystemExit("the selected inputs produced an empty native matrix")

    json.dump({"native": native, "mirror": mirror}, sys.stdout, separators=(",", ":"))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
