// Optional offline engine. Run in a project with these exact npm dependencies.
// Only runtime files are exported. Language models are fetched by checksum on use.
import {cpSync,mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {join,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
const dest = process.argv[2];
if(!dest) throw Error('Pass the browser asset destination directory');
const root = dirname(fileURLToPath(import.meta.url));
const resolve = createRequire(join(process.cwd(),'package.json'));
mkdirSync(dest,{recursive:true});
for(const part of ['engine','expressions.mjs','local.mjs','engine.mjs','balloons.mjs','inscriptions.mjs','visual.mjs','surface.mjs','reader.mjs','edition.mjs','LICENSE','connect.mjs'])
  cpSync(join(root,part),join(dest,part),{recursive:true});
function install(name, version, files) {
  const pkg=resolve.resolve(name+'/package.json');
  if(JSON.parse(readFileSync(pkg)).version!==version) throw Error('Expected '+name+'@'+version);
  for(const path of files) cpSync(join(dirname(pkg),path),join(dest,'engine',path.split('/').at(-1)),{recursive:true});
}
install('@browsermt/bergamot-translator','0.4.9',['translator.js','worker']);
install('tesseract.js','6.0.1',['dist/tesseract.esm.min.js','dist/worker.min.js','dist/worker.min.js.LICENSE.txt','dist/tesseract.min.js.LICENSE.txt']);
install('tesseract.js-core','6.1.2',['tesseract-core-lstm.wasm.js']);
for (const lang of ['eng','rus','fra']) install('@tesseract.js-data/'+lang,'1.0.0',['4.0.0_best_int/'+lang+'.traineddata.gz']);

for (const name of ['translator.js','worker/translator-worker.js','tesseract.esm.min.js']) {
  const file=join(dest,'engine',name);
  writeFileSync(file,readFileSync(file,'utf8').replace(/[ \t]+(?=\r?\n)/g,''));
}
