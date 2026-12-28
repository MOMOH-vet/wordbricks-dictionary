package uz.vetka.wordbricks.connect

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.Closeable
import java.io.IOException

/** Reuse one translator per screen or session. No network or background service. */
class WordBricksTranslator(context: Context) : Closeable {
    private val app = context.applicationContext
    private val dictionary by lazy { WordBricksCatalog.open(app.assets) }
    private val worker = WordBricksOffline(app)
    @Volatile private var closed = false

    /** Look up complete labels first. If no route is installed, keep the original. */
    suspend fun translate(
        text: String, from: String, to: String, interfaceText: Boolean = false,
    ): String = withContext(Dispatchers.Default) {
        if (closed || from == to || text.isBlank() || text.length > 8192) return@withContext text
        val source = WordBricksCatalog.language(from) ?: return@withContext text
        val target = WordBricksCatalog.language(to) ?: return@withContext text
        if (source == target) return@withContext text
        val match = try {
            dictionary.lookup(text, source, target)
        } catch (_: IOException) {
            null
        }
        if (closed) return@withContext text
        match ?: worker.translate(listOf(text), source, target, interfaceText)
            ?.singleOrNull()?.takeIf { it.isNotBlank() } ?: text
    }

    /** Drop the model between bursts of work, keeping the catalog ready. */
    suspend fun unload() = worker.unload()

    /** Call from the main thread when the session ends. */
    override fun close() {
        worker.close()
        closed = true
    }
}
