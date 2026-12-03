#!/usr/bin/env python3
"""Write a markdown verification report for one SQLite 3.x build.

The report is written to <workdir>/out/verification.md and appended to
$GITHUB_STEP_SUMMARY when that variable is set. For ABI2 builds the optional
musl library is included with --musl-so.
"""

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GLIBC_ASSET = "runtimes/linux-loongarch64/native/libe_sqlite3.so"
MUSL_ASSET = "runtimes/linux-musl-loongarch64/native/libe_sqlite3.so"
SOURCE_ID_RE = re.compile(
    r"^20\d\d-\d\d-\d\d \d\d:\d\d:\d\d [0-9a-f]{60,64}$"
)


def read_env(path):
    env = {}
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = shlex.split(line)
            if not parts:
                continue
            key, sep, value = parts[0].partition("=")
            if sep:
                env[key] = value
    return env


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_zip_entry(archive, name):
    digest = hashlib.sha256()
    with archive.open(name) as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(*command):
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    return subprocess.run(
        command, capture_output=True, text=True, check=False, env=env
    )


def strings(path):
    return run("strings", "-a", path).stdout.splitlines()


def version_tuple(value):
    return tuple(int(part) for part in re.findall(r"\d+", value))


def ignored(name):
    return (
        name == ".signature.p7s"
        or name == "[Content_Types].xml"
        or name.startswith("_rels/")
        or name.startswith("package/")
        or name.lower().endswith(".nuspec")
    )


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workdir")
    parser.add_argument("nupkg")
    parser.add_argument("--musl-so", default=None)
    parser.add_argument(
        "--versions-file",
        default="loongarch/versions-3x.json",
        help="versions JSON (2.x uses loongarch/versions.json)",
    )
    args = parser.parse_args(argv[1:])

    work = args.workdir
    nupkg = args.nupkg
    musl_so = args.musl_so

    env = read_env(os.path.join(work, "build.env"))
    version = env["VERSION"]
    abi = env["ABI"]
    sqlite_version = env["SQLITE_VERSION"]
    native_file = env.get("NATIVE_FILE", "libe_sqlite3.so")
    so = os.path.join(work, native_file)
    official = os.path.join(work, "official.nupkg")
    amalgamation = os.path.join(work, "amalgamation.zip")
    official_x64 = os.path.join(work, "official-linux-x64.so")

    versions_path = args.versions_file
    if not os.path.isabs(versions_path):
        versions_path = os.path.join(ROOT, versions_path)
    data = json.load(open(versions_path))
    entry = next(v for v in data["versions"] if v["version"] == version)
    musl_meta = data.get("musl", {})

    # 2.x patches buildTransitive/net461/<id>.targets; that file is expected
    # to differ from the official package. 3.x uses --skip-targets.
    skip_targets = env.get("SKIP_TARGETS", "false").lower() == "true"
    package_id = env.get("PKG_ID", "SQLite")
    patched_targets = None
    if not skip_targets and package_id:
        patched_targets = "buildTransitive/net461/{}.targets".format(package_id)

    def is_ignored(name):
        if ignored(name):
            return True
        return patched_targets is not None and name.lower() == patched_targets.lower()

    expect_symbols = env.get("EXPECT_SYMBOLS", "").split()
    expect_options = env.get("EXPECT_COMPILE_OPTIONS", "").split()

    rows = []
    failures = 0

    def add(check, ok, detail):
        nonlocal failures
        if not ok:
            failures += 1
        rows.append((check, "PASS" if ok else "FAIL", detail))

    def info(check, detail):
        rows.append((check, "INFO", detail))

    def na(check, detail):
        rows.append((check, "N/A", detail))

    def check_elf(label, path, expected_flags, max_glibc, libc_needed):
        lines = strings(path)
        line_set = set(lines)
        add(
            "SQLite version ({})".format(label),
            sqlite_version in line_set,
            sqlite_version,
        )

        source_id = next(
            (line for line in lines if SOURCE_ID_RE.fullmatch(line)), None
        )
        add(
            "SQLITE_SOURCE_ID ({})".format(label),
            source_id is not None and source_id == official_source_id,
            source_id or "<missing>",
        )

        flags = ""
        for line in run("readelf", "-h", path).stdout.splitlines():
            if line.strip().startswith("Flags:"):
                flags = line.split("Flags:", 1)[1].strip()
                break
        add(
            "ELF flags ({})".format(label),
            expected_flags in flags,
            "{} (expected {})".format(flags or "<missing>", expected_flags),
        )

        glibc_values = sorted(
            set(re.findall(r"GLIBC_([0-9.]+)", run("objdump", "-T", path).stdout)),
            key=version_tuple,
        )
        glibc_max = glibc_values[-1] if glibc_values else ""
        add(
            "GLIBC baseline ({})".format(label),
            not glibc_max or version_tuple(glibc_max) <= version_tuple(max_glibc),
            "max {} <= {}".format(glibc_max or "<none>", max_glibc),
        )

        symbol_names = set()
        for line in run("nm", "-D", "--defined-only", path).stdout.splitlines():
            parts = line.split()
            if parts:
                symbol_names.add(parts[-1])

        missing_symbols = [name for name in expect_symbols if name not in symbol_names]
        add(
            "required symbols ({})".format(label),
            not missing_symbols,
            ", ".join(expect_symbols) or "<none>",
        )

        stub_count = sum(
            1
            for name in symbol_names
            if re.fullmatch(r"sqlite3_(key|rekey)(_v2)?", name)
        )
        add(
            "SQLCipher stubs ({})".format(label),
            stub_count == 4,
            "{}/4 sqlite3_key/rekey symbols".format(stub_count),
        )

        missing_options = [name for name in expect_options if name not in line_set]
        add(
            "compile options ({})".format(label),
            not missing_options,
            "{}/{} options".format(
                len(expect_options) - len(missing_options), len(expect_options)
            ),
        )

        needed = [
            line
            for line in run("readelf", "-d", path).stdout.splitlines()
            if "NEEDED" in line
        ]
        add(
            "libc NEEDED ({})".format(label),
            any(libc_needed in line for line in needed),
            libc_needed,
        )

        return sha256(path)

    official_sha = sha256(official)
    amalgamation_sha = sha256(amalgamation)
    add(
        "official nupkg SHA256",
        official_sha == entry["official_nupkg_sha256"],
        official_sha,
    )
    add(
        "amalgamation SHA256",
        amalgamation_sha == entry["amalgamation_sha256"],
        amalgamation_sha,
    )

    official_source_id = next(
        (
            line
            for line in strings(official_x64)
            if SOURCE_ID_RE.fullmatch(line)
        ),
        None,
    )

    glibc_sha = check_elf(
        "glibc",
        so,
        env["EXPECTED_FLAGS"],
        env["MAX_GLIBC"],
        env.get("LIBC_NEEDED", "libc.so.6"),
    )

    expected_assets = [("glibc", GLIBC_ASSET, glibc_sha)]
    musl_sha = None
    if musl_so:
        if not os.path.isfile(musl_so):
            add("musl .so present", False, musl_so)
        else:
            musl_sha = check_elf(
                "musl",
                musl_so,
                musl_meta["expected_flags"],
                musl_meta["max_glibc"],
                musl_meta["libc_needed"],
            )
            expected_assets.append(("musl", MUSL_ASSET, musl_sha))

    nupkg_sha = sha256(nupkg)

    with zipfile.ZipFile(official) as official_zip, zipfile.ZipFile(nupkg) as repacked_zip:
        official_names = set(official_zip.namelist())
        repacked_names = set(repacked_zip.namelist())

        for label, asset, expected_sha in expected_assets:
            add(
                "LoongArch asset in package ({})".format(label),
                asset in repacked_names,
                asset,
            )

        add(
            "upstream signature removed",
            ".signature.p7s" not in repacked_names,
            "no .signature.p7s"
            if ".signature.p7s" not in repacked_names
            else ".signature.p7s is present",
        )

        compared = 0
        changed = []
        missing = []
        for name in official_names:
            if is_ignored(name):
                continue
            compared += 1
            if name not in repacked_names:
                missing.append(name)
            elif sha256_zip_entry(official_zip, name) != sha256_zip_entry(repacked_zip, name):
                changed.append(name)

        details = "{} files compared".format(compared)
        if changed:
            details += "; changed: " + ", ".join(sorted(changed)[:3])
        if missing:
            details += "; missing: " + ", ".join(sorted(missing)[:3])
        add("other package files unchanged", not changed and not missing, details)

        allowed_assets = {asset for _, asset, _ in expected_assets}
        unexpected = [
            name
            for name in repacked_names
            if not is_ignored(name)
            and name not in official_names
            and name not in allowed_assets
        ]
        add(
            "no unexpected files",
            not unexpected,
            "only the LoongArch asset(s) were added"
            if not unexpected
            else ", ".join(sorted(unexpected)[:3]),
        )

        for label, asset, expected_sha in expected_assets:
            if asset in repacked_names:
                add(
                    "packaged .so SHA256 ({})".format(label),
                    sha256_zip_entry(repacked_zip, asset) == expected_sha,
                    expected_sha,
                )

    restore_detail = "bundle_e_sqlite3 -> {}/{}".format(package_id, version)
    add(
        "restore selects LoongArch asset (glibc)",
        os.path.exists(os.path.join(work, "restore.ok")),
        restore_detail,
    )
    if musl_so:
        add(
            "restore selects LoongArch asset (musl)",
            os.path.exists(os.path.join(work, "restore-musl.ok")),
            restore_detail,
        )

    if abi == "abi2":
        add(
            "qemu functional test (glibc)",
            os.path.exists(os.path.join(work, "qemu.ok")),
            "version/step checks passed",
        )
        if musl_so:
            add(
                "qemu functional test (musl)",
                os.path.exists(os.path.join(work, "qemu-musl.ok")),
                "version/step checks passed",
            )
    else:
        na("qemu functional test", "N/A for ABI1 (old-world syscall ABI)")

    info("glibc .so SHA256", glibc_sha)
    if musl_sha:
        info("musl .so SHA256", musl_sha)
    info("repacked nupkg SHA256", nupkg_sha)

    result = "PASS" if failures == 0 else "FAIL"
    variant = " (glibc + musl)" if musl_so else " (glibc)"
    markdown = [
        "### {} {} / {}{} — {}".format(package_id, version, abi, variant, result),
        "",
        "| Check | Result | Detail |",
        "|---|---|---|",
    ]
    for check, status, detail in rows:
        markdown.append("| {} | {} | {} |".format(check, status, detail))
    markdown.append("")
    markdown.append(
        "Summary: {} PASS, {} FAIL".format(
            sum(1 for _, status, _ in rows if status == "PASS"), failures
        )
    )
    markdown.append("")
    text = "\n".join(markdown)

    os.makedirs(os.path.join(work, "out"), exist_ok=True)
    with open(os.path.join(work, "out", "verification.md"), "w", encoding="utf-8") as handle:
        handle.write(text)

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(text)
            handle.write("\n")

    print(text)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
