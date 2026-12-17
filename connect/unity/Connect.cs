using System;
using System.Threading.Tasks;
using System.Collections.Generic;
using System.Text.RegularExpressions;

namespace WordBricksConnect {
    [Serializable] public sealed class Entry {
        public string id, revision, text;
        public bool approved, authored;
    }
    [Serializable] public sealed class Pack {
        public string format, documentId, source, locale;
        public Entry[] entries;
        public string Read(string document, string language, string id, string revision, string original) {
            if (!string.IsNullOrEmpty(revision) && format == "wordbricks.content.v1" && documentId == document && locale == language && entries != null)
                foreach (var e in entries)
                    if (e != null && e.id == id && e.revision == revision && e.approved && !string.IsNullOrWhiteSpace(e.text))
                        return e.text;
            return original;
        }
    }
    public delegate Task<string> Provider(string text, string from, string to, string context);
    public sealed class LocalTranslator {
        public Provider Lookup, Device, Fallback;
        public static string DialogueSense(string text, string from, string before = "", string after = "") {
            if (from != "ru") return "";
            var word = text.Trim().ToLowerInvariant();
            if (!Regex.IsMatch(word, "^[а-яё]+$")) return "";
            var matches = new HashSet<string>();
            foreach (var line in new[] {before, after}) {
                var tokens = Regex.Matches((line ?? "").ToLowerInvariant(), "[а-яё]+");
                for (int i=0; i<tokens.Count; i++) {
                    var key = word + "|" + tokens[i].Value;
                    string hit;
                    if (Expressions.Hints.TryGetValue(key,out hit)) matches.Add(hit);
                    if (i+1<tokens.Count && Expressions.Hints.TryGetValue(key+" "+tokens[i+1].Value,out hit)) matches.Add(hit);
                }
            }
            if (matches.Count == 1) foreach (var match in matches) return match;
            return "";
        }
        public async Task<string> Translate(string text, string from, string to, string context = "", string authored = null,
                                            string before = "", string after = "") {
            if (from == to) return text;
            if (authored != null) return authored;
            if (Lookup != null) {
                var custom = await Lookup(text, from, to, context);
                if (custom != null) return custom;
            }
            if (string.IsNullOrEmpty(context)) context = DialogueSense(text, from, before, after);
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
