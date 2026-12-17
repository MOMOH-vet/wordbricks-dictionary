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
    return device.Translate("Да","ru","en").Result=="OK"?0:2;
  }
}
