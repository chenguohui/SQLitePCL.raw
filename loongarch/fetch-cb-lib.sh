#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 4 ]; then
    echo "usage: $0 <package-version> <abi1|abi2> <e_sqlcipher|e_sqlite3mc> <workdir>" >&2
    exit 2
fi

VERSION="$1"
ABI="$2"
LIB="$3"
WORK="$4"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
JSON="$ROOT/loongarch/versions.json"

eval "$(python3 - "$JSON" "$VERSION" "$ABI" "$LIB" <<'PY'
import json
import shlex
import sys

path, version, abi, lib = sys.argv[1:5]
data = json.load(open(path))

try:
    v = next(x for x in data["versions"] if x["version"] == version)
except StopIteration:
    raise SystemExit(f"unknown version: {version}")

if abi not in data["abis"]:
    raise SystemExit(f"unknown abi: {abi}")

if lib not in ("e_sqlcipher", "e_sqlite3mc"):
    raise SystemExit(f"unsupported native lib: {lib}")

if lib not in v.get("native_libs", []):
    raise SystemExit(f"{lib} is not part of version {version}")

lib_meta = v["native_nupkgs"][lib]
a = data["abis"][abi]
package_id = "SQLitePCLRaw.lib." + lib
native_file = "lib" + lib + ".so"

values = {
    "PKG_ID": package_id,
    "NATIVE_FILE": native_file,
    "OFFICIAL_URL": lib_meta["url"],
    "OFFICIAL_SHA256": lib_meta["sha256"],
    "CB_SCRIPTS_COMMIT": v["cb_scripts_commit"],
    "CB_SQLCIPHER_COMMIT": v["cb_sqlcipher_commit"],
    "CB_SQLITE3MC_COMMIT": v["cb_sqlite3mc_commit"],
    "LIBTOMCRYPT_COMMIT": v["libtomcrypt_commit"],
    "IMAGE": a["image"],
    "EXPECTED_FLAGS": a["expected_flags"],
    "MAX_GLIBC": a["max_glibc"],
    "FEED_NAME": a["feed_name"],
    "FEED_URL": a["feed_url"],
    "API_KEY_SECRET": a["api_key_secret"],
}

for key, value in values.items():
    print(f"{key}={shlex.quote(str(value))}")
PY
)"

mkdir -p "$WORK"
WORK="$(cd "$WORK" && pwd)"
mkdir -p "$WORK/cb/bld" "$WORK/cb/sqlcipher" "$WORK/cb/sqlite3mc" "$WORK/cb/stubs" "$WORK/bin"

download_verified() {
    local url="$1"
    local output="$2"
    local expected="$3"

    if [ -f "$output" ]; then
        local actual
        actual="$(sha256sum "$output" | cut -d' ' -f1)"
        [ "$actual" = "$expected" ] && return 0
        rm -f "$output"
    fi

    echo "downloading $url"
    curl -fL --retry 5 --retry-all-errors --retry-delay 2 \
        --connect-timeout 30 --max-time 900 -o "$output" "$url"

    local actual
    actual="$(sha256sum "$output" | cut -d' ' -f1)"
    if [ "$actual" != "$expected" ]; then
        echo "ERROR: sha256 mismatch for $output" >&2
        echo "  expected: $expected" >&2
        echo "  actual:   $actual" >&2
        exit 1
    fi
}

download_raw() {
    local ref="$1"
    local path="$2"
    local output="$3"
    local url

    [ -s "$output" ] && return 0

    for url in \
        "https://raw.githubusercontent.com/ericsink/cb/$ref/$path" \
        "https://ghfast.top/https://raw.githubusercontent.com/ericsink/cb/$ref/$path"
    do
        echo "downloading $url"
        if curl -fL --retry 3 --retry-all-errors --connect-timeout 30 --max-time 900 \
            -o "$output" "$url"; then
            [ -s "$output" ] && return 0
        fi
        rm -f "$output"
    done

    echo "ERROR: could not download cb/$path at $ref" >&2
    exit 1
}

download_tomcrypt() {
    local output="$1"
    local url

    [ -s "$output" ] && return 0

    for url in \
        "https://github.com/libtom/libtomcrypt/archive/$LIBTOMCRYPT_COMMIT.tar.gz" \
        "https://ghfast.top/https://github.com/libtom/libtomcrypt/archive/$LIBTOMCRYPT_COMMIT.tar.gz"
    do
        echo "downloading $url"
        if curl -fL --retry 3 --retry-all-errors --connect-timeout 30 --max-time 900 \
            -o "$output" "$url"; then
            [ -s "$output" ] && return 0
        fi
        rm -f "$output"
    done

    echo "ERROR: could not download libtomcrypt" >&2
    exit 1
}

download_verified "$OFFICIAL_URL" "$WORK/official.nupkg" "$OFFICIAL_SHA256"

download_raw "$CB_SCRIPTS_COMMIT" "bld/cb.cs" "$WORK/cb/bld/cb.cs"
cp "$ROOT/loongarch/cb-gen.csproj" "$WORK/cb/bld/gen.csproj"

if [ "$LIB" = "e_sqlcipher" ]; then
    download_raw "$CB_SQLCIPHER_COMMIT" "sqlcipher/sqlite3.c" "$WORK/cb/sqlcipher/sqlite3.c"
    download_tomcrypt "$WORK/libtomcrypt.tar.gz"
    rm -rf "$WORK/libtomcrypt"
    tar -xzf "$WORK/libtomcrypt.tar.gz" -C "$WORK"
    mv "$WORK"/libtomcrypt-* "$WORK/libtomcrypt"
else
    download_raw "$CB_SQLITE3MC_COMMIT" "sqlite3mc/sqlite3.c" "$WORK/cb/sqlite3mc/sqlite3.c"
fi

# setup_linux.sh is only needed to make the patch apply; the build uses the
# clang wrapper below instead of the compiler installed by this script.
cat > "$WORK/cb/bld/setup_linux.sh" <<'EOF'
#!/bin/sh

sudo dpkg --add-architecture i386
sudo apt-get update
sudo apt-get install linux-libc-dev:i386
sudo apt-get install gcc-multilib

sudo apt-get install gcc-arm-linux-gnueabi
sudo apt-get install gcc-arm-linux-gnueabihf
sudo apt-get install musl-dev musl-tools
sudo apt-get install gcc-aarch64-linux-gnu
sudo apt-get install gcc-mips64el-linux-gnuabi64
sudo apt-get install gcc-s390x-linux-gnu
sudo apt-get install gcc-powerpc64le-linux-gnu
sudo apt-get install gcc-riscv64-linux-gnu

mkdir crosscompilers
cd crosscompilers
wget https://musl.cc/arm-linux-musleabihf-cross.tgz
tar --strip-components=1 -zxf ./arm-linux-musleabihf-cross.tgz
wget https://musl.cc/aarch64-linux-musl-cross.tgz
tar --strip-components=1 -zxf aarch64-linux-musl-cross.tgz
wget https://musl.cc/s390x-linux-musl-cross.tgz
tar --strip-components=1 -zxf s390x-linux-musl-cross.tgz
wget https://musl.cc/riscv64-linux-musl-cross.tgz
tar --strip-components=1 -zxf riscv64-linux-musl-cross.tgz
cd ..

EOF

cp "$ROOT/loongarch/patches/cb-loongarch64.patch" "$WORK/cb/cb-loongarch.patch"
(
    cd "$WORK/cb"
    patch -p1 --forward < cb-loongarch.patch
)

(
    cd "$WORK/cb/bld"
    dotnet run
)

cat > "$WORK/bin/loongarch64-linux-gnu-gcc" <<'EOF'
#!/bin/sh
exec clang --target=loongarch64-linux-gnu \
    --sysroot="${ROOTFS_DIR:-/crossrootfs/loongarch64}" \
    -fuse-ld=lld "$@"
EOF
chmod +x "$WORK/bin/loongarch64-linux-gnu-gcc"

unzip -p "$WORK/official.nupkg" "runtimes/linux-x64/native/$NATIVE_FILE" \
    > "$WORK/official-linux-x64.so"

SQLITE_VERSION="$(strings -a "$WORK/official-linux-x64.so" \
    | grep -E '^3\.[0-9]+\.[0-9]+$' | head -n 1)"
[ -n "$SQLITE_VERSION" ] || {
    echo "ERROR: could not read SQLite version from the official .so" >&2
    exit 1
}

{
    printf 'VERSION=%q\n' "$VERSION"
    printf 'ABI=%q\n' "$ABI"
    printf 'LIBRARY=%q\n' "$LIB"
    printf 'PKG_ID=%q\n' "$PKG_ID"
    printf 'NATIVE_FILE=%q\n' "$NATIVE_FILE"
    printf 'SQLITE_VERSION=%q\n' "$SQLITE_VERSION"
    printf 'IMAGE=%q\n' "$IMAGE"
    printf 'EXPECTED_FLAGS=%q\n' "$EXPECTED_FLAGS"
    printf 'MAX_GLIBC=%q\n' "$MAX_GLIBC"
    printf 'FEED_NAME=%q\n' "$FEED_NAME"
    printf 'FEED_URL=%q\n' "$FEED_URL"
    printf 'API_KEY_SECRET=%q\n' "$API_KEY_SECRET"
} > "$WORK/build.env"

echo "prepared $VERSION / $ABI / $LIB"
echo "  official: $WORK/official.nupkg"
echo "  sqlite:   $SQLITE_VERSION"
echo "  image:    $IMAGE"
