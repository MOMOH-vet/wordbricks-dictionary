using System;
using System.IO;
using System.Threading.Tasks;
using WordBricks;

class Packs {
    static void Require(bool condition) { if (!condition) throw new Exception("Pack check failed"); }
    static void Main() { Localizer(); Test().GetAwaiter().GetResult(); }
    static void Localizer() {
        var data = File.ReadAllBytes("examples/reader.labels.json");
        const string digest = "3288c86a637f4b7066d9bd4a936073461d6d327677872bad924c7f28f9d74993";
        var labels = new SharedLabels(data, digest);
        Require(labels.Source == "ru");
        Require(labels.Read("profile","Выйти","zh-Hans") == "退出登录");
        Require(labels.Read("quit","Выйти","zh-Hans") == "退出游戏");
        Require(labels.Read("counter","Страница {page} из {total}","zh-Hans") == "第{page}页，共{total}页");
        Require(labels.Read("profile","Выйти","zh-Hant") == "Выйти");
        Require(labels.Read("profile","Уйти","en") == "Уйти");
        Require(labels.Read("profile","Выйти","en","catalog.47") == "Выйти");
        Require(labels.Read("castle","Замок","en",authored:"Fortress") == "Fortress");
        Require(labels.Read("lock","Замок","ru") == "Замок");
        Require(labels.Read("unknown","Замок","en") == "Замок");
        var invalid = System.Text.Encoding.UTF8.GetBytes(
            System.Text.Encoding.UTF8.GetString(data).Replace("{page}页","页"));
        try { new SharedLabels(invalid, digest); Require(false); }
        catch (InvalidDataException) {}
        try { new SharedLabels(invalid, Languages.Digest(invalid)); Require(false); }
        catch (InvalidDataException) {}
        Require(labels.Read("lock","Замок","en") == "Lock");
    }
    static async Task Test() {
        var gameIndex = File.ReadAllBytes(".work/game/wordbricks.game.json");
        int reads = 0;
        Func<string,byte[]> gameRead = name => {
            if (++reads == 1) Require(name == "wordbricks-en-ru-l5-d1.json");
            return File.ReadAllBytes(".work/game/" + name);
        };
        var level = GamePack.Load(gameIndex, "en-ru-l5-d1", gameRead);
        Require(reads == 1 && level.pairs.Length == 232 && level.pairs[0].translation == "актёр");
        Require(level.pairs[231].conceptId == "zebra" && level.sources.license.EndsWith("/by-sa/4.0/"));
        Require(GamePack.Load(gameIndex, "fr-uz", gameRead).pairs.Length == 2158);
        try {
            GamePack.Load(gameIndex, "en-ru-l5-d1", name => {
                var bytes = gameRead(name);
                bytes[0] ^= 1;
                return bytes;
            });
            throw new Exception("Accepted corrupt game bytes");
        } catch (InvalidDataException) {}
        try {
            GamePack.Load(gameIndex, "fr-en", gameRead);
            throw new Exception("Accepted unknown game pack");
        } catch (InvalidDataException) { Require(reads == 3); }
        var root = "examples/packs/";
        var folder = Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString());
        var client = new Languages(File.ReadAllBytes(root+"manifest.json"), folder);
        int calls = 0;
        Func<string,Task<byte[]>> read = name => {
            calls++; Require(name == "en.json");
            return Task.FromResult(File.ReadAllBytes(root + name));
        };
        try {
            var complete = new Languages(File.ReadAllBytes(".work/game/ui.json"), folder);
            Require(!await complete.Select("xx", name => {throw new Exception("Unexpected download");}));
            foreach (var code in new[]{"en","de","fr","ja","kk","uz","zh-Hans"}) {
                Require(await complete.Select(code, name => {throw new Exception("Unexpected download");}));
                Require(complete.Get("open","Открыть сундук")!="Открыть сундук");
                if(code=="zh-Hans") Require(complete.Get("file","Сохранить файл")=="保存文件");
                Require(complete.Get("level","Выбрать уровень")!="Выбрать уровень");
                Require(complete.Get("balance","У вас {count} монет").Contains("{count}"));
                Require(complete.Get("play","Играть")!="Играть");
                Require(complete.Get("file","Сохранить файл")!="Сохранить файл");
                Require(complete.Get("ask","Как туда добраться?")!="Как туда добраться?");
                Require(complete.Get("ask","Как туда добраться?!")=="Как туда добраться?!");
                Require(complete.Get("greeting","Привет, {Name}!").Contains("{Name}"));
                if(code=="ja") Require(complete.Get("page","Страница {Page} из {TOTAL}")=="全{TOTAL}ページ中{Page}ページ");
                if (code=="en") Require(complete.Get("open","Открыть сундук")=="Unlock chest");
            }
            Require(await client.Select("en", read));
            Require(client.Get("accountSettings","?") == "Account settings");
            Require(client.Get("unknown","Русский") == "Русский");
            Require(await client.Select("en", read) && calls == 1);
            Require(!await client.Select("fr", s => Task.FromResult(new byte[0])));
            Require(client.Get("ranking","Рейтинг") == "Рейтинг");
            Require(!await client.Select("../bad", read) && calls == 1);
            var slow = new TaskCompletionSource<byte[]>();
            var first = client.Select("fr", s => slow.Task);
            Require(await client.Select("uz", s => Task.FromResult(File.ReadAllBytes(root+s))));
            slow.SetResult(File.ReadAllBytes(root+"fr.json"));
            Require(!await first && client.Get("ranking","?") == "Reyting");
            Require(await client.Select("fr", s => Task.FromResult(File.ReadAllBytes(root+s))));
            Require(client.Get("ranking","?") == "Classement");
            var connected = new Languages(File.ReadAllBytes(".work/game/wordbricks.json"), folder);
            Require(connected.Source == "ru" && String.Join(",", connected.Locales) == "en,fr");
            Require(!await connected.Select("uz", read) && calls == 1);
            Require(await connected.Select("en", name => Task.FromResult(File.ReadAllBytes("catalog/v1/"+name))));
            Require(connected.Name("Шнырь") == "Shnyr" && connected.Text("Шнырь") == "Шнырь");
            Require(connected.Name("Пазузу") == "Pazuzu");
            Require(connected.Get("anyKey", "Играть") == "Play");
            Require(connected.Get("anyKey", "Новая игра") == "New game");
            Require(connected.Get("other", "Новая игра") == "New game");
            Require(connected.Text("Имя героя") == "Имя героя");
            Require(connected.Text("Лодка") == "Boat" && connected.Text("лодка") == "boat");
            Require(connected.Text("Лодка","Skiff") == "Skiff" && connected.Text("Играть","Start now") == "Start now");
            Require(connected.Text("Замок") == "Замок" && connected.Text("Лодка {n}") == "Лодка {n}");
            Require(connected.Get("doorLock","Замок") == "Lock" && connected.Get("mapCastle","Замок") == "Castle");
            Require(connected.Get("doorLock","Играть") == "Play" && connected.Get("nickname","Брыкля") == "Bryk");
            Require(connected.Text("Брыкля") == "Bryklia" && connected.Text("Брыкля","Mine") == "Mine");
            Require(connected.Text("Уровень {level}") == "Level {level}");
            Require(await connected.Select("en", s => { throw new Exception("offline"); }));
            Require(await connected.Select("ru") && connected.Text("Играть") == "Играть");
            Require(connected.Get("doorLock","Замок") == "Замок");
            if (Environment.GetEnvironmentVariable("WB_LIVE_PACK") == "1") {
                Require(await connected.Select("fr"));
                Require(connected.Text("Новая игра") == "Nouvelle partie");
            }
            var jp = new Languages(File.ReadAllBytes(".work/game/ja/wordbricks.json"), folder);
            Require(await jp.Select("kk", name => { throw new Exception("Offline"); }));
            Require(jp.Text("プレイ")=="Ойнау");
            foreach (string pair in new[]{"ru Играть","en Play","fr Jouer","uz Oʻynash","de Spielen","ja プレイ"}) {
                var values = pair.Split(' ');
                Require(await jp.Select(values[0],name => Task.FromResult(File.ReadAllBytes("catalog/v1/"+name))));
                Require(jp.Text("プレイ")==values[1] && jp.Text("未登録")=="未登録");
            }
            Console.WriteLine("PASS connected game, selected pack, cache, tamper, missing key, locale race");
        } finally { if (Directory.Exists(folder)) Directory.Delete(folder,true); }
    }
}
