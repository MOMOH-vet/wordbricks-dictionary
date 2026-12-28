"""Compile whole lines for each language direction. Never derive these from user documents."""
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

root = Path(__file__).resolve().parents[1] / 'connect'
sys.path.insert(0, str(root.parent))
from local_catalog import (ALIASES, CARDINAL, MARKS, NUMBER_WORDS, PUNCTUATION,
                           localization_tables, phrases)

catalog = root.parent / 'catalog'
registry = json.loads((catalog/'languages.json').read_bytes())
rules = registry.pop('rules', {})
cues = registry.pop('cues')
rows = registry['languages']
for spec in registry.pop('supplements', []):
    rows.append({k:spec[k] for k in ('code','nativeName','ui','ocr','bundled')})
languages = [row['code'] for row in rows]
models = json.loads((root/'web/engine/models.json').read_bytes())
if len(set(languages)) != len(languages) or any(not r['nativeName'] for r in rows):
    raise ValueError('Duplicate or missing language')

def pair(src, dst):
    a, b = src['code'], dst['code']
    direct = a+b in models
    pivot = a+'en' in models and 'en'+b in models
    route = [a+b] if direct else [a+'en','en'+b] if pivot else []
    return dict(ui='pilot' if 'pilot' in (src['ui'],dst['ui']) else 'catalog',
                text='direct' if direct else 'via-en' if pivot else 'lookup',
                modelBytes=sum(asset['size'] for leg in route for asset in models[leg].values()),
                ocr='optional' if src['ocr'] else 'none')

registry['pairs'] = [
    {'from': a['code'], 'to': b['code'], **pair(a,b)}
    for a in rows for b in rows if a!=b
]
extra, dialogue, games, shared = localization_tables()
if extra['format']!='wordbricks.ui.v1' or extra['languages']!=languages:
    raise ValueError('Wrong UI columns')
def term(text):
    return re.sub("[‘’ʻʼ]", "'", ' '.join(text.split()).lower())

def check_line(line):
    if (len(line)!=len(languages) or any(not s or '|' in s or s!=' '.join(s.split()) for s in line)
            or len({tuple(sorted(re.findall(r'\{[a-z0-9_]+\}', s))) for s in line})!=1):
        raise ValueError(line)
    for s in line:
        if any(c in re.sub(r'\{[a-z0-9_]+\}', '', s) for c in '{}'):
            raise ValueError(s)

for key, line in extra['items'].items():
    if not re.fullmatch(r'[a-z]+\.[a-z0-9_]+',key):
        raise ValueError(key)
    check_line(line)
labels = {}
for code in languages:
    phrases(code)
    ui = json.loads((catalog/'v1'/f'{code}.json').read_bytes())
    labels[code] = {item['id']:item['value'] for item in ui['items'] if item['id'].isdigit()}
    added = {key:line[languages.index(code)] for key,line in extra['items'].items()}
    words = {term(item['value']) for item in ui['items'] if item['id'].startswith(('w.', 't.'))}
    overlap = words.intersection(map(term,added.values()))
    if overlap:
        raise ValueError(('Ambiguous UI label and dictionary word',code,overlap))
    labels[code].update(added)
    duplicates = [k for k,n in Counter(map(term,labels[code].values())).items() if n>1]
    allowed = {frozenset(pair) for pair in rules.get(code, {}).get("homographs", ())}
    for text in duplicates:
        keys = frozenset(key for key,value in labels[code].items() if term(value) == text)
        if keys not in allowed:
            raise ValueError((code, text, keys))
        allowed.remove(keys)
    if allowed:
        raise ValueError(("Stale homograph", code, allowed))
    if labels[code].keys() != labels[languages[0]].keys():
        raise ValueError('Mismatched UI labels: '+code)
index = {}
for row in games['ui']:
    if len(row)!=len(languages) or any(s.count('{count}')!=row[0].count('{count}') for s in row):
        raise ValueError("Incomplete game label")
lines = dialogue + games['ui']
for row in lines:
    if len(row) not in (len(languages),len(languages)+1) or not all(isinstance(s,str) and s.strip() and '|' not in s for s in row):
        raise ValueError(row)
    check_line(row[:len(languages)])
    for i,src in enumerate(languages):
        for j,dst in enumerate(languages):
            if i == j:
                continue
            key = '|'.join([src,dst,row[-1] if len(row)>len(languages) else '', term(row[i])])
            if key in index:
                raise ValueError(key)
            index[key] = row[j]

# A small, deterministic hint index. Never combine neighbouring text into an OCR line.
hints = {}
for word, meanings in json.loads((root/'context.json').read_text(encoding='utf8')).items():
    for sense, adjacent in meanings.items():
        sources = [lang for lang in languages if any(k.startswith(lang+"|") and k.endswith("|"+sense+"|"+word) for k in index)]
        if len(sources) != 1:
            raise ValueError(word)
        source = sources[0]
        if not all(f'{source}|{lang}|{sense}|{word}' in index for lang in languages if lang != source):
            raise ValueError(sense)
        for cue in adjacent:
            key = word+'|'+cue
            if key in hints or not all(t.isalpha() for t in cue.split(' ')):
                raise ValueError(cue)
            hints[key] = sense

# Only whole, curated phrases with one cardinal slot. Never guess the grammar
# of a noun or interpret an arbitrary substring as a translation template.
quantity_keys, quantity_forms = {}, {}
for ident, translations in games['patterns'].items():
    if set(translations)!=set(languages):
        raise ValueError(ident)
    for code, variants in translations.items():
        forms = variants.split('|')
        if len(forms) not in {1, 3 if CARDINAL[code]=='oneFewMany' else 2}:
            raise ValueError(variants)
        quantity_forms[ident+'|'+code] = variants
        for form in forms:
            key = code+'|'+form.lower()
            if form.count('#')!=1 or key in quantity_keys:
                raise ValueError(form)
            quantity_keys[key] = ident

header = '// Generated by tools/build_expressions.py from the language catalog, expressions and context\n'
def literal(rows):
    return json.dumps(rows,ensure_ascii=False,indent=2)

# One portable expression for Web, Dart and Unity. These patterns must have
# no capturing groups, as the splitters expose every protected span separately.
parameter = (r"\{\{[\p{L}\p{N}_.-]+\}\}|\{[\p{L}\p{N}_.-]+(?:,-?[0-9]+)?(?::[^{}\r\n]{1,64})?\}|"
             r"%%|%(?:[0-9]+\$)?[-+#0']*(?:[0-9]+|\*(?:[0-9]+\$)?)?(?:\.(?:[0-9]+|\*(?:[0-9]+\$)?)?)?"
             r"(?:hh|ll|[hljztL])?[diuoxXfFeEgGaAcCsSp@]|"
             r"</?[A-Za-z][A-Za-z0-9_-]*(?:[= \t][^<>\r\n]{0,240})?/?>|<#[a-fA-F0-9]{3,8}>")
contact = (r"""(?:https?://|www\.|mailto:|tel:)[^\s<>"']+|[\p{L}\p{N}_.%+-]{1,128}@[\p{L}\p{N}.-]+|"""
           r"""@[\p{L}\p{N}_.-]+|(?:\+?[0-9]|\([0-9])[0-9\s().-]{4,}[0-9]|"""
           r"""(?:[\p{L}\p{N}-]{1,63}\.)+[\p{L}]{2,24}(?:/[^\s<>"']*)?""")

def cs_dict(name, rows):
    cs = '\n'.join('        {'+json.dumps([k,v],ensure_ascii=False)[1:-1]+'},' for k,v in rows.items())
    return '        internal static readonly Dictionary<string,string> '+name+' = new Dictionary<string,string> {\n'+cs+'\n        };\n'

# Store one column per language to fit the existing 4 MiB desktop update limit.
ids = list(labels[languages[0]])
senses = [line[-1] if len(line)>len(languages) else '' for line in lines]
columns = {lang: list(labels[lang].values())+[line[i] for line in lines] for i,lang in enumerate(languages)}
registry['revision'] = hashlib.sha256(literal([registry,index,hints,labels,cues,games,models,parameter,contact,rules,shared]).encode()).hexdigest()
(root/'web/languages.json').write_text(literal(registry)+'\n',encoding='utf8',newline='\n')
js = header+''.join('export const '+name+' = '+literal(value)+';\n' for name,value in
                    [('hints',hints),('languageRegistry',registry),('languageCues',cues),
                     ('languageAliases',ALIASES),('cardinalRules',CARDINAL),('punctuation',PUNCTUATION),
                     ('quantityMarks',MARKS),('numberWords',NUMBER_WORDS),('parameterSource',parameter),('contactSource',contact),
                     ('quantityKeys',quantity_keys),('quantityForms',quantity_forms),('quantityWords',games['words'])])
dart = js.replace("export const","const").replace('$',r'\$')
dart = dart.replace('const languageRegistry =','const Map<String,dynamic> languageRegistry =')
data = 'const labelKeys = '+literal(ids)+';\nconst lineSenses = '+literal(senses)+';\nconst columns = '+literal(columns)+';\n'
# Web builds can resolve reviewed meanings by ID without a second site-owned dictionary.
js += 'export const sharedTerms = '+literal({k:v["terms"] for k,v in shared["entries"].items()})+';\n'
js += data+"""export const uiPhrases=Object.create(null);
const lineIndex=new Map();
export const contextualTerms=new Set();
export const spelling=s=>s.replace(/[‘’ʻʼ]/gu,"'");
for(const [code,column] of Object.entries(columns)) {
  uiPhrases[code]=Object.fromEntries(labelKeys.map((key,i)=>[key,column[i]]));
  lineSenses.forEach((sense,i)=>{
    const pos=labelKeys.length+i, word=spelling(column[pos].toLowerCase());
    lineIndex.set(code+'|'+sense+'|'+word,pos);
    if(sense) contextualTerms.add(code+'|'+word);
  });
}
export function expressionValue(from,to,sense,term) {
  if(from===to || term.includes('|') || !Object.hasOwn(columns,to)) return;
  const pos=lineIndex.get(from+'|'+sense+'|'+spelling(term));
  if(pos!==undefined) return columns[to][pos];
}
"""
dart += data.replace('$',r'\$')+"""final uiPhrases = {
  for (final item in columns.entries) item.key: {
    for (var i=0; i<labelKeys.length; i++) labelKeys[i]: item.value[i],
  },
};
String spelling(String s) => s.replaceAll(RegExp('[‘’ʻʼ]'), "'");
final _lineIndex = {
  for (final item in columns.entries)
    for (var i=0; i<lineSenses.length; i++)
      [item.key,lineSenses[i],spelling(item.value[labelKeys.length+i].toLowerCase())].join('|'): labelKeys.length+i,
};
String? expressionValue(String from, String to, String sense, String term) {
  if (from==to || term.contains('|')) return null;
  final pos = _lineIndex[[from,sense,spelling(term)].join('|')];
  return pos == null ? null : columns[to]?[pos];
}
"""
(root/'web/expressions.mjs').write_text(js,encoding='utf8',newline='\n')
(root/'flutter/lib/expressions.dart').write_text(dart,encoding='utf8',newline='\n')
supported = '        internal static readonly HashSet<string> Languages = new HashSet<string> {'+json.dumps(languages)[1:-1]+'};\n'
cs = header+'using System.Collections.Generic;\nnamespace WordBricksConnect {\n    internal static class Expressions {\n'
cs += '        internal const string Parameter = '+literal(parameter)+';\n'
cs += '        internal const string Contact = '+literal(contact)+';\n'
cs += supported+cs_dict('Hints',hints)
cs += cs_dict('NativeNames',{row['code']:row['nativeName'] for row in rows})
cs += cs_dict('Cues',cues)
cs += cs_dict('LanguageAliases',ALIASES)+cs_dict('CardinalRules',CARDINAL)
cs += cs_dict('Punctuation',PUNCTUATION)+cs_dict('NumberWords',NUMBER_WORDS)
cs += '        internal const string QuantityMarks = '+literal(MARKS)+';\n'
cs += cs_dict('QuantityKeys',quantity_keys)+cs_dict('QuantityForms',quantity_forms)+cs_dict('QuantityWords',games['words'])
def array(strings):
    return 'new string[] {\n'+''.join('            '+literal(value)+',\n' for value in strings)+'        }'
cs += '        static readonly string[] LabelKeys = '+array(ids)+';\n'
cs += '        static readonly string[] Senses = '+array(senses)+';\n'
cs += '        static readonly Dictionary<string,string[]> Columns = new Dictionary<string,string[]> {\n'
for code,values in columns.items():
    cs += '            {"'+code+'", '+array(values)+'},\n'
cs += r"""        };
        internal static readonly Dictionary<string,string> Labels = new Dictionary<string,string>();
        static readonly Dictionary<string,int> LineIndex = new Dictionary<string,int>();
        internal static string Spelling(string s) {
            return s.Replace('‘','\'').Replace('’','\'').Replace('ʻ','\'').Replace('ʼ','\'');
        }
        static Expressions() {
            foreach (var item in Columns) {
                for (int i=0; i<LabelKeys.Length; i++) Labels.Add(item.Key+"|"+LabelKeys[i],item.Value[i]);
                for (int i=0; i<Senses.Length; i++) {
                    int pos=LabelKeys.Length+i;
                    LineIndex.Add(item.Key+"|"+Senses[i]+"|"+Spelling(item.Value[pos].ToLowerInvariant()),pos);
                }
            }
        }
        internal static bool TryLine(string from,string to,string sense,string term,out string value) {
            string[] column;
            int pos;
            value=null;
            if (from==to || term.Contains("|") || !Columns.TryGetValue(to,out column) ||
                !LineIndex.TryGetValue(from+"|"+sense+"|"+Spelling(term),out pos)) return false;
            value=column[pos];
            return true;
        }
"""
cs += '        internal const string Revision = "'+registry['revision']+'";\n'
cs += '        internal const int Version = '+str(registry['version'])+';\n'
cs += '        internal static readonly Dictionary<string,LanguagePair> Pairs = new Dictionary<string,LanguagePair> {\n'
for p in registry['pairs']:
    cs += '            {"%(from)s|%(to)s", new LanguagePair("%(ui)s","%(text)s","%(ocr)s",%(modelBytes)d)},\n' % p
cs += '        };\n    }\n}\n'
(root/'unity/Expressions.cs').write_text(cs,encoding='utf8',newline='\n')

# Keep the native reader usable from its two existing Reader inputs. The small
# registry travels as Kotlin constants, independent of the optional model files.
def kotlin_string(value):
    return json.dumps(value, ensure_ascii=False).replace('$', r'\$')


def kotlin_map(name, mapping):
    pairs = (f'        {kotlin_string(k)} to {kotlin_string(v)},\n' for k,v in mapping.items())
    return f'    val {name} = mapOf(\n' + ''.join(pairs) + '    )\n'


kotlin = root / 'android/src/main/java/uz/vetka/wordbricks/connect/LanguageRules.kt'
kotlin.parent.mkdir(parents=True, exist_ok=True)
kt = header + 'package uz.vetka.wordbricks.connect\n\ninternal object LanguageRules {\n'
kt += kotlin_map("aliases", ALIASES) + kotlin_map("cardinal", CARDINAL) + kotlin_map("punctuation", PUNCTUATION)
kt += '    val homographs = mapOf<String, Set<String>>(\n'
for code, rule in rules.items():
    keys = rule.get("homographs", ())
    if keys:
        spellings = ', '.join(kotlin_string(term(labels[code][keys_for_term[0]])) for keys_for_term in keys)
        kt += f"        {kotlin_string(code)} to setOf({spellings}),\n"
kt += '    )\n}\n'
kotlin.write_text(kt, encoding='utf8', newline='\n')
