package uz.vetka.wordbricks.connect

import android.content.res.AssetManager
import java.io.Reader
import java.util.Locale

/** Immutable, session-independent index of complete lines. Never stores a caller's text. */
class WordBricksCatalog internal constructor(catalog: Reader, overrides: Reader) {
    private val languages: List<String>
    private val index = mutableMapOf<String, MutableMap<String, List<String>>>()
    private val shortcuts = mutableMapOf<String, String?>()
    private val scanLabels = mutableMapOf<String, String?>()
    private val enRu = mutableMapOf<String, String>()
    private val game = mutableMapOf<String, String>()
    private val business = mutableMapOf<String, String>()
    private val patterns = mutableMapOf<Pair<String, String>, List<String>>()

    init {
        val rows = catalog.buffered()
        languages = rows.readLine().split('\t')
        require("en" in languages && languages.distinct().size == languages.size)
        for (code in languages) index[code] = hashMapOf()
        val ambiguous = mutableSetOf<Pair<String, String>>()
        rows.forEachLine { line ->
            val terms = line.split('\t')
            require(terms.size == languages.size)
            terms.forEachIndexed { i, label ->
                val code = languages[i]
                if (label.isNotBlank()) {
                    val term = key(label)
                    if ('#' in term || '{' in term && SLOT.containsMatchIn(term)) {
                        term.split('|').forEach {
                            patterns.putIfAbsent(code to SLOT.replace(it, "#"), terms)
                        }
                    } else {
                        val old = index.getValue(code).putIfAbsent(term, terms)
                        if (old != null && old != terms && term in LanguageRules.homographs[code].orEmpty()) {
                            ambiguous.add(code to term)
                        }
                    }
                }
            }
        }
        // Exact UI entries precede headwords. Only a conflict between
        // reviewed UI meanings prevents reverse lookup of a bare label.
        ambiguous.forEach { (code, term) -> index.getValue(code).remove(term) }
        overrides.forEachLine { line ->
            // English, Russian, optional context, optional German and French.
            // Shorter two-column dictionaries remain valid.
            val fields = line.split('\t')
            require(fields.size in 2..3 || fields.size == 5 && fields[2].isEmpty() &&
                fields[3].isNotBlank() && fields[4].isNotBlank())
            val en = key(fields[0])
            val ru = fields[1]
            if (fields.size == 5) {
                val base = index.getValue("en")[en]
                val terms = languages.mapIndexed { i, code ->
                    when (code) {
                        "en" -> fields[0]
                        "ru" -> ru
                        "de" -> fields[3]
                        "fr" -> fields[4]
                        else -> base?.get(i).orEmpty()
                    }
                }
                index.getValue("en")[en] = terms
                // A reverse spelling can have an established translation of its
                // own (e.g. "Back" and "Go back" both map to "Zurück").
                for (code in listOf("de", "fr", "ru")) {
                    if (code !in index) continue
                    val original = terms[languages.indexOf(code)]
                    index.getValue(code).putIfAbsent(key(original), terms)
                }
            }
            if (SLOT.containsMatchIn(en)) {
                val terms = languages.map { when (it) { "en" -> en; "ru" -> ru; else -> "" } }
                patterns["en-ru" to SLOT.replace(en, "#")] = terms
            } else {
                val table = when (fields.getOrNull(2)) {
                    "game" -> game
                    "business" -> business
                    else -> enRu
                }
                require(table.put(en, ru) == null)
            }
        }
        // Repair OCR word-breaks only where joining produces a unique complete label.
        for (term in index.getValue("en").keys + enRu.keys + game.keys) {
            if (term.length !in 5..55) continue
            val joined = term.replace(" ", "")
            if (joined.length >= 5 && joined.all { it in 'a'..'z' } && ('l' in joined || 'i' in joined)) {
                val id = joined.replace('i', 'l')
                if (id !in scanLabels) scanLabels[id] = term
                else if (scanLabels[id] != term) scanLabels[id] = null
            }
            val other = shortcuts[joined]
            if (joined !in shortcuts) shortcuts[joined] = term
            else if (other != null && other != term && (term !in enRu || enRu[other] != enRu[term])) {
                shortcuts[joined] = null
            }
        }
    }

    /**
     * Optional repair for OCR input only. A capital I and a lower-case L can
     * share a glyph. Require an unambiguous, whole UI label and a single change.
     * Excludes numbers, names, unknown phrases, and ordinary catalog lookups.
     */
    fun repairEnglishLabel(text: String): String? {
        if (text.length !in 5..55 || hasWord(text, "en")) return null
        val lower = key(text)
        val id = lower.replace(" ", "")
        val candidate = scanLabels[id.replace('i', 'l')] ?: return null
        if (candidate !in enRu && candidate !in game && ' ' !in candidate) return null
        val joined = candidate.replace(" ", "")
        if (joined.indices.count { id[it] != joined[it] } != 1) return null
        return if (text.any(Char::isLowerCase)) candidate else candidate.uppercase(Locale.ROOT)
    }

    // An explicitly supplied reader can have its own language columns.
    private fun columnCode(tag: String) = if (tag in index) tag else language(tag)

    fun hasWord(text: String, language: String): Boolean {
        val word = key(text)
        val tag = columnCode(language) ?: return false
        return (tag == "en" && (word in enRu || word in game)) ||
            index[tag]?.containsKey(word) == true
    }

    /** Guess an individual label from its script and unambiguous vocabulary. */
    fun detect(text: String, candidates: Set<String>, fallback: String? = null): String? {
        if ("ja" in candidates && JAPANESE.containsMatchIn(text)) return "ja"
        val normalized = key(text)
        // Russian and Kazakh both use Cyrillic. Shared words need a hint,
        // and many Kazakh UI labels contain no distinctive letters at all.
        if (KAZAKH.containsMatchIn(normalized)) return "kk".takeIf { it in candidates }
        if ("ru" in candidates && "kk" !in candidates && CYRILLIC.containsMatchIn(text)) return "ru"
        val exact = candidates.filter { hasWord(normalized, it) }
        if (exact.size == 1) return exact[0]
        val tokens = WORD.findAll(normalized).map { it.value }.take(48).toList()
        if (tokens.isNotEmpty()) {
            val votes = candidates.map { code ->
                val words = index[code] ?: emptyMap()
                var weight = tokens.sumOf { if (it in words || it in COMMON[code].orEmpty()) it.length.coerceAtMost(6) else 0 }
                if (code == "fr" && FRENCH.containsMatchIn(normalized)) weight += 4
                if (code == "de" && GERMAN.containsMatchIn(normalized)) weight += 4
                code to weight
            }.sortedByDescending { it.second }
            if (votes.isNotEmpty() && votes.first().second >= (votes.getOrNull(1)?.second ?: 0) + 2) {
                return votes.first().first
            }
        }
        return fallback?.takeIf { it in candidates }
    }

    fun lookup(
        text: String, from: String, to: String, gameContext: Boolean = false, businessCards: Boolean = false,
    ): String? {
        val source = columnCode(from) ?: return null
        val target = columnCode(to) ?: return null
        return lookupExact(text, source, target, gameContext, businessCards)
    }

    private fun lookupExact(
        text: String, from: String, to: String, gameContext: Boolean, businessCards: Boolean,
    ): String? {
        if (from == to || text.isBlank() || text.length > 1024) return null
        val column = languages.indexOf(to)
        val terms = index[from] ?: return null
        if (column < 0) return null
        val label = key(text)
        fun match(raw: String): String? {
            if (from == "en" && to == "ru") {
                if (businessCards) business[raw]?.let { return it }
                if (gameContext) game[raw]?.let { return it }
                enRu[raw]?.let { return it }
            }
            terms[raw]?.get(column)?.takeIf { it.isNotEmpty() }?.let { return it }
            if (raw.any(Char::isDigit)) {
                val numbers = NUMBER.findAll(raw).map { it.value }.toList()
                val form = NUMBER.replace(raw, "#")
                val row = patterns["$from-$to" to form] ?: patterns[from to form] ?: return null
                val count = numbers.firstOrNull()?.toIntOrNull() ?: return null
                val template = row[column].split('|')
                val rule = LanguageRules.cardinal[to]
                val variant = when {
                    template.size == 1 -> 0
                    rule == "oneFewMany" && count % 100 in 11..14 -> 2
                    rule == "oneFewMany" && count % 10 == 1 -> 0
                    rule == "oneFewMany" && count % 10 in 2..4 -> 1
                    rule == "oneFewMany" -> 2
                    count == 1 || rule == "zeroOne" && count == 0 -> 0
                    else -> 1
                }
                val sourceSlots = SLOT.findAll(row[languages.indexOf(from)]).map { it.value }.toList()
                if (sourceSlots.size != numbers.size && !(sourceSlots.isEmpty() && numbers.size == 1)) return null
                val result = template.getOrNull(variant)?.takeIf { it.isNotEmpty() } ?: return null
                if (sourceSlots.isEmpty()) return result.replace("#", numbers.first())
                val values = sourceSlots.zip(numbers).toMap()
                if (SLOT.findAll(result).any { it.value !in values }) return null
                return SLOT.replace(result) { values.getValue(it.value) }
            }
            if (from == "en" && (' ' in raw || text.all { !it.isLetter() || it.isUpperCase() })) {
                val repaired = shortcuts[raw.replace(" ", "")] ?: return null
                if (repaired != raw) {
                    if (to == "ru") enRu[repaired]?.let { return it }
                    return terms[repaired]?.get(column)?.takeIf { it.isNotEmpty() }
                }
            }
            return null
        }
        match(label)?.let { return it }
        val body = label.trimEnd { it in endMarks }.trimEnd()
        if (body.isEmpty() || body == label) return null
        val result = match(body) ?: return null
        val suffix = text.trim().takeLast(label.length - body.length)
        val punctuation = LanguageRules.punctuation[to] ?: return result + suffix
        return result + suffix.map { mark ->
            val slot = punctuationIndex[mark]
            if (slot == null) mark else punctuation[slot]
        }.joinToString("")
    }

    companion object {
        private val region = Regex("([a-z]{2,3}(?:-[a-z]{4})?)-(?:[a-z]{2}|[0-9]{3})")
        private val punctuationIndex = LanguageRules.punctuation.values.flatMap { marks ->
            marks.mapIndexed { i, mark -> mark to i }
        }.toMap()
        private val endMarks = punctuationIndex.keys + setOf(':', '…')

        internal fun language(value: String): String? {
            val tag = value.lowercase(Locale.ROOT).replace('_', '-')
            return LanguageRules.aliases[tag]
                ?: region.matchEntire(tag)?.let { LanguageRules.aliases[it.groupValues[1]] }
        }

        private val SLOT = Regex("\\{[a-zA-Z][a-zA-Z0-9_]*\\}")
        private val NUMBER = Regex("[0-9]{1,9}")
        private val WORD = Regex("\\p{L}{2,}")
        private val CYRILLIC = Regex("[А-Яа-яЁё]")
        private val KAZAKH = Regex("[әғқңөұүһі]")
        private val JAPANESE = Regex("[ぁ-んァ-ヶ]")
        private val GERMAN = Regex("[äöüß]")
        private val FRENCH = Regex("[àâæéèêëîïôœùûç]")
        private val COMMON = mapOf(
            "en" to "an the is and that this with to for from your can of please only has will be you in not no".split(' '),
            "de" to "der die das ein eine und sind ist du auf für bitte von den zu werden ihre nicht oder mit".split(' '),
            "fr" to "le les la des aux une pour est dans sur vous votre avec et en du ne pas plus cette au".split(' '),
        )
        private val SPACE = Regex("\\s+")
        fun key(text: String): String {
            val value = text.lowercase(Locale.ROOT).replace('’', '\'').replace('‘', '\'')
                .replace('ʼ', '\'').replace('ʻ', '\'').replace('\u00a0', ' ').replace('‑', '-').trim()
            return if ("  " in value || '\n' in value || '\t' in value) value.replace(SPACE, " ") else value
        }

        /** Call once on a worker thread. */
        fun open(assets: AssetManager): WordBricksCatalog =
            assets.open("wordbricks/catalog.tsv").bufferedReader().use { labels ->
                assets.open("wordbricks/interface.tsv").bufferedReader().use { overrides ->
                    WordBricksCatalog(labels, overrides)
                }
            }

        /** Load the same offline index from a verified pair of UTF-8 tables. Consumes both readers. */
        fun fromReaders(labels: Reader, overrides: Reader): WordBricksCatalog =
            labels.use { overrides.use { WordBricksCatalog(labels, overrides) } }
    }
}
