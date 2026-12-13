using System;
using System.IO;
using System.Threading.Tasks;
using WordBricks;

class Packs {
    static void Require(bool condition) { if (!condition) throw new Exception("Pack check failed"); }
    static void Main() { Test().GetAwaiter().GetResult(); }
    static async Task Test() {
        var root = "examples/packs/";
        var folder = Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString());
        var client = new Languages(File.ReadAllBytes(root+"manifest.json"), folder);
        int calls = 0;
        Func<string,Task<byte[]>> read = name => {
            calls++; Require(name == "en.json");
            return Task.FromResult(File.ReadAllBytes(root + name));
        };
        try {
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
            Console.WriteLine("PASS selected pack, cache, tamper, missing key, locale race");
        } finally { if (Directory.Exists(folder)) Directory.Delete(folder,true); }
    }
}
