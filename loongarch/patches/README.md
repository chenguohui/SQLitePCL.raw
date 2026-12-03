# LoongArch patches

- `cb-loongarch64.patch`: adds the `loongarch64` target to `ericsink/cb`
  (`bld/cb.cs` and `bld/setup_linux.sh`). The full workflow applies this
  patch before generating the build scripts, then replaces the compiler with
  the clang cross wrapper from `loongarch/build-cb-lib.sh`.
- `sqlitepclraw-2.1.x-loongarch64.patch`: the historical patch used to build
  the full 2.1.x package set on x64 (adds `loongarch64` to the lib nuspecs,
  strips the bundle target frameworks to `netstandard2.0`, and skips the
  mobile lib packs). It is kept for reference; the current release pipeline
  repacks the native packages and mirrors the managed packages instead.
