#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 4 ]; then
    echo "usage: $0 <package-version> <abi> <repacked-nupkg> <workdir>" >&2
    exit 2
fi

VERSION="$1"
ABI="$2"
NUPKG="$3"
WORK="$4"

DIR="$WORK/restore-$ABI"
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
      <package pattern="SQLitePCLRaw.lib.e_sqlite3" />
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
    <PackageReference Include="SQLitePCLRaw.bundle_e_sqlite3" Version="$VERSION" />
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

(
    cd "$DIR/app"
    echo "dotnet SDK for restore: $(dotnet --version)"
    dotnet restore app.csproj \
        -r linux-loongarch64 \
        --configfile "$DIR/nuget.config" \
        --no-cache
)

python3 - "$DIR/app/obj/project.assets.json" "$VERSION" <<'PY'
import json
import sys

assets = json.load(open(sys.argv[1]))
version = sys.argv[2]
expected = f"sqlitepclraw.lib.e_sqlite3/{version}".lower()

resolved = None
found = False

for target, libraries in assets.get("targets", {}).items():
    if "linux-loongarch64" not in target.lower():
        continue

    for key, library in libraries.items():
        if key.lower() == expected:
            resolved = key
            candidates = {}
            candidates.update(library.get("native", {}))
            candidates.update(library.get("runtimeTargets", {}))
            for path in candidates:
                if path.lower() == "runtimes/linux-loongarch64/native/libe_sqlite3.so":
                    found = True

print(f"resolved package: {resolved}")
print(f"loongarch native asset selected: {found}")

if resolved is None:
    raise SystemExit("repacked SQLitePCLRaw.lib.e_sqlite3 was not resolved")
if not found:
    raise SystemExit("runtimes/linux-loongarch64/native/libe_sqlite3.so was not selected")
PY

EXTRACTED="$NUGET_PACKAGES/sqlitepclraw.lib.e_sqlite3/$VERSION/runtimes/linux-loongarch64/native/libe_sqlite3.so"
[ -f "$EXTRACTED" ] || {
    echo "ERROR: extracted LoongArch .so not found at $EXTRACTED" >&2
    exit 1
}

expected_hash="$(sha256sum "$WORK/libe_sqlite3.so" | cut -d' ' -f1)"
actual_hash="$(sha256sum "$EXTRACTED" | cut -d' ' -f1)"
[ "$expected_hash" = "$actual_hash" ] || {
    echo "ERROR: restored .so hash mismatch" >&2
    echo "  built:    $expected_hash" >&2
    echo "  restored: $actual_hash" >&2
    exit 1
}

echo "restore verification passed for $VERSION / $ABI"
