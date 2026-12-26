package uz.vetka.wordbricks.connect

import android.annotation.SuppressLint
import android.app.Application
import android.content.Context
import android.os.Looper
import android.util.Base64
import android.webkit.JavascriptInterface
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.Closeable
import java.io.InputStream
import java.util.concurrent.atomic.AtomicReference

/**
 * A private, unattached WebView hosts the same local WASM worker as WordBricks Flutter.
 * The host only sends base64 data. No source text, result or project content goes to a URL.
 * Runtime code and model weights are read from the signed application package.
 */
class WordBricksOffline(
    context: Context,
    private val onStage: (Stage) -> Unit = {},
) : Closeable {
    enum class Stage { OPENING, RUNTIME, WEIGHTS, READY, TRANSLATING }
    private val app = context.applicationContext as Application
    private val assets = app.assets
    private val mutex = Mutex()
    private var view: WebView? = null
    private var serial = 0
    private var workerLoads = 0
    private var active = emptyList<String>()
    private val resident = linkedSetOf<String>()
    private val pending = AtomicReference<Reply?>()
    private val transfer = AtomicReference<InputStream?>()
    private val local = AtomicReference<Asset?>()
    private var streamAssets = true
    @Volatile private var closed = false
    private val routes by lazy {
        val json = assets.open("wordbricks/routes.json").bufferedReader().use { JSONObject(it.readText()) }
        json.keys().asSequence().associateWith { pair ->
            val files = json.getJSONObject(pair)
            files.keys().asSequence().associateWith { slot ->
                files.getString(slot).also { check(it.matches(Regex("[a-f0-9]{64}"))) }
            }
        }
    }

    private data class Reply(val serial: Int, val value: CompletableDeferred<String?> = CompletableDeferred())
    private data class Asset(val address: String, val path: String)
    private class RendererLost : Exception()

    private fun route(from: String, to: String): List<String> = when {
        from == to || from.length != 2 || to.length != 2 -> emptyList()
        from + to in routes -> listOf(from + to)
        from + "en" in routes && "en" + to in routes -> listOf(from + "en", "en" + to)
        else -> emptyList()
    }

    fun hasModel(from: String, to: String): Boolean = route(from, to).isNotEmpty()

    private inner class Bridge {
        @JavascriptInterface
        fun postMessage(message: String) {
            val wait = pending.get() ?: return
            if (message.length > 256 * 1024) {
                wait.value.complete(null)
                return
            }
            val result = runCatching { JSONObject(message) }.getOrNull() ?: return
            if (result.optInt("id", -1) == wait.serial) wait.value.complete(result.opt("text") as? String)
        }

        // Worker-side sequential reads. JS cannot name or open files.
        @JavascriptInterface
        fun take(): String {
            val stream = transfer.get() ?: return ""
            val bytes = ByteArray(192 * 1024)
            return runCatching {
                val length = stream.read(bytes)
                if (length <= 0) "" else Base64.encodeToString(bytes, 0, length, Base64.NO_WRAP)
            }.getOrDefault("")
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private suspend fun start() {
        if (view != null) return
        onStage(Stage.OPENING)
        val page = withContext(Dispatchers.IO) {
            assets.open("wordbricks/bridge.html").bufferedReader().use { it.readText() }
        }
        check(!closed)
        val browser = WebView(app)
        view = browser
        browser.settings.apply {
            blockNetworkLoads = true
            allowContentAccess = false
            allowFileAccess = false
            domStorageEnabled = false
            cacheMode = WebSettings.LOAD_NO_CACHE
            javaScriptEnabled = true
        }
        browser.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = true
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
                // Synthetic origin, one fixed public asset at a time. Never use
                // a URL supplied by JS as a filename or fall back to the network.
                if (request.isForMainFrame && request.url.scheme == "data") return null
                if (request.isForMainFrame && request.url.toString() == ORIGIN) {
                    return WebResourceResponse("text/html", "utf-8", ByteArrayInputStream(page.toByteArray()))
                }
                val item = local.get()
                if (!closed && !request.isForMainFrame && request.method == "GET" &&
                    item != null && item.address == request.url.toString() && local.compareAndSet(item, null)) {
                    val input = runCatching { assets.open(item.path, android.content.res.AssetManager.ACCESS_STREAMING) }.getOrNull()
                    if (input != null) return WebResourceResponse("application/octet-stream", null,
                        200, "OK", mapOf("Cache-Control" to "no-store"), input)
                }
                return WebResourceResponse("text/plain", "utf-8", 403, "Blocked",
                    mapOf("Cache-Control" to "no-store"), ByteArrayInputStream(ByteArray(0)))
            }

            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                if (view === this@WordBricksOffline.view) releaseView(rendererLost = true)
                return true
            }
        }
        browser.addJavascriptInterface(Bridge(), "WordBricks")
        val ready = Reply(0)
        pending.set(ready)
        browser.loadDataWithBaseURL(ORIGIN, page, "text/html", "utf-8", null)
        check(ready.value.await() == "ready")
        pending.compareAndSet(ready, null)
    }

    private suspend fun command(action: String, data: String = ""): String {
        val reply = Reply(++serial)
        pending.set(reply)
        try {
            checkNotNull(view).evaluateJavascript("void command($serial,'$action','$data')", null)
            return checkNotNull(reply.value.await())
        } finally {
            pending.compareAndSet(reply, null)
        }
    }

    private suspend fun asset(slot: String, name: String) {
        require(slot in setOf("worker", "glue", "wasm", "model", "lex", "vocab", "srcvocab", "trgvocab"))
        if (streamAssets) {
            val reply = Reply(++serial)
            val address = ORIGIN + "input/" + reply.serial
            local.set(Asset(address, "wordbricks/$name"))
            pending.set(reply)
            try {
                checkNotNull(view).evaluateJavascript(
                    """(async function(){
                      try {
                        const response = await fetch('$address', {cache:'no-store',credentials:'omit',redirect:'error'});
                        if (!response.ok) throw Error();
                        const bytes = new Uint8Array(await response.arrayBuffer());
                        if (!bytes.length || bytes.length > 67108864) throw Error();
                        files['$slot'] = bytes;
                        send($serial,'ok');
                      } catch(e) {send($serial,null);}
                    })()""".trimIndent(), null,
                )
                if (reply.value.await() == "ok") return
                // Some old WebViews also disable synthetic requests when
                // blockNetworkLoads is true. Retain the bounded local bridge.
                streamAssets = false
            } finally {
                local.set(null)
                pending.compareAndSet(reply, null)
            }
        }
        val stream = assets.open("wordbricks/$name", android.content.res.AssetManager.ACCESS_STREAMING)
        stream.use {
            val length = it.available()
            check(length in 1..64 * 1024 * 1024)
            transfer.set(it)
            try {
                val reply = Reply(++serial)
                pending.set(reply)
                // A public asset is consumed off the Android main thread in bounded chunks.
                checkNotNull(view).evaluateJavascript(
                    """(function(){
                        try {
                          begin('$slot',$length);
                          while(offset < $length) {
                            const chunk = WordBricks.take();
                            if (!chunk) throw Error();
                            append('$slot',chunk);
                          }
                          send($serial,'ok');
                        } catch(e) { send($serial,null); }
                    })()""".trimIndent(), null,
                )
                check(reply.value.await() == "ok")
            } finally {
                pending.set(null)
                transfer.set(null)
            }
        }
    }

    private suspend fun load(legs: List<String>) {
        if (active == legs) return
        start()
        // Deleting a model cannot shrink the WASM heap. Bound its high-water
        // mark on small devices without restarting on repeated translations.
        if (workerLoads + legs.count { it !in resident } > MAX_MODEL_LOADS) {
            command("reset")
            clearModels()
        }
        if (resident.isEmpty()) {
            onStage(Stage.RUNTIME)
            asset("worker", "worker.js")
            asset("glue", "glue.js")
            asset("wasm", "translator.wasm")
            command("start")
        }
        // Two slots suffice for a pivot. Keep the shared second leg (e.g.
        // EN -> RU) when the first leg changes, and reuse the same WASM VM.
        val missing = legs.filterNot(resident::contains)
        if (missing.isNotEmpty()) onStage(Stage.WEIGHTS)
        while (resident.size + missing.size > 2) {
            val extra = resident.first { it !in legs }
            command("discard", extra)
            resident.remove(extra)
        }
        for (leg in missing) {
            for ((slot, file) in routes.getValue(leg)) asset(slot, file)
            command("leg", leg)
            workerLoads++
            resident.add(leg)
        }
        command("select", legs.joinToString(""))
        active = legs
        onStage(Stage.READY)
    }

    /** Up to two direct models share the local worker. An empty batch preloads the route. */
    suspend fun translate(
        texts: List<String>, from: String, to: String, interfaceText: Boolean = false,
    ): List<String>? {
        if (closed || texts.size > 32 || texts.any { it.isBlank() || it.length > 8192 } ||
            texts.sumOf { it.length } > 8192) return null
        val legs = route(from, to)
        if (legs.isEmpty()) return null
        val useUiTerms = interfaceText && from == "en" && to == "ru"
        val inputs = if (useUiTerms) texts.map(::interfacePrompt) else texts
        if (inputs.sumOf { it.length } > 8192) return null
        val encoded = Base64.encodeToString(JSONArray(inputs).toString().toByteArray(), Base64.NO_WRAP)
        return withContext(Dispatchers.Main.immediate) {
            mutex.withLock {
                if (closed) return@withLock null
                try {
                    val result = withTimeoutOrNull(25_000) {
                        suspend fun request(): String {
                            load(legs)
                            if (texts.isEmpty()) return "[]"
                            onStage(Stage.TRANSLATING)
                            return command("batch", encoded)
                        }
                        // Android may reclaim the renderer independently of our app.
                        // Retry only that failure once, within the original deadline.
                        val rows = JSONArray(try {
                            request()
                        } catch (lost: RendererLost) {
                            if (closed) throw lost
                            request()
                        })
                        check(rows.length() == texts.size)
                        List(rows.length()) { i ->
                            val draft = rows.getString(i).trim()
                            if (useUiTerms) InterfaceTerms.resolve(texts[i], draft) else draft
                        }
                    }
                    if (result == null) releaseView()
                    result
                } catch (cancel: CancellationException) {
                    releaseView()
                    throw cancel
                } catch (_: Exception) {
                    releaseView()
                    null
                }
            }
        }
    }

    // Disambiguate the tap gesture from a water tap or the verb "apply".
    // This mode is opt-in. Story text and the ordinary translator keep the input unchanged.
    private fun interfacePrompt(text: String): String =
        text.replace(Regex("""^Tap (?:a |an |the )(?=\p{L})"""), "Click on the ")
            .replace(Regex("""^Tap to (?=\p{L})"""), "Click to ")
            .replace(Regex("""(?i)\b(the|your) (choice|selection|preference) is kept\b"""), "$1 $2 is saved")
            // An explicit list following a noun frequently makes "такие как"
            // disagree with that noun. Use an invariant connector for lists.
            .replace(Regex(""", such as (?=[^.!?]{1,100}(?:, | or | and ))"""), ", including ")

    private fun clearModels() {
        active = emptyList()
        resident.clear()
        workerLoads = 0
    }

    private fun releaseView(rendererLost: Boolean = false) {
        val reply = pending.getAndSet(null)
        local.set(null)
        transfer.getAndSet(null)?.close()
        clearModels()
        val old = view
        view = null
        if (!rendererLost) old?.removeJavascriptInterface("WordBricks")
        old?.destroy()
        if (rendererLost) reply?.value?.completeExceptionally(RendererLost())
        else reply?.value?.complete(null)
    }

    /** Free the model worker without ending the session. A later translation
     * reloads the requested route. Do not tear down an in-flight request. */
    suspend fun unload() = withContext(Dispatchers.Main.immediate) {
        mutex.withLock { if (!closed && view != null) releaseView() }
    }

    /** Close on the main thread as soon as the user ends the session. */
    override fun close() {
        check(Looper.myLooper() == Looper.getMainLooper())
        closed = true
        releaseView()
    }

    private companion object {
        const val MAX_MODEL_LOADS = 4
        const val ORIGIN = "https://appassets.androidplatform.net/wordbricks/"
    }
}

/** Only correct a single unambiguous object in an English game instruction.
 * No bare noun substitutions in ordinary prose or in mixed inventories. */
internal object InterfaceTerms {
    private val game = Regex("""(?i)\b(?:quests?|rewards?|coins?|loot|dungeon|guild|battle|missions?|gems?|keys?)\b""")
    private val other = Regex("""(?i)\b(?:bags?|pouch|suitcase|backpack|pain|heart|chestplate|body|armor|armour|surgery|lungs?)\b""")
    private val chest = Regex("""(?i)\bchests?\b""")
    private val action = Regex("""(?i)\b(?:open|unlock)(?: the| a| your)? chest\b""")
    private val origin = Regex("""(?i)\b(?:get|collect|take|claim) (?:your )?rewards? from (?:the |a )?chest\b""")
    private val objectForm = Regex("""(?<!\p{L})(откройте|открой|открыть|разблокируйте|разблокируй|разблокировать) (?:сумку|грудь)(?!\p{L})""",
        RegexOption.IGNORE_CASE)
    private val fromForm = Regex("""(?<!\p{L})(награды|награду) (?:с груди|из груди|из сумки)(?!\p{L})""", RegexOption.IGNORE_CASE)

    fun resolve(original: String, draft: String): String {
        if (chest.findAll(original).take(2).count() != 1 || !game.containsMatchIn(original) ||
            other.containsMatchIn(original)) return draft
        fun correct(pattern: Regex, replacement: String): String {
            val single = pattern.findAll(draft).singleOrNull() ?: return draft
            return draft.replaceRange(single.range, single.groupValues[1] + replacement)
        }
        return when {
            action.containsMatchIn(original) -> correct(objectForm, " сундук")
            origin.containsMatchIn(original) -> correct(fromForm, " из сундука")
            else -> draft
        }
    }
}
