# LoongArch builds for SQLitePCLRaw.lib.e_sqlite3 (2.1.x)

This directory contains the tooling used to republish the official
`SQLitePCLRaw.lib.e_sqlite3` NuGet packages with a LoongArch64 native library
added.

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

`versions.json` is the single source of truth. `amalgamation_sha256` must be
pinned before publishing; `fetch-verify.sh` refuses to continue when a required
hash is empty.

## Workflow

`.github/workflows/loongarch.yml` is manual (`workflow_dispatch`). Inputs:

- `versions`: comma-separated versions; empty means all.
- `abi`: `both`, `abi1`, or `abi2`.
- `publish`: whether to push to the feeds (first run is allowed to publish).

The matrix is one job per `(version, abi)`:

1. download and verify the official nupkg and the SQLite amalgamation;
2. pull the image and cross-compile the `.so`;
3. assert ELF flags, glibc baseline, SQLite version/source id, stubs, `NEEDED`;
4. repack and verify the package;
5. restore a sample project with `-r linux-loongarch64` and check asset
   selection;
6. (ABI2) run a qemu functional smoke test;
7. upload the nupkg and a provenance JSON.

The `publish` job downloads the artifacts and pushes each ABI to its feed.
`2.1.11` on `abi2` already exists. lnuget rejects a same-version `PUT` with
409; its `DELETE` only unlists the package and does not free the version, so
the workflow keeps the existing package and uses `--skip-duplicate`. The
delete/re-push path remains available for feeds that implement a hard delete
via `overwrite_abi2`.

### Building a single version

The `versions` input narrows the matrix, for example `versions=2.1.14` or
`versions=2.1.13,2.1.14`. To add a future release (for example 2.1.15), add
one entry to `versions.json` first:

- `version`: the SQLitePCLRaw package version;
- `sqlite`: the SQLite version embedded in the official package;
- `amalgamation_url` / `amalgamation_sha256`: the matching sqlite.org zip;
- `official_nupkg_url` / `official_nupkg_sha256`: the nuget.org package;
- `tag` / `commit`: the upstream tag and commit for provenance;
- `overwrite_abi2`: only for feeds that support a hard `DELETE`. lnuget's
  `DELETE` only unlists; the version remains occupied and a re-push still
  returns 409. Do not set this for lnuget.

Then dispatch the workflow with `versions=2.1.15`. The matrix generator rejects
versions that are not present in `versions.json`, so the pinned hashes are
always used.

## Local validation

The same scripts run outside GitHub Actions. Example:

```sh
./loongarch/fetch-verify.sh 2.1.14 abi1 /tmp/work
docker pull ghcr.io/chenguohui/dotnet-buildtools-prereqs-docker:azurelinux-3.0-net10.0-cross-loongarch64-lns8
docker run --rm -v "$PWD:/work" -w /work \
  ghcr.io/chenguohui/dotnet-buildtools-prereqs-docker:azurelinux-3.0-net10.0-cross-loongarch64-lns8 \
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
  </packageSource>
  <packageSource key="nuget.org">
    <package pattern="*" />
  </packageSource>
</packageSourceMapping>
```

or configure only the private feed for that package id.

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

`loongarch-full.yml` fills the rest of the 2.1.x set:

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
