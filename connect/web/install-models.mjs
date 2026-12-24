// Optional offline engine. Run in a project with these exact npm dependencies.
// Only runtime files are exported. Language models are fetched by checksum on use.
import {cpSync,mkdirSync,readFileSync,writeFileSync} from 'node:fs';
import {join,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createRequire} from 'node:module';
import {createHash} from 'node:crypto';
const dest = process.argv[2];
if(!dest) throw Error('Pass the browser asset destination directory');
const root = dirname(fileURLToPath(import.meta.url));
const resolve = createRequire(join(process.cwd(),'package.json'));
mkdirSync(dest,{recursive:true});
for(const part of ['engine','expressions.mjs','local.mjs','engine.mjs','balloons.mjs','inscriptions.mjs','visual.mjs','surface.mjs','reader.mjs','edition.mjs','LICENSE','connect.mjs','author.mjs','scenes.mjs','text.mjs','languages.json'])
  cpSync(join(root,part),join(dest,part),{recursive:true});
function install(name, version, files, checksum) {
  const pkg=resolve.resolve(name+'/package.json');
  if(JSON.parse(readFileSync(pkg)).version!==version) throw Error('Expected '+name+'@'+version);
  for(const path of files) {
    const source=join(dirname(pkg),path);
    if(checksum && createHash('sha256').update(readFileSync(source)).digest('hex')!==checksum)
      throw Error('OCR model checksum mismatch: '+name);
    cpSync(source,join(dest,'engine',path.split('/').at(-1)),{recursive:true});
  }
}
install('@browsermt/bergamot-translator','0.4.9',['translator.js','worker']);
install('tesseract.js','6.0.1',['dist/tesseract.esm.min.js','dist/worker.min.js','dist/worker.min.js.LICENSE.txt','dist/tesseract.min.js.LICENSE.txt']);
install('tesseract.js-core','6.1.2',['tesseract-core-lstm.wasm.js']);
const dataHashes = {
  deu:'306c4280d0cbed46fbff727486bd43b92730181bae80f56941a091f363bdf28b',
  eng:'45b4cb346724ac1774f1c36f42f182b887bcdb28ebe63e6fff90ac41f3fcff91',
  fra:'d611139672b3752c7097e671e4a1d9209dfd37f2aeb081ef6487fba3351e9255',
  jpn:'2b63ebfbf1484de4a08ce53b29ef98a1c17658a93cbd38acb665d7d316d0be88',
  jpn_vert:'3a4f4df8df8f50f3389fe0da10502effced38faef763d8e540142bdc9b770308',
  kaz:'3c93708c240722194d473931c097e09f02510fe8b7593fa0c33ceb90ee87095a',
  rus:'f51f5edc992249ff9b70a227b22f242dfa47b2b1bbc7ae0ea74908640c101f6a',
  uzb:'16d7f4a0af8722227ea447c99a2159f1a186af137c392ff8caeb69f2d4ceee20',
};
const registry=JSON.parse(readFileSync(join(root,'languages.json')));
const profiles=new Map(registry.languages.map(row=>[row.code,row.ocr]));
const choices=process.argv[3]??'--ocr=ru,en,fr';
if(!choices.startsWith('--ocr=') || process.argv.length>4) throw Error('Specify --ocr='+[...profiles.keys()].join(','));
for(const code of new Set(choices.slice(6).split(','))) {
  if(!profiles.has(code)) throw Error('Unknown OCR code: '+code);
  for(const lang of profiles.get(code)) {
    if(!Object.hasOwn(dataHashes,lang)) throw Error('Missing checksum: '+lang);
    install('@tesseract.js-data/'+lang,'1.0.0',['4.0.0_best_int/'+lang+'.traineddata.gz'],dataHashes[lang]);
  }
}

for (const name of ['translator.js','worker/translator-worker.js','tesseract.esm.min.js']) {
  const file=join(dest,'engine',name);
  writeFileSync(file,readFileSync(file,'utf8').replace(/[ \t]+(?=\r?\n)/g,''));
}
