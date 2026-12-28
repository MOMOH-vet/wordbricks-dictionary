using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
#if UNITY_2020_2_OR_NEWER
using UnityEngine.Networking;
#else
using System.Net;
#endif
using System.Threading.Tasks;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Text.RegularExpressions;

namespace WordBricks {
    // A verified subset of the author's local library. No models or background work.
    public sealed class SharedLabels {
        [DataContract] sealed class Locale {
            [DataMember] public string locale;
            [DataMember] public string nativeName;
        }
        [DataContract] sealed class Label {
            [DataMember] public string key;
            [DataMember] public string id;
            [DataMember] public string original;
            [DataMember] public string[] values;
        }
        [DataContract] sealed class Pack {
            [DataMember] public string format;
            [DataMember] public string source;
            [DataMember] public Locale[] languages;
            [DataMember] public Label[] entries;
        }
        readonly Dictionary<string,int> columns = new Dictionary<string,int>();
        readonly Dictionary<string,Label> rows = new Dictionary<string,Label>();
        public string Source { get; private set; }

        static readonly Regex Parameter = new Regex(
            @"\{[a-zA-Z][a-zA-Z0-9_]*\}|%%|%(?:[0-9]+\$)?[-+#0']*(?:[0-9]+|\*(?:[0-9]+\$)?)?(?:\.(?:[0-9]+|\*(?:[0-9]+\$)?)?)?" +
            @"(?:hh|ll|[hljztL])?[diuoxXfFeEgGaAcCsSp@]");
        static string Slots(string value) {
            var ordered = new List<string>();
            var movable = new List<string>();
            foreach (Match slot in Parameter.Matches(value)) {
                if (slot.Value[0] == '{' || Regex.IsMatch(slot.Value, @"^%[0-9]+\$")) movable.Add(slot.Value);
                else ordered.Add(slot.Value);
            }
            movable.Sort(StringComparer.Ordinal);
            return string.Join("|", ordered) + ":" + string.Join("|", movable);
        }

        public SharedLabels(byte[] bytes, string expectedSha256) {
            if (bytes == null || bytes.Length > 4194304 || Languages.Digest(bytes) != expectedSha256)
                throw new InvalidDataException("Label pack checksum mismatch");
            var pack = Languages.Decode<Pack>(bytes);
            if (pack == null || pack.format != "wordbricks.labels.v1" || string.IsNullOrWhiteSpace(pack.source)
                || pack.languages == null || pack.languages.Length == 0 || pack.entries == null || pack.entries.Length == 0)
                throw new InvalidDataException("Invalid label pack");
            Source = pack.source;
            foreach (var row in pack.languages) {
                if (row == null || string.IsNullOrWhiteSpace(row.locale) || string.IsNullOrWhiteSpace(row.nativeName)
                    || row.locale == Source || columns.ContainsKey(row.locale))
                    throw new InvalidDataException("Invalid label language");
                columns.Add(row.locale, columns.Count);
            }
            foreach (var row in pack.entries) {
                if (row == null || string.IsNullOrWhiteSpace(row.key) || string.IsNullOrWhiteSpace(row.id)
                    || string.IsNullOrWhiteSpace(row.original) || rows.ContainsKey(row.key)
                    || row.values == null || row.values.Length != columns.Count)
                    throw new InvalidDataException("Incomplete label pack");
                var slots = Slots(row.original);
                foreach (var value in row.values)
                    if (string.IsNullOrWhiteSpace(value) || Slots(value) != slots)
                        throw new InvalidDataException("Invalid label");
                rows.Add(row.key, row);
            }
        }

        public string Read(string key, string original, string target, string meaning=null, string authored=null) {
            if (authored != null) return authored;
            Label row;
            int index;
            return key != null && target != null && rows.TryGetValue(key, out row)
                && row.original == original && (meaning == null || meaning == row.id)
                && columns.TryGetValue(target, out index) ? row.values[index] : original;
        }
    }

    // Bundle wordbricks.game.json as a trusted asset. The caller supplies local bytes.
    [DataContract] public sealed class GamePack {
        [DataContract] public sealed class Pair {
            [DataMember] public string conceptId;
            [DataMember] public string word;
            [DataMember] public string translation;
            [DataMember] public string sense;
            [DataMember] public string translationRevision;
            [DataMember] public string sourceLanguage;
            [DataMember] public string targetLanguage;
            [DataMember] public int generationClass;
        }
        [DataContract] public sealed class Selection {
            [DataMember] public string source;
            [DataMember] public string target;
            [DataMember] public int? length;
            [DataMember] public int? difficulty;
            internal string Id() {
                return source + "-" + target + (length.HasValue ? "-l" + length.Value : "")
                    + (difficulty.HasValue ? "-d" + difficulty.Value : "");
            }
        }
        [DataContract] public sealed class Sources {
            [DataMember] public string attribution;
            [DataMember] public string license;
            [DataMember(Name="base")] public string original;
            [DataMember] public string changes;
            [DataMember] public string selection;
        }
        [DataContract] sealed class Index {
            [DataMember] public string format;
            [DataMember] public string edition;
            [DataMember] public string catalogVersion;
            [DataMember] public Item[] packs;
        }
        [DataContract] sealed class Item {
            [DataMember] public string id;
            [DataMember] public string file;
            [DataMember] public int byteCount;
            [DataMember] public int pairCount;
            [DataMember] public string sha256;
            [DataMember] public Selection selection;
        }
        [DataMember] public string format;
        [DataMember] public string edition;
        [DataMember] public string catalogVersion;
        [DataMember] public Selection selection;
        [DataMember] public int pairCount;
        [DataMember] public Pair[] pairs;
        [DataMember] public Sources sources;
        public static GamePack Load(byte[] manifest, string id, Func<string,byte[]> read) {
            if (manifest == null || manifest.Length > 262144 ||
                !Regex.IsMatch(id ?? "", @"\A[a-z]{2}-[a-z]{2}(?:-l[1-9][0-9]{0,2})?(?:-d[123])?\z"))
                throw new InvalidDataException("Invalid game index");
            var index = Languages.Decode<Index>(manifest);
            if (index == null || index.format != "wordbricks.game.project.v1" ||
                index.packs == null || index.packs.Length > 512)
                throw new InvalidDataException("Invalid game index");
            var matches = Array.FindAll(index.packs, p => p != null && p.id == id);
            if (matches.Length != 1) throw new InvalidDataException("Missing or duplicate game pack");
            var item = matches[0];
            if (item.selection == null || item.selection.Id() != id ||
                item.file != "wordbricks-" + id + ".json" || item.byteCount <= 0 || item.byteCount > 4194304)
                throw new InvalidDataException("Invalid game resource");
            var raw = read(item.file);
            if (raw == null || raw.Length != item.byteCount || Languages.Digest(raw) != item.sha256)
                throw new InvalidDataException("Game pack checksum mismatch");
            var data = Languages.Decode<GamePack>(raw);
            if (data == null || data.format != "wordbricks.game.v1" || string.IsNullOrEmpty(index.edition)
                || data.edition != index.edition || string.IsNullOrEmpty(index.catalogVersion)
                || data.catalogVersion != index.catalogVersion || data.selection == null || data.selection.Id() != id
                || data.pairs == null || item.pairCount <= 0 || data.pairCount != item.pairCount
                || data.pairs.Length != item.pairCount) throw new InvalidDataException("Wrong game pack");
            return data;
        }
    }

    // Bundle the trusted manifest with the game. Fetch only the selected file.
    public sealed class Languages {
        [DataContract] public class Language {
            [DataMember] public string locale;
            [DataMember] public string sha256;
            [DataMember] public string bundled;
            [DataMember] public Entry[] names;
        }
        [DataContract] public class Manifest {
            [DataMember] public string revision;
            [DataMember] public Language[] languages;
            [DataMember] public string format;
            [DataMember] public string catalog;
            [DataMember] public string source;
            [DataMember] public Entry[] originals;
            [DataMember] public Edit[] overrides;
        }
        [DataContract] public class Edit {
            [DataMember] public string source;
            [DataMember] public string locale;
            [DataMember] public string id;
            [DataMember] public string original;
            [DataMember] public string value;
        }
        [DataContract] public class Entry {
            [DataMember] public string id;
            [DataMember] public string value;
        }
        [DataContract] public class Pack {
            [DataMember] public string locale;
            [DataMember] public string revision;
            [DataMember] public Entry[] items;
        }
        readonly Manifest manifest;
        readonly string cache;
        readonly Dictionary<string,string> phrases = new Dictionary<string,string>();
        readonly Dictionary<Tuple<string,string,string>,string> edits = new Dictionary<Tuple<string,string,string>,string>();
        public string Source { get { return manifest.source; } }
        public string[] Locales { get { return Array.ConvertAll(manifest.languages, x => x.locale); } }
        Dictionary<string,string> active = new Dictionary<string,string>();
        int selection;
        Language selected;
        string Translation(string id, string original) {
            if (selected == null || edits.Count == 0) return null;
            string value;
            return edits.TryGetValue(Tuple.Create(selected.locale, id, original), out value) ? value : null;
        }
        public string Name(string original) {
            var edit = Translation("", original);
            if (edit != null) return edit;
            if (selected == null || selected.names == null) return original;
            foreach (var item in selected.names) if (item.id == original) return item.value;
            return original;
        }

        internal static T Decode<T>(byte[] bytes) {
            using (var stream = new MemoryStream(bytes))
                return (T)new DataContractJsonSerializer(typeof(T)).ReadObject(stream);
        }

        public Languages(byte[] bundledManifest, string cacheFolder) {
            manifest = Decode<Manifest>(bundledManifest);
            cache = cacheFolder;
            if (manifest.format != null) {
                if (manifest.format != "wordbricks.phrases.v1" || manifest.revision != "v1"
                    || !Regex.IsMatch(manifest.catalog ?? "", @"\A[a-f0-9]{40}\z"))
                    throw new InvalidDataException("Invalid WordBricks catalog");
                foreach (var row in manifest.originals) phrases.Add(row.value, row.id);
                if (manifest.overrides != null) foreach (var row in manifest.overrides)
                    if (row.source == Source) edits.Add(Tuple.Create(row.locale, row.id, row.original), row.value);
            }
        }

        public string Get(string id, string original) {
            if (manifest.format != null) {
                var edit = String.IsNullOrEmpty(id) ? null : Translation(id, original);
                if (edit != null) return edit;
                if (id != null && id.StartsWith("name_", StringComparison.Ordinal)) return Name(original);
                edit = Translation("", original);
                if (edit != null) return edit;
                if (!phrases.TryGetValue(original, out id)) return original;
            }
            string text;
            return id != null && active.TryGetValue(id, out text) ? text : original;
        }

        // Shared game phrases are matched before interpolation. No project keys are sent.
        public string Text(string original) { return Get(null, original); }
        public string Text(string original, string authored) {
            return selected != null && authored != null ? authored : Text(original);
        }

        public Task<bool> Select(string locale) {
            if (manifest.format == null) throw new InvalidOperationException("Provide a pack downloader");
            return Select(locale, Download);
        }

#if UNITY_2020_2_OR_NEWER
        sealed class PackBuffer : DownloadHandlerScript {
            public readonly MemoryStream Bytes = new MemoryStream();
            public PackBuffer() : base(new byte[8192]) {}
            protected override bool ReceiveData(byte[] data, int length) {
                if (data == null || Bytes.Length + length > 4194304) return false;
                Bytes.Write(data, 0, length);
                return true;
            }
        }
#endif
        async Task<byte[]> Download(string file) {
            var url = "https://raw.githubusercontent.com/MOMOH-vet/wordbricks-dictionary/"
                + manifest.catalog + "/catalog/v1/" + file;
#if UNITY_2020_2_OR_NEWER
            var handler = new PackBuffer();
            using (handler.Bytes)
            using (var request = new UnityWebRequest(url, "GET", handler, null)) {
                request.timeout = 12;
                request.redirectLimit = 0;
                var done = new TaskCompletionSource<bool>();
                request.SendWebRequest().completed += _ => done.TrySetResult(true);
                await done.Task;
                return request.result == UnityWebRequest.Result.Success && request.responseCode == 200
                    ? handler.Bytes.ToArray() : null;
            }
#else
            var request = WebRequest.CreateHttp(url);
            request.AllowAutoRedirect = false;
            using (var deadline = new System.Threading.CancellationTokenSource(12000))
            using (deadline.Token.Register(request.Abort))
            using (var response = (HttpWebResponse)await request.GetResponseAsync())
            using (var stream = response.GetResponseStream())
            using (var output = new MemoryStream()) {
                if (response.StatusCode != HttpStatusCode.OK || response.ContentLength > 4194304) return null;
                var buffer = new byte[8192];
                int n;
                while ((n = await stream.ReadAsync(buffer, 0, buffer.Length, deadline.Token)) > 0) {
                    if (output.Length + n > 4194304) return null;
                    output.Write(buffer, 0, n);
                }
                return output.ToArray();
            }
#endif
        }

        public void Reset() {
            selection++;
            selected = null;
            active = new Dictionary<string,string>();
        }

        internal static string Digest(byte[] bytes) {
            using (var h = SHA256.Create())
                return BitConverter.ToString(h.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant();
        }

        Dictionary<string,string> Verify(byte[] bytes, Language language) {
            if (bytes == null || bytes.Length > 4194304 || Digest(bytes) != language.sha256) return null;
            var pack = Decode<Pack>(bytes);
            if (pack.locale != language.locale || pack.revision != manifest.revision) return null;
            var result = new Dictionary<string,string>();
            foreach (var entry in pack.items) result.Add(entry.id, entry.value);
            return result;
        }

        // Call on the UI thread. Pass a bounded HTTPS downloader with a timeout.
        public async Task<bool> Select(string locale, Func<string,Task<byte[]>> fetch) {
            Reset();
            if (locale != null && locale == Source) return true;
            int ticket = selection;
            var lang = Array.Find(manifest.languages, x => x.locale == locale);
            if (lang == null || !Regex.IsMatch(lang.sha256, @"\A[a-f0-9]{64}\z")
                || !Regex.IsMatch(locale, @"\A[a-z]{2,3}(-[A-Za-z0-9]{2,8})*\z")) return false;
            if (lang.bundled != null) {
                if (lang.bundled.Length > 4194304) return false;
                var local = Verify(System.Text.Encoding.UTF8.GetBytes(lang.bundled), lang);
                if (local == null) return false;
                active = local;
                selected = lang;
                return true;
            }
            string path = Path.Combine(cache, lang.sha256 + ".json");
            try {
                if (File.Exists(path) && new FileInfo(path).Length <= 4194304) {
                    var saved = Verify(File.ReadAllBytes(path), lang);
                    if (saved != null) { active = saved; selected = lang; return true; }
                }
            } catch (IOException) {} catch (UnauthorizedAccessException) {}
            byte[] data;
            try { data = await fetch(locale + ".json"); }
            catch (Exception) { return false; }
            if (ticket != selection) return false;
            var values = Verify(data, lang);
            if (values == null) return false;
            active = values;
            selected = lang;
            try {
                Directory.CreateDirectory(cache);
                File.WriteAllBytes(path, data);
            } catch (IOException) {} catch (UnauthorizedAccessException) {}
            return true;
        }
    }
}
