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
    return device.Translate("Да","ru","en").Result=="OK"?0:2;
  }
}
