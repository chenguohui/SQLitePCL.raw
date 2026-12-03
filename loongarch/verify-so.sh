#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 4 ]; then
    echo "usage: $0 <libe_sqlite3.so> <package-version> <abi> <workdir>" >&2
    exit 2
fi

SO="$1"
VERSION="$2"
ABI="$3"
WORK="$4"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# shellcheck disable=SC1091
source "$WORK/build.env"

fail() {
    echo "ERROR: $*" >&2
    exit 1
}

[ -f "$SO" ] || fail "missing $SO"

flags="$(LC_ALL=C readelf -h "$SO" | sed -n 's/^ *Flags: *//p' | head -n 1)"
case "$flags" in
    *"$EXPECTED_FLAGS"*) ;;
    *) fail "ELF flags are '$flags', expected $EXPECTED_FLAGS" ;;
esac

max_glibc="$(objdump -T "$SO" | grep -oE 'GLIBC_[0-9.]+' | sed 's/^GLIBC_//' | sort -Vu | tail -n 1 || true)"
if [ -n "$max_glibc" ]; then
    highest="$(printf '%s\n%s\n' "$max_glibc" "$MAX_GLIBC" | sort -V | tail -n 1)"
    [ "$highest" = "$MAX_GLIBC" ] || fail "GLIBC_$max_glibc exceeds the $MAX_GLIBC baseline"
fi

strings -a "$SO" | grep -x "$SQLITE_VERSION" > /dev/null \
    || fail "SQLite version $SQLITE_VERSION not found in $SO"

official_source_id="$(strings -a "$WORK/official-linux-x64.so" 2>/dev/null \
    | grep -E '^20[0-9]{2}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} [0-9a-f]{64}$' \
    | head -n 1 || true)"
our_source_id="$(strings -a "$SO" \
    | grep -E '^20[0-9]{2}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2} [0-9a-f]{64}$' \
    | head -n 1 || true)"
if [ -n "$official_source_id" ]; then
    [ "$official_source_id" = "$our_source_id" ] \
        || fail "SQLITE_SOURCE_ID differs from the official package: '$our_source_id' != '$official_source_id'"
else
    echo "WARNING: official linux-x64 .so unavailable; skipping source-id comparison"
fi

stub_count="$(nm -D --defined-only "$SO" | grep -cE 'sqlite3_(key|rekey)(_v2)?$' || true)"
[ "$stub_count" -eq 4 ] || fail "expected 4 sqlite3_key/rekey stubs, found $stub_count"

unexpected_needed="$(readelf -d "$SO" | grep 'NEEDED' | grep -v 'libc\.so\.6' || true)"
[ -z "$unexpected_needed" ] || fail "unexpected NEEDED entries: $unexpected_needed"

readelf -d "$SO" | grep 'libe_sqlite3\.so' > /dev/null \
    || fail "SONAME libe_sqlite3.so not found"

echo "verified $SO"
echo "  flags:      $flags"
echo "  max glibc:  ${max_glibc:-<none>} (baseline $MAX_GLIBC)"
echo "  sqlite:     $SQLITE_VERSION"
echo "  source id:  ${our_source_id:-<unknown>}"
echo "  stubs:      $stub_count"
