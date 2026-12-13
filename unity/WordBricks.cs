using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Text.RegularExpressions;

namespace WordBricks {
    // Bundle the trusted manifest with the game. Fetch only the selected file.
    public sealed class Languages {
        [DataContract] public class Language {
            [DataMember] public string locale;
            [DataMember] public string sha256;
        }
        [DataContract] public class Manifest {
            [DataMember] public string revision;
            [DataMember] public Language[] languages;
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
        Dictionary<string,string> active = new Dictionary<string,string>();
        int selection;

        static T Decode<T>(byte[] bytes) {
            using (var stream = new MemoryStream(bytes))
                return (T)new DataContractJsonSerializer(typeof(T)).ReadObject(stream);
        }

        public Languages(byte[] bundledManifest, string cacheFolder) {
            manifest = Decode<Manifest>(bundledManifest);
            cache = cacheFolder;
        }

        public string Get(string id, string original) {
            string text;
            return active.TryGetValue(id, out text) ? text : original;
        }

        public void Reset() {
            selection++;
            active = new Dictionary<string,string>();
        }

        Dictionary<string,string> Verify(byte[] bytes, Language language) {
            if (bytes == null || bytes.Length > 4194304) return null;
            using (var h = SHA256.Create()) {
                var actual = BitConverter.ToString(h.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant();
                if (actual != language.sha256) return null;
            }
            var pack = Decode<Pack>(bytes);
            if (pack.locale != language.locale || pack.revision != manifest.revision) return null;
            var result = new Dictionary<string,string>();
            foreach (var entry in pack.items) result.Add(entry.id, entry.value);
            return result;
        }

        // Call on the UI thread. Pass a bounded HTTPS downloader with a timeout.
        public async Task<bool> Select(string locale, Func<string,Task<byte[]>> fetch) {
            Reset();
            int ticket = selection;
            var lang = Array.Find(manifest.languages, x => x.locale == locale);
            if (lang == null || !Regex.IsMatch(lang.sha256, @"\A[a-f0-9]{64}\z")
                || !Regex.IsMatch(locale, @"\A[a-z]{2,3}(-[A-Za-z0-9]{2,8})*\z")) return false;
            string path = Path.Combine(cache, lang.sha256 + ".json");
            try {
                if (File.Exists(path) && new FileInfo(path).Length <= 4194304) {
                    var saved = Verify(File.ReadAllBytes(path), lang);
                    if (saved != null) { active = saved; return true; }
                }
            } catch (IOException) {} catch (UnauthorizedAccessException) {}
            byte[] data;
            try { data = await fetch(locale + ".json"); }
            catch (Exception) { return false; }
            if (ticket != selection) return false;
            var values = Verify(data, lang);
            if (values == null) return false;
            active = values;
            try {
                Directory.CreateDirectory(cache);
                File.WriteAllBytes(path, data);
            } catch (IOException) {} catch (UnauthorizedAccessException) {}
            return true;
        }
    }
}
