#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 2 ]; then
    echo "usage: $0 <workdir> <e_sqlcipher|e_sqlite3mc>" >&2
    exit 2
fi

WORK="$1"
LIB="$2"

# shellcheck disable=SC1091
source "$WORK/build.env"

[ "$LIB" = "$LIBRARY" ] || {
    echo "ERROR: workdir is for $LIBRARY, not $LIB" >&2
    exit 1
}

export PATH="$WORK/bin:$PATH"
cd "$WORK/cb/bld"

echo "building $LIB for $VERSION / $ABI"
bash "linux_${LIB}_loongarch64.sh"

cp "bin/${LIB}/linux/loongarch64/lib${LIB}.so" "$WORK/$NATIVE_FILE"

echo "built $WORK/$NATIVE_FILE"
ls -l "$WORK/$NATIVE_FILE"
