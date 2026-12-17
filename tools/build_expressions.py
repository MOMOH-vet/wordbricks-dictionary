"""Compile whole lines for each language direction. Never derive these from user documents."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1] / 'connect'
languages = ['ru', 'en', 'fr']
index = {}
for row in json.loads((root/'expressions.json').read_text(encoding='utf8')):
    if len(row) not in (3,4) or not all(isinstance(s,str) and s.strip() and '|' not in s for s in row):
        raise ValueError(row)
    for i,src in enumerate(languages):
        for j,dst in enumerate(languages):
            if i == j:
                continue
            key = '|'.join([src,dst,row[3] if len(row)==4 else '', ' '.join(row[i].split()).lower()])
            if key in index:
                raise ValueError(key)
            index[key] = row[j]

header = '// Generated from connect/expressions.json by tools/build_expressions.py\n'
literal = json.dumps(index,ensure_ascii=False,indent=2)
(root/'web/expressions.mjs').write_text(header+'export const expressions = '+literal+';\n',encoding='utf8')
(root/'flutter/lib/expressions.dart').write_text(header+'const expressions = '+literal.replace('$',r'\$')+';\n',encoding='utf8')
cs = '\n'.join('        {'+json.dumps([k,v],ensure_ascii=False)[1:-1]+'},' for k,v in index.items())
(root/'unity/Expressions.cs').write_text(header+'''using System.Collections.Generic;
namespace WordBricksConnect {
    internal static class Expressions {
        internal static readonly Dictionary<string,string> Rows = new Dictionary<string,string> {
'''+cs+'\n        };\n    }\n}\n',encoding='utf8')
