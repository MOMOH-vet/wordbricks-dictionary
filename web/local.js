const find = id => document.getElementById(id);
const originals=['雨が降ってきた。','待って！','一緒に行こう。'];
const languages=['ru','en','fr','uz','de'];
let current=0;

function render() {
  const lang=find('locale').value;
  const ui=find('interface').checked?lang:'ja';
  const target=find('content').checked ? lang : 'ja';
  const source=originals[current];
  const translated=target==='ja'?source:expression(source,'ja',target);
  find('back').textContent=label('30',ui,'戻る');
  find('next').textContent=label('31',ui,'進む');
  find('turn').lang=ui;
  find('page').textContent=(current+1)+' / '+originals.length;
  find('back').disabled=current===0;
  find('next').disabled=current===originals.length-1;
  find('line').textContent=translated??source;
  find('line').lang=translated?target:'ja';
  find('original').textContent=source;
  find('stage').setAttribute('data-frame',String(current));
  find('summary').textContent=target==='ja'?'Японский оригинал':translated?'Готовый перевод':'Сохранён оригинал';
}
for(const id of ['locale','interface','content']) find(id).addEventListener('change',render);
find('back').addEventListener('click',()=>{if(current>0) {current--;render()}});
find('next').addEventListener('click',()=>{if(current<originals.length-1) {current++;render()}});
render();
