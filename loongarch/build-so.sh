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

# shellcheck disable=SC1091
source "$WORK/build.env"

# Optional extra defines for 3.x (space-separated, e.g.
# "-DSQLITE_ENABLE_SESSION -DSQLITE_ENABLE_PREUPDATE_HOOK").
# Empty for 2.x so the existing packages are reproduced unchanged.
# shellcheck disable=SC2206
EXTRA_DEFINES=(${EXTRA_DEFINES:-})

ROOTFS_DIR="${ROOTFS_DIR:-/crossrootfs/loongarch64}"
TARGET_TRIPLE="${TARGET_TRIPLE:-loongarch64-linux-gnu}"
SQLITE3_C="$(find "$WORK/sqlite-src" -name sqlite3.c -type f -print -quit)"

[ -n "$SQLITE3_C" ] || { echo "ERROR: sqlite3.c not found under $WORK/sqlite-src" >&2; exit 1; }
[ -d "$ROOTFS_DIR" ] || { echo "ERROR: sysroot not found: $ROOTFS_DIR" >&2; exit 1; }

echo "building $VERSION / $ABI with $ROOTFS_DIR"
echo "  source: $SQLITE3_C"

clang --target="$TARGET_TRIPLE" --sysroot="$ROOTFS_DIR" \
    -shared -fPIC -O \
    -DSQLITE_ENABLE_COLUMN_METADATA \
    -DSQLITE_ENABLE_FTS3_PARENTHESIS \
    -DSQLITE_ENABLE_FTS4 \
    -DSQLITE_ENABLE_FTS5 \
    -DSQLITE_ENABLE_JSON1 \
    -DSQLITE_ENABLE_MATH_FUNCTIONS \
    -DSQLITE_ENABLE_RTREE \
    -DSQLITE_ENABLE_SNAPSHOT \
    -DSQLITE_DEFAULT_FOREIGN_KEYS=1 \
    -DNDEBUG \
    "${EXTRA_DEFINES[@]}" \
    -DSQLITE_OS_UNIX \
    -fuse-ld=lld \
    -Wl,-soname,libe_sqlite3.so \
    -o "$WORK/libe_sqlite3.so" \
    "$SQLITE3_C" \
    "$WORK/stubs.c"

chmod 0755 "$WORK/libe_sqlite3.so"

"$ROOT/loongarch/verify-so.sh" "$WORK/libe_sqlite3.so" "$VERSION" "$ABI" "$WORK"

echo "built $WORK/libe_sqlite3.so"
