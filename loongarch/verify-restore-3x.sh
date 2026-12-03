#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 4 ] || [ "$#" -gt 6 ]; then
    echo "usage: $0 <sqlite-version> <abi> <repacked-nupkg> <workdir> [bundle-version] [rid]" >&2
    exit 2
fi

VERSION="$1"
ABI="$2"
NUPKG="$3"
WORK="$4"
BUNDLE_VERSION="${5:-3.0.5}"
RID="${6:-linux-loongarch64}"

DIR="$WORK/restore-3x-$ABI-$RID"
rm -rf "$DIR"
mkdir -p "$DIR/feed" "$DIR/app"
cp "$NUPKG" "$DIR/feed/"

cat > "$DIR/nuget.config" <<EOF
<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <packageSources>
    <clear />
    <add key="local" value="$DIR/feed" />
    <add key="nuget.org" value="https://api.nuget.org/v3/index.json" />
  </packageSources>
  <packageSourceMapping>
    <packageSource key="local">
      <package pattern="SQLite" />
    </packageSource>
    <packageSource key="nuget.org">
      <package pattern="*" />
    </packageSource>
  </packageSourceMapping>
</configuration>
EOF

cat > "$DIR/app/app.csproj" <<EOF
<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="SQLitePCLRaw.bundle_e_sqlite3" Version="$BUNDLE_VERSION" />
  </ItemGroup>
</Project>
EOF

# GitHub runners have several SDKs side by side. Pin the SDK used by this
# sample project so a newer SDK does not try to resolve LoongArch runtime
# packs that do not exist on nuget.org.
cat > "$DIR/app/global.json" <<'EOF'
{
  "sdk": {
    "version": "8.0.404",
    "rollForward": "latestPatch"
  }
}
EOF

export NUGET_PACKAGES="$DIR/packages"
rm -rf "$NUGET_PACKAGES"

RESTORE_ARGS=()
if [ "$RID" = "linux-musl-loongarch64" ]; then
    # .NET 8 does not bundle this RID; add it to the SDK's RID graph.
    SDK_VERSION="$(cd "$DIR/app" && dotnet --version)"
    SDK_ROOT="$(dotnet --list-sdks \
        | awk -v v="$SDK_VERSION" '$1 == v { gsub(/[][]/, "", $2); print $2; exit }')"
    SDK_DIR="$SDK_ROOT/$SDK_VERSION"
    if [ -z "$SDK_ROOT" ] || [ ! -f "$SDK_DIR/PortableRuntimeIdentifierGraph.json" ]; then
        echo "ERROR: could not find PortableRuntimeIdentifierGraph.json for SDK $SDK_VERSION" >&2
        exit 1
    fi

    python3 - "$SDK_DIR/PortableRuntimeIdentifierGraph.json" "$DIR/rid-graph.json" <<'PY'
import json
import sys

src, dst = sys.argv[1:3]
data = json.load(open(src))
data["runtimes"]["linux-musl-loongarch64"] = {
    "#import": ["linux-musl", "linux-loongarch64"]
}
with open(dst, "w") as handle:
    json.dump(data, handle)
PY

    RESTORE_ARGS=(
        "-p:RuntimeIdentifierGraphPath=$DIR/rid-graph.json"
        "-p:SelfContained=false"
        "-p:UseAppHost=false"
    )
fi

(
    cd "$DIR/app"
    echo "dotnet SDK for restore: $(dotnet --version)"
    dotnet restore app.csproj \
        -r "$RID" \
        --configfile "$DIR/nuget.config" \
        --no-cache \
        "${RESTORE_ARGS[@]}"
)

python3 - "$DIR/app/obj/project.assets.json" "$VERSION" "$BUNDLE_VERSION" "$RID" <<'PY'
import json
import sys

assets = json.load(open(sys.argv[1]))
version = sys.argv[2]
bundle_version = sys.argv[3]
rid = sys.argv[4]
expected = f"sqlite/{version}".lower()
expected_bundle = f"sqlitepclraw.bundle_e_sqlite3/{bundle_version}".lower()
native_asset = f"runtimes/{rid}/native/libe_sqlite3.so"

resolved = None
bundle_resolved = None
found = False

for target, libraries in assets.get("targets", {}).items():
    if rid.lower() not in target.lower():
        continue

    for key, library in libraries.items():
        lowered = key.lower()
        if lowered == expected:
            resolved = key
            candidates = {}
            candidates.update(library.get("native", {}))
            candidates.update(library.get("runtimeTargets", {}))
            for path in candidates:
                if path.lower() == native_asset.lower():
                    found = True
        if lowered == expected_bundle:
            bundle_resolved = key

print(f"resolved bundle: {bundle_resolved}")
print(f"resolved native package: {resolved}")
print(f"native asset selected: {native_asset} -> {found}")

if bundle_resolved is None:
    raise SystemExit(
        f"SQLitePCLRaw.bundle_e_sqlite3/{bundle_version} was not resolved"
    )
if resolved is None:
    raise SystemExit(f"repacked SQLite/{version} was not resolved")
if not found:
    raise SystemExit(f"{native_asset} was not selected")
PY

EXTRACTED="$NUGET_PACKAGES/sqlite/$VERSION/runtimes/$RID/native/libe_sqlite3.so"
[ -f "$EXTRACTED" ] || {
    echo "ERROR: extracted LoongArch .so not found at $EXTRACTED" >&2
    exit 1
}

if [ "$RID" = "linux-musl-loongarch64" ]; then
    BUILT_SO="$WORK/musl/libe_sqlite3.so"
else
    BUILT_SO="$WORK/libe_sqlite3.so"
fi

expected_hash="$(sha256sum "$BUILT_SO" | cut -d' ' -f1)"
actual_hash="$(sha256sum "$EXTRACTED" | cut -d' ' -f1)"
[ "$expected_hash" = "$actual_hash" ] || {
    echo "ERROR: restored .so hash mismatch" >&2
    echo "  built:    $expected_hash" >&2
    echo "  restored: $actual_hash" >&2
    exit 1
}

echo "restore verification passed for SQLite $VERSION / $ABI / $RID (bundle $BUNDLE_VERSION)"
