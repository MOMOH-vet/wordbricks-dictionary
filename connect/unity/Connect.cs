using System;
using System.Threading.Tasks;

namespace WordBricksConnect {
    [Serializable] public sealed class Entry {
        public string id, revision, text;
        public bool approved, authored;
    }
    [Serializable] public sealed class Pack {
        public string format, documentId, source, locale;
        public Entry[] entries;
        public string Read(string document, string language, string id, string revision, string original) {
            if (format == "wordbricks.content.v1" && documentId == document && locale == language && entries != null)
                foreach (var e in entries)
                    if (e != null && e.id == id && e.revision == revision && e.approved && !string.IsNullOrWhiteSpace(e.text))
                        return e.text;
            return original;
        }
    }
    public delegate Task<string> Provider(string text, string from, string to, string context);
    public sealed class LocalTranslator {
        public Provider Lookup, Device, Fallback;
        public async Task<string> Translate(string text, string from, string to, string context = "", string authored = null) {
            if (from == to) return text;
            if (authored != null) return authored;
            if (Lookup != null) {
                var custom = await Lookup(text, from, to, context);
                if (custom != null) return custom;
            }
            var key = new[] {from, to, context ?? "", System.Text.RegularExpressions.Regex.Replace(
                text.Normalize().Trim(), @"\s+", " ").ToLowerInvariant()};
            string exact;
            if (!Array.Exists(key, s => s.Contains("|")) &&
                Expressions.Rows.TryGetValue(string.Join("|", key), out exact)) return exact;
            foreach (var provider in new[] { Device, Fallback }) {
                if (provider == null) continue;
                string value = await provider(text, from, to, context);
                if (value != null) return value;
            }
            return text;
        }
    }
}
