using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Xml;
using System.Xml.Linq;
using NuGet.Packaging;
using NuGet.Versioning;

internal static class Program
{
    private const string LoongArchRid = "linux-loongarch64";
    private const string MuslLoongArchRid = "linux-musl-loongarch64";

    private sealed record LibLayout(
        string Id,
        string NativeFile,
        string LoongArchSo,
        string MuslSo,
        string? TargetsPath);

    private static LibLayout GetLayout(string id, Dictionary<string, string> options)
    {
        var nativeFile = options.TryGetValue("native-file", out var configured) && !string.IsNullOrWhiteSpace(configured)
            ? configured
            : id.ToLowerInvariant() switch
            {
                "sqlitepclraw.lib.e_sqlite3" => "libe_sqlite3.so",
                "sqlitepclraw.lib.e_sqlcipher" => "libe_sqlcipher.so",
                "sqlitepclraw.lib.e_sqlite3mc" => "libe_sqlite3mc.so",
                // SQLitePCLRaw 3.x uses the SQLite package as the native carrier.
                // The alternate-name packages use the same native file name.
                "sqlite" => "libe_sqlite3.so",
                "sourcegear.sqlite3" => "libe_sqlite3.so",
                _ => throw new ArgumentException($"unknown lib package id {id}; pass --native-file")
            };

        if (!nativeFile.StartsWith("lib", StringComparison.Ordinal) || !nativeFile.EndsWith(".so", StringComparison.Ordinal))
        {
            throw new ArgumentException($"invalid native file name: {nativeFile}");
        }

        // 3.x packages (SQLite / SourceGear.sqlite3) have no net461 targets
        // file; modern .NET selects the RID asset without a targets patch.
        var skipTargets = options.ContainsKey("skip-targets");

        return new LibLayout(
            id,
            nativeFile,
            $"runtimes/{LoongArchRid}/native/{nativeFile}",
            $"runtimes/{MuslLoongArchRid}/native/{nativeFile}",
            skipTargets ? null : $"buildTransitive/net461/{id}.targets");
    }

    private static bool IsSupportedPackageId(string id) =>
        id.StartsWith("SQLitePCLRaw.lib.", StringComparison.OrdinalIgnoreCase)
        || id.Equals("SQLite", StringComparison.OrdinalIgnoreCase)
        || id.Equals("SourceGear.sqlite3", StringComparison.OrdinalIgnoreCase);

    private static int Main(string[] args)
    {
        if (args.Length == 0)
        {
            Usage();
            return 2;
        }

        try
        {
            var command = args[0];
            var options = ParseOptions(args.Skip(1));

            return command switch
            {
                "pack" => Pack(options),
                "verify" => Verify(options),
                _ => throw new ArgumentException($"unknown command: {command}")
            };
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"ERROR: {ex.Message}");
            return 1;
        }
    }

    private static int Pack(Dictionary<string, string> options)
    {
        var official = Require(options, "official");
        var so = Require(options, "so");
        var outputDir = Require(options, "out");
        var work = options.TryGetValue("work", out var w)
            ? w
            : Path.Combine(Path.GetTempPath(), "loongarch-repack-" + Guid.NewGuid().ToString("N"));

        if (!File.Exists(official))
        {
            throw new FileNotFoundException("official nupkg not found", official);
        }

        if (!File.Exists(so))
        {
            throw new FileNotFoundException("LoongArch .so not found", so);
        }

        var staging = Path.Combine(work, "staging");
        if (Directory.Exists(staging))
        {
            Directory.Delete(staging, recursive: true);
        }

        Directory.CreateDirectory(staging);
        ZipFile.ExtractToDirectory(official, staging);

        var nuspecPath = Directory
            .EnumerateFiles(staging, "*.nuspec", SearchOption.TopDirectoryOnly)
            .Single();

        string id;
        string version;
        using (var nuspecStream = File.OpenRead(nuspecPath))
        {
            var nuspec = new NuspecReader(nuspecStream);
            id = nuspec.GetId();
            version = nuspec.GetVersion().ToNormalizedString();
        }

        if (!IsSupportedPackageId(id))
        {
            throw new InvalidOperationException($"unexpected package id: {id}");
        }

        var layout = GetLayout(id, options);

        // Drop the upstream signature and the OPC metadata. PackageBuilder
        // regenerates [Content_Types].xml, _rels and the core-properties part.
        DeleteIfExists(Path.Combine(staging, ".signature.p7s"));
        DeleteIfExists(Path.Combine(staging, "[Content_Types].xml"));
        DeleteDirectoryIfExists(Path.Combine(staging, "_rels"));
        DeleteDirectoryIfExists(Path.Combine(staging, "package"));

        var destination = Path.Combine(staging, layout.LoongArchSo.Replace('/', Path.DirectorySeparatorChar));
        Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
        File.Copy(so, destination, overwrite: true);

        string? muslSo = null;
        if (options.TryGetValue("musl-so", out var muslPath) && !string.IsNullOrWhiteSpace(muslPath))
        {
            if (!File.Exists(muslPath))
            {
                throw new FileNotFoundException("musl LoongArch .so not found", muslPath);
            }

            muslSo = muslPath;
            var muslDestination = Path.Combine(staging, layout.MuslSo.Replace('/', Path.DirectorySeparatorChar));
            Directory.CreateDirectory(Path.GetDirectoryName(muslDestination)!);
            File.Copy(muslPath, muslDestination, overwrite: true);
        }

        if (layout.TargetsPath is not null)
        {
            var targets = Path.Combine(staging, layout.TargetsPath.Replace('/', Path.DirectorySeparatorChar));
            if (!File.Exists(targets))
            {
                throw new FileNotFoundException("net461 targets not found in the official package", targets);
            }

            PatchTargets(targets, layout.NativeFile);
        }

        Directory.CreateDirectory(outputDir);
        var output = Path.Combine(outputDir, $"{id}.{version}.nupkg");

        using var nuspecForBuilder = File.OpenRead(nuspecPath);
        var builder = new PackageBuilder(nuspecForBuilder, staging);

        // The builder populates Files from the nuspec/basePath by default.
        // Replace that with our explicit staging file list so the deletion of
        // OPC parts and the added LoongArch .so are reflected exactly.
        builder.Files.Clear();

        foreach (var file in Directory.EnumerateFiles(staging, "*", SearchOption.AllDirectories))
        {
            var relative = Path.GetRelativePath(staging, file).Replace('\\', '/');
            if (string.Equals(relative, Path.GetFileName(nuspecPath), StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }

            builder.Files.Add(new PhysicalPackageFile
            {
                SourcePath = file,
                TargetPath = relative
            });
        }

        using (var outputStream = File.Create(output))
        {
            builder.Save(outputStream);
        }

        Console.WriteLine($"packed {id} {version}");
        Console.WriteLine($"  official: {official}");
        Console.WriteLine($"  loongarch: {so}");
        if (muslSo is not null)
        {
            Console.WriteLine($"  musl:      {muslSo}");
        }
        Console.WriteLine($"  output: {output}");
        Console.WriteLine($"  sha256: {Sha256(output)}");
        return 0;
    }

    private static int Verify(Dictionary<string, string> options)
    {
        var official = Require(options, "official");
        var repacked = Require(options, "repacked");
        options.TryGetValue("so", out var so);
        options.TryGetValue("musl-so", out var muslSo);

        string repackedId;
        string repackedVersion;
        using (var repackedReader = new PackageArchiveReader(repacked))
        {
            var repackedNuspec = repackedReader.NuspecReader;
            repackedId = repackedNuspec.GetId();
            repackedVersion = repackedNuspec.GetVersion().ToNormalizedString();
        }

        var layout = GetLayout(repackedId, options);

        var officialEntries = ReadEntries(official);
        var repackedEntries = ReadEntries(repacked);

        if (officialEntries.ContainsKey(".signature.p7s"))
        {
            Console.WriteLine("official package is signed (expected)");
        }

        if (repackedEntries.ContainsKey(".signature.p7s"))
        {
            throw new InvalidOperationException("repacked package still contains .signature.p7s");
        }

        var ignored = new Func<string, bool>(path =>
            path.StartsWith("_rels/", StringComparison.OrdinalIgnoreCase) ||
            path.StartsWith("package/", StringComparison.OrdinalIgnoreCase) ||
            string.Equals(path, "[Content_Types].xml", StringComparison.OrdinalIgnoreCase) ||
            string.Equals(path, ".signature.p7s", StringComparison.OrdinalIgnoreCase) ||
            path.EndsWith(".nuspec", StringComparison.OrdinalIgnoreCase));

        foreach (var (path, hash) in officialEntries)
        {
            if (ignored(path))
            {
                continue;
            }

            if (!repackedEntries.TryGetValue(path, out var repackedHash))
            {
                throw new InvalidOperationException($"missing from repacked package: {path}");
            }

            if (string.Equals(path, layout.TargetsPath, StringComparison.OrdinalIgnoreCase))
            {
                // The targets file is intentionally patched.
                continue;
            }

            if (!string.Equals(hash, repackedHash, StringComparison.Ordinal))
            {
                throw new InvalidOperationException($"content changed: {path}");
            }
        }

        foreach (var path in repackedEntries.Keys)
        {
            if (ignored(path))
            {
                continue;
            }

            if (officialEntries.ContainsKey(path))
            {
                continue;
            }

            if (string.Equals(path, layout.LoongArchSo, StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }

            if (string.Equals(path, layout.MuslSo, StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }

            throw new InvalidOperationException($"unexpected file in repacked package: {path}");
        }

        if (!repackedEntries.ContainsKey(layout.LoongArchSo))
        {
            throw new InvalidOperationException($"repacked package is missing {layout.LoongArchSo}");
        }

        if (!string.IsNullOrEmpty(so))
        {
            var expected = Sha256(so);
            if (!string.Equals(expected, repackedEntries[layout.LoongArchSo], StringComparison.Ordinal))
            {
                throw new InvalidOperationException("LoongArch .so in the package does not match the input file");
            }
        }

        if (!string.IsNullOrEmpty(muslSo))
        {
            if (!repackedEntries.ContainsKey(layout.MuslSo))
            {
                throw new InvalidOperationException($"repacked package is missing {layout.MuslSo}");
            }

            var expected = Sha256(muslSo);
            if (!string.Equals(expected, repackedEntries[layout.MuslSo], StringComparison.Ordinal))
            {
                throw new InvalidOperationException("musl LoongArch .so in the package does not match the input file");
            }
        }

        if (layout.TargetsPath is not null
            && !TargetsContainsLoongArch(repacked, layout.TargetsPath))
        {
            throw new InvalidOperationException("net461 targets does not reference linux-loongarch64");
        }

        Console.WriteLine($"verified {repackedId} {repackedVersion}");
        Console.WriteLine($"  files compared: {officialEntries.Count} official, {repackedEntries.Count} repacked");
        Console.WriteLine($"  loongarch: {repackedEntries[layout.LoongArchSo]}");
        if (repackedEntries.TryGetValue(layout.MuslSo, out var muslHash))
        {
            Console.WriteLine($"  musl:      {muslHash}");
        }
        return 0;
    }

    private static void PatchTargets(string path, string nativeFile)
    {
        XNamespace ns = "http://schemas.microsoft.com/developer/msbuild/2003";
        var document = XDocument.Load(path);

        var group = document.Root!
            .Elements(ns + "ItemGroup")
            .FirstOrDefault(g =>
            {
                var condition = (string?)g.Attribute("Condition") ?? string.Empty;
                return condition.Contains("'$(OS)' == 'Unix'", StringComparison.Ordinal)
                    && condition.Contains("!Exists('/Library/Frameworks')", StringComparison.Ordinal);
            });

        if (group is null)
        {
            group = document.Root!
                .Elements(ns + "ItemGroup")
                .FirstOrDefault(g =>
                {
                    var condition = (string?)g.Attribute("Condition") ?? string.Empty;
                    return condition.Contains("'$(OS)' == 'Unix'", StringComparison.Ordinal)
                        && !condition.Contains("Exists('/Library/Frameworks')", StringComparison.Ordinal);
                });
        }

        if (group is null)
        {
            group = new XElement(ns + "ItemGroup",
                new XAttribute("Condition", " '$(RuntimeIdentifier)' == '' AND '$(OS)' == 'Unix' "));
            document.Root!.Add(group);
        }

        var alreadyPatched = group
            .Elements(ns + "Content")
            .Any(e => ((string?)e.Attribute("Include"))?.Contains(LoongArchRid, StringComparison.Ordinal) == true);

        if (!alreadyPatched)
        {
            var nativePath = $@"runtimes\linux-loongarch64\native\{nativeFile}";
            group.Add(new XElement(ns + "Content",
                new XAttribute("Include", $@"$(MSBuildThisFileDirectory)..\..\{nativePath}"),
                new XElement(ns + "Link", nativePath),
                new XElement(ns + "CopyToOutputDirectory", "PreserveNewest"),
                new XElement(ns + "Pack", "false")));
        }

        var settings = new XmlWriterSettings
        {
            Indent = true,
            NewLineChars = "\r\n",
            Encoding = new UTF8Encoding(encoderShouldEmitUTF8Identifier: true)
        };

        using var writer = XmlWriter.Create(path, settings);
        document.Save(writer);
    }

    private static bool TargetsContainsLoongArch(string nupkg, string path)
    {
        using var archive = ZipFile.OpenRead(nupkg);
        var entry = archive.GetEntry(path);
        if (entry is null)
        {
            return false;
        }

        using var stream = entry.Open();
        using var reader = new StreamReader(stream);
        return reader.ReadToEnd().Contains(LoongArchRid, StringComparison.Ordinal);
    }

    private static Dictionary<string, string> ReadEntries(string path)
    {
        var result = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        using var archive = ZipFile.OpenRead(path);
        foreach (var entry in archive.Entries)
        {
            if (entry.FullName.EndsWith("/", StringComparison.Ordinal))
            {
                continue;
            }

            using var stream = entry.Open();
            using var sha = SHA256.Create();
            result[entry.FullName.Replace('\\', '/')] = Convert.ToHexString(sha.ComputeHash(stream)).ToLowerInvariant();
        }

        return result;
    }

    private static string Sha256(string path)
    {
        using var stream = File.OpenRead(path);
        using var sha = SHA256.Create();
        return Convert.ToHexString(sha.ComputeHash(stream)).ToLowerInvariant();
    }

    private static Dictionary<string, string> ParseOptions(IEnumerable<string> args)
    {
        var result = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        string? key = null;
        foreach (var arg in args)
        {
            if (arg.StartsWith("--", StringComparison.Ordinal))
            {
                if (key is not null)
                {
                    result[key] = "true";
                }

                key = arg[2..];
            }
            else if (key is not null)
            {
                result[key] = arg;
                key = null;
            }
            else
            {
                throw new ArgumentException($"unexpected argument: {arg}");
            }
        }

        if (key is not null)
        {
            result[key] = "true";
        }

        return result;
    }

    private static string Require(Dictionary<string, string> options, string key)
    {
        if (!options.TryGetValue(key, out var value) || string.IsNullOrWhiteSpace(value))
        {
            throw new ArgumentException($"missing --{key}");
        }

        return value;
    }

    private static void DeleteIfExists(string path)
    {
        if (File.Exists(path))
        {
            File.Delete(path);
        }
    }

    private static void DeleteDirectoryIfExists(string path)
    {
        if (Directory.Exists(path))
        {
            Directory.Delete(path, recursive: true);
        }
    }

    private static void Usage()
    {
        Console.Error.WriteLine("""
            usage:
              repack pack   --official <nupkg> --so <lib.so> --out <dir> [--musl-so <lib.so>] [--native-file <name>] [--skip-targets] [--work <dir>]
              repack verify --official <nupkg> --repacked <nupkg> [--so <lib.so>] [--musl-so <lib.so>] [--native-file <name>] [--skip-targets]
            """);
    }
}
