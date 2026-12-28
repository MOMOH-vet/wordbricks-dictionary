#include "WordBricksLanguages.h"
#define WordBricks Japanese
#include "../ja/Source/WordBricksLanguages.h"
#undef WordBricks
#include <cassert>
#include <iostream>
int main() {
    Japanese::Languages jp;
    assert(jp.Select("ru") && jp.Text("プレイ") == "Играть" && jp.Text("未登録") == "未登録");
    assert(jp.Select("de") && jp.Text("レベル {level}") == "Level {level}");
    assert(jp.Select("zh-Hans") && jp.Text("プレイ") == "开始游戏");
    assert(jp.Select("kk") && jp.Text("プレイ") == "Ойнау");
    assert(jp.Select("ja") && jp.Text("プレイ") == "プレイ");
    WordBricks::Languages ui;
    assert(ui.Locales[0] == "ru" && ui.Locales[1] == "en");
    assert(ui.Select("en") && ui.Text("Играть") == "Play");
    assert(ui.Name("Шнырь") == "Shnyr" && ui.Text("Шнырь") == "Шнырь");
    assert(ui.Name("Пазузу") == "Pazuzu");
    assert(ui.Text("Новая игра") == "New game");
    assert(ui.Text("Лодка") == "Boat" && ui.Text("лодка") == "boat");
    assert(ui.Text("Лодка", "Skiff") == "Skiff" && ui.Text("Играть", "Start now") == "Start now");
    assert(ui.Text("Замок") == "Замок" && ui.Text("Лодка {n}") == "Лодка {n}");
    assert(ui.Get("doorLock", "Замок") == "Lock" && ui.Get("mapCastle", "Замок") == "Castle");
    assert(ui.Get("doorLock", "Играть") == "Play" && ui.Get("nickname", "Брыкля") == "Bryk");
    assert(ui.Text("Брыкля") == "Bryklia" && ui.Text("Брыкля", "Mine") == "Mine");
    assert(ui.Select("fr") && ui.Text("Играть") == "Jouer");
    assert(ui.Get("doorLock", "Замок") == "Замок");
    assert(ui.Text("Абракадабра") == "Абракадабра");
    assert(!ui.Select("uz") && ui.Text("Играть") == "Играть");
    std::cout << "PASS portable C++17, new phrases, language selection, fallback\n";
}
