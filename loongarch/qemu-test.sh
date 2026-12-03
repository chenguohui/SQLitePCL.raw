#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 1 ]; then
    echo "usage: $0 <workdir>" >&2
    exit 2
fi

WORK="$1"

# shellcheck disable=SC1091
source "$WORK/build.env"

if [ "$ABI" != "abi2" ]; then
    echo "qemu functional test skipped for $ABI (old-world syscall ABI is not supported by qemu 8.x)"
    exit 0
fi

command -v qemu-loongarch64-static >/dev/null 2>&1 \
    || { echo "ERROR: qemu-loongarch64-static not found" >&2; exit 1; }

ROOTFS_DIR="${ROOTFS_DIR:-/crossrootfs/loongarch64}"
TARGET_TRIPLE="${TARGET_TRIPLE:-loongarch64-linux-gnu}"
if [ "$TARGET_TRIPLE" = "loongarch64-linux-musl" ]; then
    TEST_LIBS=(-lm)
else
    TEST_LIBS=(-lm -ldl -lpthread)
fi

cat > /tmp/qemu-sqlite-test.c <<'EOF'
#include <stdio.h>

typedef struct sqlite3 sqlite3;
typedef struct sqlite3_stmt sqlite3_stmt;

extern const char *sqlite3_libversion(void);
extern int sqlite3_open(const char *, sqlite3 **);
extern int sqlite3_exec(sqlite3 *, const char *, int (*)(void *, int, char **, char **), void *, char **);
extern int sqlite3_prepare_v2(sqlite3 *, const char *, int, sqlite3_stmt **, const char **);
extern int sqlite3_step(sqlite3_stmt *);
extern int sqlite3_column_int(sqlite3_stmt *, int);
extern int sqlite3_finalize(sqlite3_stmt *);
extern int sqlite3_close(sqlite3 *);

int main(void)
{
    printf("version=%s\n", sqlite3_libversion());

    sqlite3 *db = 0;
    char *err = 0;
    if (sqlite3_open(":memory:", &db) != 0) {
        printf("open failed\n");
        return 1;
    }

    if (sqlite3_exec(db,
            "create table t(x integer); insert into t values(42);",
            0, 0, &err) != 0) {
        printf("exec failed: %s\n", err ? err : "?");
        return 2;
    }

    sqlite3_stmt *st = 0;
    sqlite3_prepare_v2(db, "select x from t", -1, &st, 0);
    int rc = sqlite3_step(st);
    printf("step=%d value=%d\n", rc, sqlite3_column_int(st, 0));

    sqlite3_finalize(st);
    sqlite3_close(db);
    return 0;
}
EOF

clang --target="$TARGET_TRIPLE" --sysroot="$ROOTFS_DIR" -O \
    /tmp/qemu-sqlite-test.c -o /tmp/qemu-sqlite-test \
    -fuse-ld=lld -L"$WORK" -le_sqlite3 -Wl,-rpath,"$WORK" \
    "${TEST_LIBS[@]}"

output="$(qemu-loongarch64-static -L "$ROOTFS_DIR" /tmp/qemu-sqlite-test)"
printf '%s\n' "$output"

printf '%s\n' "$output" | grep -x "version=$SQLITE_VERSION" > /dev/null \
    || { echo "ERROR: unexpected sqlite version" >&2; exit 1; }
printf '%s\n' "$output" | grep -x "step=100 value=42" > /dev/null \
    || { echo "ERROR: sqlite functional test failed" >&2; exit 1; }

echo "qemu functional test passed"
