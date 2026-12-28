package uz.vetka.wordbricks.connect

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.File

class WordBricksCatalogTest {
    private val assets = File("src/main/assets/wordbricks")
    private val catalog = WordBricksCatalog(
        assets.resolve("catalog.tsv").bufferedReader(), assets.resolve("interface.tsv").bufferedReader(),
    )

    @Test fun usesExactLabelsBeforeHeadwords() {
        assertEquals("Назад", catalog.lookup("BACK", "en", "ru"))
        assertEquals("Нажать", catalog.lookup("Tap", "en", "ru"))
        assertEquals("Свиток призыва", catalog.lookup("Summon Scroll", "en", "ru"))
        assertEquals("Скачать счёт", catalog.lookup("Download invoice", "en", "ru"))
        assertEquals("Платёж отклонён", catalog.lookup("Payment declined", "en", "ru"))
        assertEquals("Автопополнение выключено", catalog.lookup("Auto-reload is OFF", "en", "ru"))
        assertEquals("Свиток", catalog.lookup("Scroll", "en", "ru", gameContext = true))
        assertEquals("Прокрутить", catalog.lookup("Scroll", "en", "ru"))
        assertEquals("Боевой пропуск", catalog.lookup("BATTLEPA SS", "en", "ru"))
        assertEquals("Магазин", catalog.lookup("Store", "en", "ru"))
        assertEquals("Аккаунт", catalog.lookup("Account", "en", "ru"))
        assertEquals("Привет, мир!", catalog.lookup("Hello, world!", "en", "ru"))
        assertNull(catalog.lookup("Settings", "en", "en"))
        assertNull(catalog.lookup("Settings", "en", "xx"))
        assertNull(catalog.lookup("An entirely new label", "en", "ru"))
    }

    @Test fun recognizesGameObjectsWithoutRewritingOtherSenses() {
        assertEquals("Откройте сундук и получите награду.", InterfaceTerms.resolve(
            "Open the chest and get your reward.", "Откройте сумку и получите награду."))
        assertEquals("Разблокировать сундук, чтобы получить больше ключей.", InterfaceTerms.resolve(
            "Unlock the chest to get more keys.", "Разблокировать грудь, чтобы получить больше ключей."))
        assertEquals("Собирайте награды из сундука.", InterfaceTerms.resolve(
            "Collect rewards from the chest.", "Собирайте награды с груди."))
        val unchanged = "Откройте сумку."
        for (line in listOf("Open your bag to get a reward.", "Open the chest and put the gems in a bag.",
            "Open the chest in the surgery tutorial.", "Chest pain after battle.", "Open both chests for rewards.",
            "Open the chest. Then open the next chest to collect your rewards.")) {
            assertEquals(unchanged, InterfaceTerms.resolve(line, unchanged))
        }
        val ambiguous = "Откройте сумку. Откройте сумку."
        assertEquals(ambiguous, InterfaceTerms.resolve("Open the chest to get a reward.", ambiguous))
    }

    @Test fun selectedColumnsCanUseTheMultilingualGlossary() {
        val small = WordBricksCatalog.fromReaders("en\tru\n".reader(),
            "Close\tЗакрыть\t\tSchließen\tFermer\n".reader())
        assertEquals("Закрыть", small.lookup("Close", "en", "ru"))
        assertNull(small.lookup("Close", "en", "de"))
    }

    @Test fun resolvesScriptsAndKeepsUiPrecedenceWithoutPickingAnAmbiguousMeaning() {
        assertEquals("Edit", catalog.lookup("编辑", "zh-Hans", "en"))
        assertEquals("Category", catalog.lookup("类别", "zh_CN", "en-GB"))
        assertEquals("添加到收藏", catalog.lookup("Add to favorites", "en", "zh-Hans-US"))
        assertEquals("添加到收藏！", catalog.lookup("Add to favorites!", "en", "zh-SG"))
        assertNull(catalog.lookup("文件", "zh-Hans", "en"))
        assertNull(catalog.lookup("编辑", "zh-Hant-TW", "en"))
        assertNull(catalog.lookup("Edit", "en", "zh"))
        assertNull(catalog.lookup("Edit", "en", "uz-Cyrl"))
    }

    @Test fun selectsNumericFormsAndPreservesNumbers() {
        assertEquals("全38ページ中7ページ", catalog.lookup("Page 7 of 38", "en", "ja"))
        assertEquals("Страница 7 из 38", catalog.lookup("全38ページ中7ページ", "ja", "ru"))
        assertEquals("Уровень 32", catalog.lookup("Level 32", "en", "ru"))
        assertEquals("Собери 21 ключ", catalog.lookup("Collect 21 keys", "en", "ru"))
        assertEquals("Собери 22 ключа", catalog.lookup("Collect 22 keys", "en", "ru"))
        assertEquals("Собери 11 ключей!", catalog.lookup("Collect 11 keys!", "en", "ru"))
        assertEquals("Награды уровня 12", catalog.lookup("Level 12 rewards", "en", "ru"))
        assertNull(catalog.lookup("Level 7 and 8", "en", "ru"))
    }

    @Test fun readsEveryLanguageAndDoesNotAssumeAllCyrillicIsRussian() {
        val labels = mapOf("ru" to "Настройки", "en" to "Settings", "de" to "Einstellungen",
            "fr" to "Paramètres", "ja" to "設定", "kk" to "Баптаулар", "uz" to "Sozlamalar", "zh-Hans" to "设置")
        for ((from, text) in labels) {
            assertEquals(from, catalog.detect(text, labels.keys))
            for ((to, expected) in labels) if (from != to) {
                assertEquals("$from -> $to", expected, catalog.lookup(text, from, to))
            }
        }
        assertEquals("kk", catalog.detect("Жаңа тапсырма", labels.keys))
        assertNull(catalog.detect("Файл", labels.keys))
        assertEquals("kk", catalog.detect("Файл", labels.keys, "kk"))
        assertEquals("文件", catalog.lookup("Files", "en", "zh-Hans"))
        assertEquals("文件", catalog.lookup("File", "en", "zh-Hans"))
        assertNull(catalog.lookup("文件", "zh-Hans", "en"))
        assertNull(catalog.lookup("消息", "zh-Hans", "en"))
        assertEquals("第7页，共38页", catalog.lookup("Page 7 of 38", "en", "zh-Hans"))
        assertEquals("Page 7 of 38", catalog.lookup("第7页，共38页", "zh-Hans", "en"))
    }

    @Test fun repairsOnlyUnambiguousOcrLabels() {
        assertEquals("claim all", catalog.repairEnglishLabel("CIaim all"))
        assertEquals("claim all", catalog.repairEnglishLabel("Claim aIl"))
        assertNull(catalog.repairEnglishLabel("Claim all"))
        assertNull(catalog.repairEnglishLabel("Claim 1ll"))
        assertNull(catalog.repairEnglishLabel("Claim all prizes today"))
        assertNull(catalog.lookup("CIaim all", "en", "ru"))
    }

    @Test fun switchesLanguagesForTheSameFields() {
        val candidates = setOf("de", "fr", "en")
        assertEquals("de", catalog.detect("Einstellungen", candidates))
        assertEquals("fr", catalog.detect("Bonjour le monde", candidates))
        assertEquals("en", catalog.detect("Claim all", candidates))
        assertEquals("Настройки", catalog.lookup("Einstellungen", "de", "ru"))
        assertEquals("Einstellungen", catalog.lookup("Settings", "en", "de"))
        assertEquals("Settings", catalog.lookup("Настройки", "ru", "en"))
        assertEquals("Identität wird geprüft", catalog.lookup("Identity in review", "en", "de"))
        assertEquals("Recharge automatique désactivée", catalog.lookup("Auto-reload is OFF", "en", "fr"))
        assertEquals("Назад", catalog.lookup("Zurück", "de", "ru"))
        assertEquals("Скачать счёт", catalog.lookup("Télécharger la facture", "fr", "ru"))
        assertEquals("Solde disponible", catalog.lookup("Verfügbares Guthaben", "de", "fr"))
        assertEquals("ru", catalog.detect("Скачать счёт", setOf("ru", "en")))
    }
}
