# LoongArch builds for SQLitePCLRaw (2.1.x and 3.x)

This directory contains the tooling used to republish the official
`SQLitePCLRaw.lib.e_sqlite3` (2.1.x) and `SQLite` (3.x) NuGet packages with a
LoongArch64 native library added.

The approach intentionally mirrors the packages that already exist on the
Loongnix feeds:

1. download the signed official package from nuget.org and verify its SHA256;
2. cross-compile `libe_sqlite3.so` for one LoongArch ABI on an x86_64 runner;
3. add `runtimes/linux-loongarch64/native/libe_sqlite3.so`;
4. append a LoongArch `<Content>` item to the `net461` targets;
5. repack with the same id/version, regenerating the NuGet OPC metadata and
   dropping the now-invalid upstream signature;
6. verify that every other file in the package is byte-identical to upstream;
7. publish to the ABI-specific private feed.

Nothing in the original 2.1.x build scripts (`build/`, `gen_lib_nuspecs/`,
`version_stamp/`) is modified.

## ABI and feed mapping

| ABI | Description | Image | Feed | Secret |
|---|---|---|---|---|
| `abi1` | old world ABI 1.0, Loongnix 8, glibc 2.28 | `...cross-loongarch64-lns8` | `https://nuget.loongnix.cn/v3/index.json` | `LOONGSON_API_KEY_NUGET` |
| `abi2` | new world ABI 2.0, Loongnix 23, glibc 2.38 | `...cross-loongarch64-lns23` | `https://lnuget.loongnix.cn/v3/index.json` | `LOONGSON_API_KEY_LNUGET` |

The images provide an x86_64 `clang`/`ld.lld` plus a LoongArch sysroot in
`/crossrootfs/loongarch64` (`ROOTFS_DIR`). They do not run a LoongArch GCC on
the host; the compilation command is:

```sh
clang --target=loongarch64-linux-gnu --sysroot="$ROOTFS_DIR" \
  -shared -fPIC -O -fuse-ld=lld ...
```

## Version matrix

| Package | SQLite | Notes |
|---|---|---|
| 2.1.9 | 3.46.0 | no net9.0 targets in the upstream package |
| 2.1.10 | 3.46.1 | |
| 2.1.11 | 3.49.1 | ABI2 already exists on lnuget; the existing package is kept (the feed only unlists on DELETE and does not free the version) |
| 2.1.12 | 3.53.3 | same native binaries as 2.1.13 |
| 2.1.13 | 3.53.3 | |
| 2.1.14 | 3.54.0 | |

> Note: lnuget does not support replacing a published version. Its `DELETE`
> endpoint only unlists the package; the version stays occupied and a
> same-version `PUT` still returns 409. The existing 2.1.11 ABI2 package is
> therefore kept as-is. Replacing it requires a hard delete by the feed
> administrator.

`versions.json` is the single source of truth for 2.x; `versions-3x.json`
plays the same role for 3.x. `amalgamation_sha256` must be pinned before
publishing; `fetch-verify.sh` refuses to continue when a required hash is
empty.

## Workflow

`.github/workflows/loongarch.yml` is manual (`workflow_dispatch`). Inputs:

- `versions`: comma-separated versions; empty means all in `versions.json`.
- `abi`: `both`, `abi1`, or `abi2`.
- `publish`: push the native packages to the feeds.
- `mirror`: mirror the official managed packages to the feeds.

The matrix is one job per `(version, abi, lib)`:

- `lib=e_sqlite3`: download the official nupkg and the sqlite.org
  amalgamation, cross-compile with `build-so.sh`, verify with `verify-so.sh`,
  run the NuGet asset-selection test and (ABI2) the qemu smoke test.
- `lib=e_sqlcipher` / `lib=e_sqlite3mc`: download the official nupkg, the cb
  sources at the pinned commit, and libtomcrypt (SQLCipher), cross-compile
  with `build-cb-lib.sh`, and verify with `verify-cb-lib.sh`.
- Both paths then repack the official nupkg with the LoongArch `.so` and
  upload the package plus a provenance JSON.

The `publish` job pushes each artifact with `--skip-duplicate`. Packages that
already exist are skipped. `lnuget`'s `DELETE` only unlists a package and
does not free the version, so same-version replacement is not supported. The
`mirror` job copies the official managed packages for the selected versions;
packages already on the feed are skipped.

### Adding a new version

The helper script generates the entry automatically:

```bash
# dry run: download the official package and print the JSON entry
./loongarch/add_version.py 2.1.15

# append the generated entry to versions.json
./loongarch/add_version.py 2.1.15 --apply

# quick draft without downloading the sqlite.org zip
./loongarch/add_version.py 2.1.15 --skip-amalgamation
```

The script:

- downloads `SQLitePCLRaw.lib.e_sqlite3` for the requested version and
  computes its SHA256;
- reads the SQLite version and source id from the official linux-x64 `.so`;
- derives the sqlite.org amalgamation URL from the SQLite version and the
  source-id date, downloads it, and computes its SHA256;
- checks the nuget.org flat-container index for each managed package and
  includes only the packages that exist for that version;
- detects whether `lib.e_sqlcipher` / `lib.e_sqlite3mc` are published for the
  version (2.1.12+ normally are not) and fills `native_nupkgs` plus the known
  cb pins when applicable;
- fills `tag` / `commit` only when the upstream `v<version>` tag exists.

Use `--work <dir>` to keep the downloaded nupkg/zip files. With
`--skip-amalgamation`, `amalgamation_sha256` is left empty and must be filled
before running the workflow; `fetch-verify.sh` refuses to continue with an
empty hash. If the upstream tag is missing, `tag`/`commit` are left empty and
the workflow skips the tag check; create a tag manually if you want that
provenance check.

Review the generated entry (and `git diff`) before committing.

### Adding a new version

To add a future release (for example 2.1.15), add one entry to
`versions.json`:

- `version`: the SQLitePCLRaw package version;
- `sqlite`: the SQLite version embedded in the official package;
- `amalgamation_url` / `amalgamation_sha256`: the matching sqlite.org zip;
- `official_nupkg_url` / `official_nupkg_sha256`: the nuget.org package;
- `tag` / `commit`: the upstream tag and commit for provenance;
- `native_libs`: `["e_sqlite3"]` for 2.1.12+ (upstream only publishes the
  e_sqlite3 set); add `e_sqlcipher`/`e_sqlite3mc` only when their official
  nupkgs exist and `native_nupkgs` pins them;
- `managed_packages`: the official managed package IDs that exist for that
  version (check the flat-container index on nuget.org).

For 2.1.15 the expected managed set is the same as 2.1.14 (`core`, `ugly`,
`provider.e_sqlite3`, `provider.dynamic_cdecl`, `provider.dynamic_stdcall`,
`provider.internal`, `provider.sqlite3`, `bundle_e_sqlite3`), unless upstream
changes it. Then dispatch:

```bash
gh workflow run loongarch.yml \
  --repo chenguohui/SQLitePCL.raw --ref loongarch-ci \
  -f versions=2.1.15 -f abi=both -f publish=true -f mirror=true
```

The matrix generator rejects versions that are not present in
`versions.json`, so the pinned hashes are always used. Verify the feed URLs
and run a `dotnet restore -r linux-loongarch64` check afterwards.

## Local validation

The same scripts run outside GitHub Actions. Example:

```sh
./loongarch/fetch-verify.sh 2.1.14 abi1 /tmp/work
docker pull ghcr.io/chenguohui/dotnet-buildtools-prereqs-docker:azurelinux-3.0-llvm-22.1.8-cross-loongarch64-lns8
docker run --rm -v "$PWD:/work" -w /work \
  ghcr.io/chenguohui/dotnet-buildtools-prereqs-docker:azurelinux-3.0-llvm-22.1.8-cross-loongarch64-lns8 \
  loongarch/build-so.sh 2.1.14 abi1 /tmp/work
dotnet run --project loongarch/repack -- pack --official /tmp/work/official.nupkg \
  --so /tmp/work/libe_sqlite3.so --out /tmp/work/out
dotnet run --project loongarch/repack -- verify --official /tmp/work/official.nupkg \
  --repacked /tmp/work/out/SQLitePCLRaw.lib.e_sqlite3.2.1.14.nupkg \
  --so /tmp/work/libe_sqlite3.so
```

## Consumer configuration

Because the repacked package keeps the upstream id and version, NuGet's
"lowest applicable version" rule may still select the official nuget.org
package when both feeds are configured. Consumers that need LoongArch must use
package source mapping, for example:

```xml
<packageSourceMapping>
  <packageSource key="loongnix">
    <package pattern="SQLitePCLRaw.lib.e_sqlite3" />
    <package pattern="SQLite" />
  </packageSource>
  <packageSource key="nuget.org">
    <package pattern="*" />
  </packageSource>
</packageSourceMapping>
```

or configure only the private feed for those package ids. For 3.x, the
`SQLite` mapping is mandatory: without it NuGet may resolve the official
`SQLite 3.53.4` (no LoongArch asset) because the bundle only requires
`SQLite >= 3.53.4`.

## Validation limits

- ABI2 (`0x43`, new world) can be executed under `qemu-loongarch64` 8.x.
- ABI1 (`0x3`, old world) cannot run under qemu 8.x because the old world uses
  a different syscall ABI. CI performs structural checks (ELF flags, glibc
  symbols, source id); a final functional smoke test needs a real Loongnix 8
  machine or a qemu build with old-world syscall support.

## Provenance

Each build writes a JSON manifest with the official nupkg SHA256, SQLite
source id, amalgamation SHA256, image reference, tag/commit, ABI, `.so` SHA256
and output nupkg SHA256. Keep these manifests with the release records.

## Full 2.1.x release

`loongarch.yml` handles the whole 2.1.x set:

- **2.1.9-2.1.11**: the 19 managed packages are mirrored unchanged from
  nuget.org, and the three native packages are produced here. `lib.e_sqlite3`
  is already published; the workflow builds `lib.e_sqlcipher` and
  `lib.e_sqlite3mc` with the cb patch plus libtomcrypt/SQLite3MC and repacks
  the official nupkgs.
- **2.1.12-2.1.14**: upstream does not publish `lib.e_sqlcipher` or
  `lib.e_sqlite3mc`, so only the e_sqlite3 package set exists. The workflow
  mirrors the managed subset and reuses the published `lib.e_sqlite3`.
- `SQLitePCLRaw.lib.sqlite3mc` does not exist; `libsqlite3mc.so` is not a
  package.

The managed packages are mirrored, not rebuilt: they are architecture
independent and the official packages carry the full TFM assets. Building
them from source with the full mobile TFM set needs macOS/Xcode and Android
tooling and is outside the minimum LoongArch release.

Workflow inputs:

- `versions`: native-library versions (default `2.1.9,2.1.10,2.1.11`).
- `abi`: `both`, `abi1`, or `abi2`.
- `publish`: push the native packages.
- `mirror`: mirror the official managed packages for 2.1.9-2.1.14.

### 2.x musl support (ABI2)

For `SQLitePCLRaw.lib.e_sqlite3` 2.1.9–2.1.14, the ABI2 package also gets
`runtimes/linux-musl-loongarch64/native/libe_sqlite3.so`, built with the
`...cross-loongarch64-musl` image (new-world ABI, target
`loongarch64-linux-musl`, NEEDED `libc.musl-loongarch64.so.1`). ABI1 remains
glibc-only; `lib.e_sqlcipher` / `lib.e_sqlite3mc` remain glibc-only.

The 2.x musl asset uses the existing 2.x build flags, matching the 2.x glibc
LoongArch asset (it does not add the 3.x SESSION/PREUPDATE_HOOK/GEOPOLY/
SYSTEM_MALLOC flags). .NET 8 does not recognize `linux-musl-loongarch64` in
its RID graph; the restore check adds the RID on the fly, and .NET 10+
supports it natively.

**Important:** the 2.1.9–2.1.14 ABI2 packages were published to lnuget before
musl support. lnuget cannot replace a published version, so a feed admin must
hard-delete the existing ABI2 packages before republishing them with musl.
The publish job now refuses to silently skip an existing package that lacks
the musl asset; it fails with a hard-delete message.

## 3.x: the SQLite package

SQLitePCLRaw 3.x moved the native carrier from `SQLitePCLRaw.lib.e_sqlite3`
to the `SQLite` package. `SQLitePCLRaw.bundle_e_sqlite3` 3.0.5 depends on
`SQLite >= 3.53.4`; the managed packages (`core`, `provider`, `config`,
`bundle`) are versioned 3.0.x while the native package version tracks the
SQLite release.

The 3.x pipeline is separate from the 2.x one:

| File | Purpose |
|---|---|
| `versions-3x.json` | pinned `SQLite` package/amalgamation versions and 3.x flags |
| `gen_matrix_3x.py` | matrix for `loongarch-3x.yml` |
| `add_version_3x.py` | generate and pin a new `SQLite` version entry |
| `verify-restore-3x.sh` | restore `bundle_e_sqlite3 3.0.5` against the repacked `SQLite` package |
| `.github/workflows/loongarch-3x.yml` | manual 3.x workflow |

The 3.x native build adds the feature flags used by the official ELF
(`SQLITE_ENABLE_SESSION`, `SQLITE_ENABLE_PREUPDATE_HOOK`,
`SQLITE_ENABLE_GEOPOLY`, `SQLITE_SYSTEM_MALLOC`, `SQLITE_ENABLE_FTS3`) and
checks the corresponding symbols/compile options in `verify-so.sh`. Those
checks are driven by `EXPECT_SYMBOLS` / `EXPECT_COMPILE_OPTIONS` from
`build.env`, so 2.x builds are unchanged.

For ABI2 the package also gets
`runtimes/linux-musl-loongarch64/native/libe_sqlite3.so`, built with the
`...cross-loongarch64-musl` image (new-world ABI, target
`loongarch64-linux-musl`, NEEDED `libc.musl-loongarch64.so.1`). ABI1 remains
glibc-only. .NET 10+ recognizes the `linux-musl-loongarch64` RID natively;
the .NET 8 restore check adds the RID to the SDK's RID graph on the fly.

Version matrix:

| `SQLite` | official nupkg SHA256 | amalgamation SHA256 |
|---|---|---|
| 3.53.4 | `5641eb58e88429fd73d09fc294bdaa610a6e99099f4141de912a5e4aa6d773ca` | `1e71ddf93849c6a6ecf58b827c0692073d2dd7ee40196158068f7b29f422e87d` |
| 3.54.0 | `80174c2032176d7f7fc0885718682e77542439de1bf25baab368b45eeb0a4115` | `68e913b0fe8ec6b4e5f391c594a28872884e80d6cd042a1e50c957be46b5aa4d` |
| 3.54.1 | `a08ea100e02c7bc6a502905f0dc7630a6af8ce68df5c96d92032e9efb0ec5244` | `0a9c8e34352dad46006aa82836d5383bff9dc6bc9ce5a60553c05aa30e6ad1f9` |

Workflow inputs (`loongarch-3x.yml`):

- `sqlite_versions`: comma-separated `SQLite` versions; empty = all in
  `versions-3x.json`.
- `abi`: `both`, `abi1`, or `abi2`.
- `publish`: push the repacked `SQLite` packages (default `false`).
- `mirror`: mirror the official `SQLitePCLRaw` 3.0.5 managed packages
  (default `false`; the official `SQLite` package is never mirrored).

Each `native` job runs `verify-report-3x.py` and writes a markdown verification
table to `$GITHUB_STEP_SUMMARY` and `out/verification.md`; the `report` job
combines the six reports into one summary. The table covers the pinned hashes,
source id, ELF flags, GLIBC baseline, symbols, compile options, package
contents, restore selection, and (ABI2) the qemu smoke test.

Local dry run:

```sh
VERSIONS_FILE=loongarch/versions-3x.json \
  ./loongarch/fetch-verify.sh 3.54.1 abi2 /tmp/work-3x
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD:/work" -v /tmp:/artifacts -w /work \
  ghcr.io/chenguohui/dotnet-buildtools-prereqs-docker:azurelinux-3.0-llvm-20.1.8-cross-loongarch64-lns23 \
  bash loongarch/build-so.sh 3.54.1 abi2 /artifacts/work-3x
./loongarch/verify-so.sh /tmp/work-3x/libe_sqlite3.so 3.54.1 abi2 /tmp/work-3x
dotnet run --project loongarch/repack -- pack \
  --official /tmp/work-3x/official.nupkg --so /tmp/work-3x/libe_sqlite3.so \
  --native-file libe_sqlite3.so --skip-targets \
  --out /tmp/work-3x/out --work /tmp/work-3x/repack-work
```

Consumers must use package source mapping for `SQLite`; see the consumer
configuration below. Do not mirror the official `SQLite` package to the
private feeds — it has no LoongArch asset, and `lnuget` cannot replace a
published version.
