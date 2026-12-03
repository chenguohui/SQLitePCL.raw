#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 3 ]; then
    echo "usage: $0 <package-version> <abi1|abi2> <workdir>" >&2
    exit 2
fi

VERSION="$1"
ABI="$2"
WORK="$3"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSIONS_FILE="${VERSIONS_FILE:-loongarch/versions.json}"
case "$VERSIONS_FILE" in
    /*) JSON="$VERSIONS_FILE" ;;
    *) JSON="$ROOT/$VERSIONS_FILE" ;;
esac

eval "$(python3 - "$JSON" "$VERSION" "$ABI" <<'PY'
import json
import shlex
import sys

path, version, abi = sys.argv[1:4]
data = json.load(open(path))

try:
    v = next(x for x in data["versions"] if x["version"] == version)
except StopIteration:
    raise SystemExit(f"unknown version: {version}")

if abi not in data["abis"]:
    raise SystemExit(f"unknown abi: {abi}")

a = data["abis"][abi]
values = {
    "PKG_ID": data["package_id"],
    "SQLITE_VERSION": v["sqlite"],
    "AMALGAMATION_URL": v["amalgamation_url"],
    "AMALGAMATION_SHA256": v["amalgamation_sha256"],
    "OFFICIAL_URL": v["official_nupkg_url"],
    "OFFICIAL_SHA256": v["official_nupkg_sha256"],
    "IMAGE": a["image"],
    "EXPECTED_FLAGS": a["expected_flags"],
    "MAX_GLIBC": a["max_glibc"],
    "FEED_NAME": a["feed_name"],
    "FEED_URL": a["feed_url"],
    "API_KEY_SECRET": a["api_key_secret"],
    "TAG": v.get("tag", ""),
    "COMMIT": v.get("commit", ""),
    "PUBLISH_ABI2": str(v.get("publish_abi2", True)).lower(),
    "BUNDLE_VERSION": str(data.get("bundle_version", "")),
    "EXTRA_DEFINES": " ".join(v.get("extra_defines", data.get("extra_defines", []))),
    "EXPECT_SYMBOLS": " ".join(v.get("expect_symbols", data.get("expect_symbols", []))),
    "EXPECT_COMPILE_OPTIONS": " ".join(v.get("expect_compile_options", data.get("expect_compile_options", []))),
    "SKIP_TARGETS": str(v.get("skip_targets", data.get("skip_targets", False))).lower(),
}

for key, value in values.items():
    print(f"{key}={shlex.quote(str(value))}")
PY
)"

if [ -z "${AMALGAMATION_SHA256:-}" ]; then
    echo "ERROR: versions.json has no amalgamation_sha256 for $VERSION" >&2
    echo "       download $AMALGAMATION_URL, verify the source, and pin its SHA256." >&2
    exit 1
fi

mkdir -p "$WORK"
WORK="$(cd "$WORK" && pwd)"

download() {
    local url="$1"
    local output="$2"
    local expected="$3"

    if [ -f "$output" ]; then
        local actual
        actual="$(sha256sum "$output" | cut -d' ' -f1)"
        if [ "$actual" = "$expected" ]; then
            return 0
        fi
        rm -f "$output"
    fi

    echo "downloading $url"
    curl -fL --retry 5 --retry-all-errors --retry-delay 2 \
        --connect-timeout 30 --max-time 900 \
        -o "$output" "$url"

    local actual
    actual="$(sha256sum "$output" | cut -d' ' -f1)"
    if [ "$actual" != "$expected" ]; then
        echo "ERROR: sha256 mismatch for $output" >&2
        echo "  expected: $expected" >&2
        echo "  actual:   $actual" >&2
        exit 1
    fi
}

download "$OFFICIAL_URL" "$WORK/official.nupkg" "$OFFICIAL_SHA256"
download "$AMALGAMATION_URL" "$WORK/amalgamation.zip" "$AMALGAMATION_SHA256"

rm -rf "$WORK/sqlite-src"
mkdir -p "$WORK/sqlite-src"
unzip -q -o "$WORK/amalgamation.zip" -d "$WORK/sqlite-src"

SQLITE3_C="$(find "$WORK/sqlite-src" -name sqlite3.c -type f -print -quit)"
if [ -z "$SQLITE3_C" ]; then
    echo "ERROR: sqlite3.c not found in $AMALGAMATION_URL" >&2
    exit 1
fi

cp "$ROOT/loongarch/stubs.c" "$WORK/stubs.c"

rm -f "$WORK/official-linux-x64.so"
unzip -p "$WORK/official.nupkg" "runtimes/linux-x64/native/libe_sqlite3.so" \
    > "$WORK/official-linux-x64.so" 2>/dev/null || true
if [ ! -s "$WORK/official-linux-x64.so" ]; then
    rm -f "$WORK/official-linux-x64.so"
fi

{
    printf 'VERSION=%q\n' "$VERSION"
    printf 'ABI=%q\n' "$ABI"
    printf 'LIB=%q\n' "e_sqlite3"
    printf 'NATIVE_FILE=%q\n' "libe_sqlite3.so"
    printf 'SQLITE_VERSION=%q\n' "$SQLITE_VERSION"
    printf 'PKG_ID=%q\n' "$PKG_ID"
    printf 'IMAGE=%q\n' "$IMAGE"
    printf 'EXPECTED_FLAGS=%q\n' "$EXPECTED_FLAGS"
    printf 'MAX_GLIBC=%q\n' "$MAX_GLIBC"
    printf 'FEED_NAME=%q\n' "$FEED_NAME"
    printf 'FEED_URL=%q\n' "$FEED_URL"
    printf 'API_KEY_SECRET=%q\n' "$API_KEY_SECRET"
    printf 'TAG=%q\n' "$TAG"
    printf 'COMMIT=%q\n' "$COMMIT"
    printf 'PUBLISH_ABI2=%q\n' "$PUBLISH_ABI2"
    printf 'BUNDLE_VERSION=%q\n' "$BUNDLE_VERSION"
    printf 'EXTRA_DEFINES=%q\n' "$EXTRA_DEFINES"
    printf 'EXPECT_SYMBOLS=%q\n' "$EXPECT_SYMBOLS"
    printf 'EXPECT_COMPILE_OPTIONS=%q\n' "$EXPECT_COMPILE_OPTIONS"
    printf 'SKIP_TARGETS=%q\n' "$SKIP_TARGETS"
} > "$WORK/build.env"

echo "prepared $VERSION / $ABI"
echo "  official nupkg: $WORK/official.nupkg"
echo "  sqlite source:  $SQLITE3_C"
echo "  sqlite version: $SQLITE_VERSION"
echo "  image:          $IMAGE"
