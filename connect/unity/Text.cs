using System;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

namespace WordBricksConnect {
    // Describes an optional SDK route, not the models installed on this device.
    public sealed class LanguagePair {
        public readonly string ui, text, ocr;
        public readonly int modelBytes;
        internal LanguagePair(string ui, string text, string ocr, int bytes) {
            this.ui=ui; this.text=text; this.ocr=ocr; modelBytes=bytes;
        }
    }

    // Field names are part of wordbricks.text.v1 (including JsonUtility).
    [Serializable] public sealed class TextEdition {
        public string format, source, target, key, text, revision, status, approval, registryRevision, draftRevision;
        public bool authored, approved, unchanged;
        public int registryVersion;

        // The Web and Dart clients hash the UTF-8 bytes of a compact JSON array.
        // Do not use JsonUtility here: its escaping differs between Unity versions.
        internal static string Json(params string[] values) {
            var s=new StringBuilder("[");
            for (int i=0;i<values.Length;i++) {
                if (i!=0) s.Append(',');
                if (values[i]==null) { s.Append("null"); continue; }
                s.Append('"');
                foreach (char c in values[i]) {
                    switch (c) {
                        case '"': s.Append("\\\""); break;
                        case '\\': s.Append("\\\\"); break;
                        case '\b': s.Append("\\b"); break;
                        case '\f': s.Append("\\f"); break;
                        case '\t': s.Append("\\t"); break;
                        case '\n': s.Append("\\n"); break;
                        case '\r': s.Append("\\r"); break;
                        default:
                            if (c<' ') s.Append("\\u").Append(((int)c).ToString("x4"));
                            else s.Append(c);
                            break;
                    }
                }
                s.Append('"');
            }
            return s.Append(']').ToString();
        }

        internal const string Format="wordbricks.text.v1";
        internal static string Revision(string from, string to, string key, string original) {
            return Digest(from,original,Json(Format,to,key));
        }
        internal static string Digest(params string[] values) {
            var bytes=new UTF8Encoding(false,true).GetBytes(Json(values));
            using (var hash=SHA256.Create())
                return BitConverter.ToString(hash.ComputeHash(bytes)).Replace("-","").ToLowerInvariant();
        }
        internal string Stamp() { return Json(format,source,target,key,revision,text); }
        internal TextEdition Copy() { return (TextEdition)MemberwiseClone(); }
        static string Formatting(string text) {
            var fixedSlots=new List<string>();
            var movable=new List<string>();
            foreach (Match part in Regex.Matches(text,Expressions.Parameter)) {
                string token=part.Value;
                (token.StartsWith("{",StringComparison.Ordinal) || Regex.IsMatch(token,@"^%[0-9]+\$")
                    ? movable : fixedSlots).Add(token);
            }
            movable.Sort(StringComparer.Ordinal);
            return Json(Json(fixedSlots.ToArray()),Json(movable.ToArray()));
        }
        internal bool Compatible(string original) { return Formatting(text)==Formatting(original); }

        public TextEdition Edit(string value) {
            if (format!=Format || source==null || source==target || value==null)
                throw new ArgumentException("Expected a translation");
            var copy=Copy();
            copy.unchanged=false; copy.draftRevision=null;
            copy.text=value; copy.authored=true; copy.approved=false;
            copy.approval=null; copy.status="authored";
            return copy;
        }
        public TextEdition Approve() {
            if (string.IsNullOrWhiteSpace(text) || (status!="draft" && status!="authored" && status!="review"))
                throw new InvalidOperationException("Expected a translation");
            var copy=Edit(text);
            copy.approved=true; copy.approval=copy.Stamp();
            return copy;
        }
        public string Read(ContentSettings settings,string locale,string id,string original) {
            return settings!=null && settings.Supports(locale) && settings.source==source && target==locale &&
                format==Format && key==id && approved && !string.IsNullOrWhiteSpace(text) &&
                revision==Revision(source,target,id,original) && approval==Stamp() && Compatible(original) ? text : original;
        }
    }

    public sealed class TextCoverage {
        public int total, attempted, authored, reused, library, model, provider, original, missing;
        public double? fraction {
            get { return attempted==0 ? (double?)null : (double)(library+model+provider)/attempted; }
        }
    }
    // JsonUtility cannot persist nested dictionaries. Serialize the array,
    // then restore the lookup once, before the player starts reading lines.
    [Serializable] public sealed class TextArchive {
        public TextEdition[] entries;
        public TextBatch Open() {
            if (entries==null) throw new FormatException("Expected Connect text entries");
            var result=new TextBatch();
            foreach (var row in entries) {
                if (row==null || row.format!=TextEdition.Format || string.IsNullOrWhiteSpace(row.key) ||
                    row.text==null || !Expressions.Languages.Contains(row.source) ||
                    !Expressions.Languages.Contains(row.target) || row.source==row.target)
                    throw new FormatException("Invalid Connect text entry");
                Dictionary<string,TextEdition> targets;
                if (!result.rows.TryGetValue(row.key,out targets))
                    result.rows[row.key]=targets=new Dictionary<string,TextEdition>();
                if (targets.ContainsKey(row.target)) throw new FormatException("Duplicate Connect text entry");
                targets.Add(row.target,row.Copy());
            }
            return result;
        }
    }
    public sealed class TextBatch {
        public readonly Dictionary<string,Dictionary<string,TextEdition>> rows =
            new Dictionary<string,Dictionary<string,TextEdition>>();
        public readonly Dictionary<string,TextCoverage> coverage = new Dictionary<string,TextCoverage>();

        // Private author data can include the original and unreviewed text.
        public TextArchive ForEditing(IDictionary<string,Dictionary<string,TextEdition>> previous=null) {
            var saved=new List<TextEdition>();
            foreach (var field in rows) {
                string source=null;
                foreach (var target in field.Value) {
                    var row=target.Value;
                    if (row==null || row.key!=field.Key || row.target!=target.Key ||
                        (source!=null && row.source!=source))
                        throw new FormatException("Mismatched Connect text entry");
                    source=row.source;
                    saved.Add(row.Copy());
                }
                Dictionary<string,TextEdition> old;
                if (previous==null || !previous.TryGetValue(field.Key,out old) || old==null) continue;
                foreach (var target in old) {
                    var row=target.Value;
                    if (!field.Value.ContainsKey(target.Key) && row!=null && row.source==source &&
                        row.key==field.Key && row.target==target.Key && (row.authored || row.approved))
                        saved.Add(row.Copy());
                }
            }
            return new TextArchive{entries=saved.ToArray()};
        }
        public TextArchive ForReader(ContentSettings settings,IDictionary<string,string> fields) {
            var published=new List<TextEdition>();
            foreach (var field in fields) {
                Dictionary<string,TextEdition> targets;
                if (!rows.TryGetValue(field.Key,out targets)) continue;
                foreach (var item in targets) {
                    var row=item.Value;
                    if (row!=null && row.Read(settings,item.Key,field.Key,field.Value)!=field.Value)
                        published.Add(row.Copy());
                }
            }
            return new TextArchive{entries=published.ToArray()};
        }
        public string Read(ContentSettings settings,string locale,string key,string original) {
            Dictionary<string,TextEdition> targets;
            TextEdition row;
            return locale!=null && key!=null && rows.TryGetValue(key,out targets) &&
                targets.TryGetValue(locale,out row) && row!=null
                ? row.Read(settings,locale,key,original) : original;
        }
    }

    public sealed partial class LocalTranslator {
        internal Provider Model;
        const string Parameter=Expressions.Parameter, Contact=Expressions.Contact;
        const RegexOptions IgnoreCase=RegexOptions.CultureInvariant|RegexOptions.IgnoreCase;
        static readonly Regex Contacts=new Regex(Contact,IgnoreCase);
        static readonly Regex Protected=new Regex("("+Contact+"|"+Parameter+")",IgnoreCase);
        static readonly Dictionary<string,string> LabelIds=BuildLabels();
        static Dictionary<string,string> BuildLabels() {
            var result=new Dictionary<string,string>();
            foreach (var item in Expressions.Labels) {
                string lang=item.Key.Split('|')[0];
                string key=lang+"|"+Expressions.Spelling(Normalize(item.Value));
                result[key]=result.ContainsKey(key)?null:item.Key.Split('|')[1];
            }
            return result;
        }
        static string Normalize(string value) {
            return Regex.Replace(value.Trim(),@"\s+"," ").ToLowerInvariant();
        }
        static string Code(string value) {
            var tag=(value??"").ToLowerInvariant().Replace('_','-');
            string code;
            if (Expressions.LanguageAliases.TryGetValue(tag,out code)) return code;
            var region=Regex.Match(tag,@"\A([a-z]{2,3}(?:-[a-z]{4})?)-(?:[a-z]{2}|[0-9]{3})\z");
            return region.Success && Expressions.LanguageAliases.TryGetValue(region.Groups[1].Value,out code)?code:null;
        }
        public static LanguagePair Pair(string from,string to) {
            LanguagePair pair;
            return Expressions.Pairs.TryGetValue(Code(from)+"|"+Code(to),out pair)?pair:null;
        }
        public static string NativeName(string code) {
            string label;
            return Expressions.NativeNames.TryGetValue(Code(code)??"",out label)?label:null;
        }
        public static IEnumerable<string> LanguagesFor(string source) {
            foreach (var code in Expressions.NativeNames.Keys) if (Pair(source,code)!=null) yield return code;
        }
        static string Quantity(string term,string from,string to) {
            if (term.Contains("#") || term.Contains("|")) return null;
            const string punctuation=Expressions.QuantityMarks;
            int pos=term.Length==0?-1:punctuation.IndexOf(term[term.Length-1]);
            if (pos>=0) term=term.Substring(0,term.Length-1);
            var token=Regex.Match(term,"[0-9]+");
            string digits=token.Value;
            if (!token.Success && Expressions.NumberWords.ContainsKey(from)) {
                foreach (Match word in Regex.Matches(term,@"\p{L}+")) {
                    if (Expressions.QuantityWords.TryGetValue(word.Value,out digits)) {token=word;break;}
                }
            }
            if (!token.Success || !Regex.IsMatch(digits,"^(0|[1-9][0-9]{0,8})$")) return null;
            var pattern=term.Remove(token.Index,token.Length).Insert(token.Index,"#");
            string id, variants;
            if (!Expressions.QuantityKeys.TryGetValue(from+"|"+pattern,out id) ||
                !Expressions.QuantityForms.TryGetValue(id+"|"+to,out variants)) return null;
            int n=int.Parse(digits), last=n%10;
            bool teens=n%100>=11 && n%100<=14;
            var forms=variants.Split('|');
            var rule=Expressions.CardinalRules[to];
            int index=rule=="oneFewMany"?(teens?2:last==1?0:last>=2 && last<=4?1:2):
                n==1 || (rule=="zeroOne" && n==0)?0:1;
            string end=pos<0?"":Expressions.Punctuation[to][pos%4].ToString();
            return forms[forms.Length==1?0:index].Replace("#",digits)+end;
        }
        static string TemplateValue(string input,string value) {
            if (!value.Contains("{")) return value;
            const string pattern=@"\{[a-zA-Z0-9_]+\}";
            var slots=new Dictionary<string,string>();
            foreach (Match m in Regex.Matches(input,pattern)) slots[m.Value.ToLowerInvariant()]=m.Value;
            foreach (Match m in Regex.Matches(value,pattern)) if (!slots.ContainsKey(m.Value)) return null;
            return Regex.Replace(value,pattern,m=>slots[m.Value]);
        }
        static string Exact(string input,string from,string to,bool allowUI=true) {
            string id, value, term=Normalize(input);
            if (allowUI && LabelIds.TryGetValue(from+"|"+Expressions.Spelling(term),out id) && id!=null) return TemplateValue(input,Expressions.Labels[to+"|"+id]);
            return !term.Contains("|") && Expressions.TryLine(from,to,"",term,out value)
                ? TemplateValue(input,value):Quantity(term,from,to);
        }
        static string[] Parts(string text,string[] names) {
            if (names==null || names.Length==0) return Protected.Split(text);
            if (names.Length>512) throw new ArgumentException("Too many names");
            var list=new List<string>();
            foreach (var name in names) {
                if (string.IsNullOrWhiteSpace(name) || name.Length>128)
                    throw new ArgumentException("Invalid name");
                list.Add(name);
            }
            list.Sort((a,b)=>b.Length.CompareTo(a.Length));
            return Regex.Split(text,"("+Contact+"|"+Parameter+"|"+string.Join("|",list.ConvertAll(Regex.Escape))+")",IgnoreCase);
        }
        static string Only(HashSet<string> set) {
            if (set.Count==1) foreach (var code in set) return code;
            return null;
        }
        static string Identify(string[] spans) {
            var fields=new List<string>();
            for (int i=0;i<spans.Length;i+=2) fields.Add(spans[i]);
            var text=Normalize(string.Join(" ",fields));
            if (!Regex.IsMatch(text,@"\p{L}")) return null;
            var hits=new HashSet<string>();
            foreach (var code in Expressions.Languages)
                if (Exact(text,code,code=="ru"?"en":"ru")!=null) hits.Add(code);
            if (hits.Count!=0) return Only(hits);
            bool kana=Regex.IsMatch(text,"[ぁ-ヿ]");
            if ((kana?1:0)+(Regex.IsMatch(text,"[а-яё\u0400-\u052f]")?1:0)+
                (Regex.IsMatch(text,"[a-zÀ-ÖØ-öø-ɏ]")?1:0)>1) return null;
            if (kana) return "ja";
            if (Regex.IsMatch(text,"[㐀-鿿]")) return null;
            var words=new HashSet<string>();
            foreach (Match m in Regex.Matches(text,@"[\p{L}\p{M}]+")) words.Add(m.Value);
            foreach (var cues in Expressions.Cues)
                if (words.Overlaps(cues.Value.Split(' '))) hits.Add(cues.Key);
            if (Regex.IsMatch(text,"[әғқңөұүһі]")) hits.Add("kk");
            if (Regex.IsMatch(text,"[ёыэъ]") && !hits.Contains("kk")) hits.Add("ru");
            if (Regex.IsMatch(text,"[äöüß]")) hits.Add("de");
            if (Regex.IsMatch(text,"[àâçèéêëîïôœùûÿ]")) hits.Add("fr");
            if (Regex.IsMatch(text,"[og]['‘’ʻʼ]")) hits.Add("uz");
            return Only(hits);
        }
        public static string DetectSource(string text,string[] names=null) {
            return Identify(Parts(text,names));
        }

        public Task<TextEdition> TranslateText(string text,string target,string source=null,
                string[] names=null,string key="",TextEdition previous=null) {
            return PrepareField(text,target,source,names,key,previous,null);
        }
        async Task<TextEdition> PrepareField(string text,string target,string source,
                string[] names,string key,TextEdition previous,Action<Provider> used) {
            var spans=Parts(text,names);
            string from=source==null?Identify(spans):Code(source), to=Code(target);
            if (to==null || key==null || (source!=null && from==null))
                throw new ArgumentException("Invalid text settings");
            var row=new TextEdition {format=TextEdition.Format,source=from,target=to,key=key,text=text,
                revision=TextEdition.Revision(from,to,key,text),registryVersion=Expressions.Version,
                registryRevision=Expressions.Revision,status=from==null?"unknown":from==to?"source":"unavailable"};
            if (from==null || from==to) return row;
            if (previous!=null && previous.format==row.format && previous.source==from && previous.target==to &&
                previous.key==key && previous.text!=null && (previous.authored || previous.approved)) {
                row.text=previous.text; row.authored=true;
                bool current=previous.revision==row.revision;
                row.approved=current && previous.approved && previous.approval==row.Stamp() && row.Compatible(text);
                if (row.approved) row.approval=previous.approval;
                row.status=!current || previous.status=="review" || (previous.approved && !row.approved)?"review":"authored";
                return row;
            }
            string whole=Exact(text,from,to);
            if (whole!=null && !Contacts.IsMatch(text) &&
                (names==null || !Array.Exists(names,n=>text.IndexOf(n,StringComparison.OrdinalIgnoreCase)>=0))) {
                row.text=ReplaceTrimmed(text,whole); row.status="draft"; return row;
            }
            var output=new StringBuilder();
            for (int i=0;i<spans.Length;i++) {
                var span=spans[i];
                if (i%2==1 || !Regex.IsMatch(span,@"\p{L}")) {output.Append(span); continue;}
                string input=span.Trim(), value=Exact(input,from,to,false);
                if (value==null) {
                    try {
                        foreach (var provider in new[]{Lookup, Device, Model, Fallback}) {
                            if (provider==null) continue;
                            value=await provider(input,from,to,"");
                            if (value!=null) { if (used!=null) used(provider); break; }
                        }
                    }
                    catch (OperationCanceledException) { throw; }
                    catch (Exception) { return row; }
                    if (string.IsNullOrWhiteSpace(value) || Protected.IsMatch(value)) return row;
                    if (Normalize(value)==Normalize(input)) {row.unchanged=true; return row;}
                }
                output.Append(ReplaceTrimmed(span,value.Trim()));
            }
            if (output.ToString()!=text) {row.text=output.ToString(); row.status="draft";}
            else row.unchanged=true;
            return row;
        }

        public async Task<TextBatch> PrepareTexts(ContentSettings settings,IDictionary<string,string> fields,
                string[] names=null,IDictionary<string,Dictionary<string,TextEdition>> previous=null) {
            if (settings==null || settings.languages==null || settings.languages.Length==0 ||
                !settings.Supports(settings.languages[0])) throw new ArgumentException("Invalid project settings");
            var batch=new TextBatch();
            var lines=new Dictionary<string,string>(fields);
            if (names!=null) names=(string[])names.Clone();
            var context=new List<string>{Expressions.Revision};
            if (names!=null) context.AddRange(names);
            string policy=TextEdition.Json(context.ToArray());
            foreach (var item in lines) {
                if (string.IsNullOrWhiteSpace(item.Key) || item.Value==null) throw new ArgumentException("Invalid text field");
                batch.rows[item.Key]=new Dictionary<string,TextEdition>();
            }
            foreach (string to in settings.languages) {
                var count=batch.coverage[to]=new TextCoverage{total=lines.Count};
                foreach (var item in lines) {
                    string key=item.Key,text=item.Value,from=settings.source;
                    string input=TextEdition.Json(from,to,key,text);
                    TextEdition old=null;
                    Dictionary<string,TextEdition> prior;
                    if (previous!=null && previous.TryGetValue(key,out prior) && prior!=null) prior.TryGetValue(to,out old);
                    if (old!=null && old.format==TextEdition.Format && old.source==from && old.target==to &&
                        old.key==key && old.status=="draft" && !old.authored && !old.approved && old.text!=null &&
                        old.draftRevision==TextEdition.Digest(policy,input,old.text)) {
                        batch.rows[key][to]=old.Copy();
                        count.reused++;
                        continue;
                    }
                    Provider called=null;
                    var row=await PrepareField(text,to,from,names,key,old,p=>called=p);
                    batch.rows[key][to]=row;
                    if (row.authored) {count.authored++;continue;}
                    count.attempted++;
                    if (row.status=="draft") {
                        row.draftRevision=TextEdition.Digest(policy,input,row.text);
                        if (Normalize(text)==Normalize(row.text)) count.original++;
                        else if (called==null) count.library++;
                        else if (called==Model) count.model++;
                        else count.provider++;
                    } else if (row.unchanged) count.original++;
                    else count.missing++;
                }
            }
            return batch;
        }
        public async Task<Dictionary<string,TextEdition>> PrepareText(ContentSettings settings,
                string text,string key="",string[] names=null,IDictionary<string,TextEdition> previous=null) {
            if (settings==null || settings.languages==null || settings.languages.Length==0 ||
                !settings.Supports(settings.languages[0])) throw new ArgumentException("Invalid project settings");
            var result=new Dictionary<string,TextEdition>();
            foreach (string target in settings.languages) {
                TextEdition prior=null;
                if (previous!=null) previous.TryGetValue(target,out prior);
                result[target]=await TranslateText(text,target,settings.source,names,key,prior);
            }
            return result;
        }

        static string ReplaceTrimmed(string original,string value) {
            return original.Substring(0,original.Length-original.TrimStart().Length)+value+
                original.Substring(original.TrimEnd().Length);
        }
    }
}
