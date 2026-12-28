using WordBricksConnect;
class Contract {
  static int Main() {
    var pack = new Pack {format="wordbricks.content.v1",documentId="book",locale="en",
      entries=new[]{new Entry{id="a",revision="r",approved=true,text="Hello"}}};
    if(pack.Read("book","en","a","r","Hi")!="Hello" || pack.Read("book","en","a","new","Hi")!="Hi")return 1;
    var device=new LocalTranslator {Device=(text,from,to,context)=>System.Threading.Tasks.Task.FromResult("OK")};
    if(device.Translate("Привет, мир!","ru","en").Result!="Hello, world!" || device.Translate("Мир","ru","en","ceasefire").Result!="Peace")return 3;
    if(device.Translate("Мир","ru","en",before:"Война окончена").Result!="Peace" ||
       device.Translate("Замок","ru","en",after:"Где ключ?").Result!="Lock" ||
       device.Translate("Замок","ru","en",after:"Рыцари!").Result!="Castle" ||
       device.Translate("Мир","ru","en",before:"Планета",after:"Война").Result!="OK" ||
       device.Translate("Мир","ru","en",authored:"Gaia",before:"Война").Result!="Gaia")return 4;
    if(device.Translate("危ない！","ja","en").Result!="Watch out!" ||
       device.Translate("はし","ja","ru",before:"川を渡ろう。").Result!="Мост" ||
       device.Translate("はし","ja","ru",after:"ご飯を食べよう。").Result!="Палочки для еды" ||
       device.Translate("はし","ja","ru",before:"川を渡ろう。",after:"ご飯を食べよう。").Result!="OK")return 5;
    var settings=new ContentSettings {format="wordbricks.connect.v1",platform="Unity",source="ja",languages=new[]{"en","ru"}};
    pack.source="ja";
    if(!settings.Supports("en") || settings.Supports("de") ||
       settings.Read(pack,"book","en","a","r","Hi")!="Hello") return 6;
    settings.languages=new[]{"en","en"};
    if(settings.Supports("en"))return 7;
    settings.source="ru";
    settings.languages=new[]{"de","ja","kk","uz"};
    const string key="hero/🔑", words="Собери три ключа, Алиса!";
    string[] names={"Алиса"};
    var local=new LocalTranslator();
    if(local.TranslateText("Сохранить файл","zh-Hans","ru").Result.text!="保存文件" ||
       local.TranslateText("保存文件","ru","zh_CN").Result.text!="Сохранить файл" ||
       local.TranslateText("Add to favorites","zh-Hans-US","en").Result.text!="添加到收藏" ||
       LocalTranslator.Pair("uz-Latn-UZ","zh-SG")==null ||
       LocalTranslator.Pair("uz-Cyrl-UZ","ru")!=null ||
       LocalTranslator.Pair("zh-Hant-CN","ru")!=null ||
       local.TranslateText("消息","en","zh-Hans").Result.status!="unavailable" ||
       local.TranslateText("Собери три ключа!","zh-Hans","ru").Result.text!="收集3把钥匙！" ||
       local.TranslateText("收集3把钥匙！","ru","zh-Hans").Result.text!="Собери 3 ключа!")return 32;
    if(local.TranslateText("Страница {Page} из {TOTAL}","ja","ru").Result.text!="全{TOTAL}ページ中{Page}ページ" ||
       local.TranslateText("全{TOTAL}ページ中{Page}ページ","ru","ja").Result.text!="Страница {Page} из {TOTAL}" ||
       local.TranslateText("Сохранить файл","kk","ru").Result.text!="Файлды сақтау" ||
       local.TranslateText("Позвони Алия завтра","kk","ru",new[]{"Алия"}).Result.status!="unavailable" ||
       local.Translate("Как туда добраться?","ru","ja").Result!="そこへはどう行けばいいですか？" ||
       local.Translate("Welcome, {Name}!","en","de").Result!="Willkommen, {Name}!" ||
       local.Translate("Let's walk.","en","kk").Result!="Жаяу барайық.")return 31;
    if(local.TranslateText("У вас {Count} монет","de","ru").Result.text!="Münzen: {Count}" ||
       local.Translate("У вас {Count} монет","ru","en").Result!="Coins: {Count}")return 24;
    if(local.TranslateText("У вас {count} монет","de","ru",names).Result.text!="Münzen: {count}" ||
       local.TranslateText("Ваш ход","de","ru",new[]{"Ход"}).Result.text!="Ваш ход")return 20;
    var rows=local.PrepareText(settings,words,key,names).Result;
    if(rows.Count!=4 || rows["de"].text!="Sammle 3 Schlüssel, Алиса!" ||
       rows["kk"].text!="3 кілт жина, Алиса!" || rows["uz"].text!="3 ta kalit to‘pla, Алиса!" ||
       rows["ja"].text!="鍵を3個集める、 Алиса!" || rows["de"].status!="draft" ||
       rows["de"].revision!="faed55c2b435cfcf9de78e8e61391b6a3be964c7f678cee84e6dc87d60d3138e")return 8;
    if(rows["de"].Read(settings,"de",key,words)!=words) return 9;
    rows["de"]=rows["de"].Edit("Sammle drei Schlüssel, Алиса!").Approve();
    var revised=local.PrepareText(settings,"Собери четыре ключа, Алиса!",key,names,rows).Result;
    var same=local.PrepareText(settings,words,key,names,rows).Result;
    if(same["de"].Read(settings,"de",key,words)!=rows["de"].text ||
       same["de"].Read(settings,"de","other",words)!=words ||
       revised["de"].text!=rows["de"].text || revised["de"].approved || revised["de"].status!="review")return 10;
    rows["de"].text="changed";
    if(rows["de"].Read(settings,"de",key,words)!=words ||
       LocalTranslator.NativeName("kk-KZ")!="Қазақша" || LocalTranslator.Pair("ru","kk").modelBytes!=0 ||
       LocalTranslator.Pair("ru","ja").text!="via-en" || LocalTranslator.Pair("ru","de").modelBytes==0 ||
       LocalTranslator.DetectSource("Привет, hello!")!=null || LocalTranslator.DetectSource("Сәлем, әлем!")!="kk")return 11;
    if(local.TranslateText("You have 21 coins","ru","en").Result.text!="У вас 21 монета" ||
       local.TranslateText("You have 112 coins","ru","en").Result.text!="У вас 112 монет" ||
       local.TranslateText("Фраза отсутствует","uz","ru").Result.status!="unavailable")return 12;
    string sent="";
    const string special="Алия, A+B, @handle, +7 (701) 123-45-67, a.b+tag@example.kz, https://example.kz/abc {name} %1$@ %.2f %02d";
    local.Device=(text,from,to,context)=>{sent+=text;return System.Threading.Tasks.Task.FromResult("Шақыр");};
    var guarded=local.TranslateText("Позови "+special,"kk","ru",new[]{"Алия","A+B"}).Result;
    if(guarded.text!="Шақыр "+special || sent!="Позови")return 13;
    const string marked="<color=#00ff88>Собери 3 ключа</color> {0:N0}";
    var fields=new System.Collections.Generic.Dictionary<string,string>{
      {"game",marked},{"new","Секретный уровень башни"},{"same","Тот же"},{"missing","Без ответа"}
    };
    var plain=new LocalTranslator();
    int calls=0;
    plain.Device=(text,from,to,context)=>{
      calls++;
      return System.Threading.Tasks.Task.FromResult(text=="Секретный уровень башни"?"Geheime Turmetage":text=="Тот же"?text:null);
    };
    settings.languages=new[]{"de"};
    var batch=plain.PrepareTexts(settings,fields).Result;
    var stats=batch.coverage["de"];
    var objective=batch.rows["game"]["de"];
    if(calls!=3 || stats.fraction!=.5 || stats.library!=1 || stats.provider!=1 ||
       stats.original!=1 || stats.missing!=1 || objective.text!="<color=#00ff88>Sammle 3 Schlüssel</color> {0:N0}" ||
       objective.revision!="693af739e918f6da63aad200946f2d5c577fe5789ff9dff797acaaaa5d9caf51")return 14;
    if(objective.Approve().Read(settings,"de","game",marked)!=objective.text ||
       objective.Edit("Sammle").Approve().Read(settings,"de","game",marked)!=marked)return 15;
    batch.rows["game"]["de"]=objective.Approve();
    var archive=batch.ForReader(settings,fields);
    var game=archive.Open();
    if(archive.entries.Length!=1 || game.Read(settings,"de","game",marked)!=objective.text ||
       game.Read(settings,"de","new","Секретный уровень башни")!="Секретный уровень башни" ||
       game.Read(settings,"de","game","changed")!="changed" ||
       game.Read(settings,"kk","game",marked)!=marked) return 21;
    archive.entries[0].text="tampered";
    if(archive.Open().Read(settings,"de","game",marked)!=marked ||
       game.Read(settings,"de","game",marked)!=objective.text) return 22;
    archive.entries=new[]{archive.entries[0],archive.entries[0]};
    try {archive.Open();return 23;} catch(System.FormatException) {}
    var repeat=plain.PrepareTexts(settings,fields,previous:batch.ForEditing().Open().rows).Result;
    if(calls!=5 || repeat.coverage["de"].authored!=1 || repeat.coverage["de"].reused!=1)return 16;
    batch.rows["new"]["de"].text="Changed";
    var repaired=plain.PrepareTexts(settings,fields,previous:batch.rows).Result;
    if(calls!=8 || repaired.rows["new"]["de"].text!="Geheime Turmetage")return 17;
    var previous=batch.ForEditing().Open().rows;
    var subset=new System.Collections.Generic.Dictionary<string,string>{{"game",marked}};
    settings.languages=new[]{"ja"};
    var hidden=plain.PrepareTexts(settings,subset,previous:previous).Result;
    if(hidden.rows["game"].ContainsKey("de") || hidden.ForReader(settings,subset).entries.Length!=0)return 24;
    var saved=hidden.ForEditing(previous);
    previous["game"]["de"].text="changed after saving";
    settings.languages=new[]{"de"};
    var restored=plain.PrepareTexts(settings,subset,previous:saved.Open().rows).Result;
    if(!restored.rows["game"]["de"].approved || calls!=8)return 25;
    subset["game"]="Собери 4 ключа";
    var changed=plain.PrepareTexts(settings,subset,previous:saved.Open().rows).Result;
    if(changed.rows["game"]["de"].status!="review" || changed.rows["game"]["de"].approved || calls!=8)return 26;
    return device.Translate("Да","ru","en").Result=="OK"?0:2;
  }
}
