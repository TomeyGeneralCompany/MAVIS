package com.tomeygeneral.mavis

import android.content.Context
import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL

data class ModelPreset(
    val id: String,
    val label: String,
    val filename: String,
    val url: String,
    val approxSizeMb: Int,
)

class LocalAiManager(private val context: Context) {
    private var serverProcess: Process? = null

    val presets = listOf(
        ModelPreset(
            id = "qwen3-4b",
            label = "Qwen3 4B Q4_K_M (Recommended, ~2.5 GB, 8 GB+ RAM)",
            filename = "Qwen3-4B-Q4_K_M.gguf",
            url = "https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/main/Qwen3-4B-Q4_K_M.gguf",
            approxSizeMb = 2500,
        ),
        ModelPreset(
            id = "qwen25-1.5b",
            label = "Qwen2.5 1.5B Instruct Q4_K_M (Compact, ~1.0 GB, 4-6 GB RAM)",
            filename = "qwen2.5-1.5b-instruct-q4_k_m.gguf",
            url = "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf",
            approxSizeMb = 1000,
        ),
    )

    fun llamaServerBinary(): File =
        File(context.applicationInfo.nativeLibraryDir ?: "", "libllama_server.so")

    fun hasBundledLlamaServer(): Boolean = llamaServerBinary().let { it.isFile && it.canExecute() }

    fun listInstalledModels(): List<File> =
        MavisForegroundService.modelsDir(context)
            .listFiles { f -> f.isFile && f.name.endsWith(".gguf", ignoreCase = true) }
            ?.sortedByDescending { it.lastModified() }
            ?: emptyList()

    fun isRunning(): Boolean = serverProcess?.isAlive == true

    fun startServer(modelFile: File, threads: Int = 4, ctxSize: Int = 4096): Result<String> {
        val bin = llamaServerBinary()
        if (!bin.isFile) {
            return Result.failure(IllegalStateException("Bundled libllama_server.so not found in APK."))
        }
        if (!modelFile.isFile) {
            return Result.failure(IllegalStateException("Model file missing: ${modelFile.name}"))
        }
        stopServer()
        return try {
            val pb = ProcessBuilder(
                bin.absolutePath,
                "-m", modelFile.absolutePath,
                "--host", "127.0.0.1",
                "--port", "18080",
                "-t", threads.coerceIn(1, 8).toString(),
                "-c", ctxSize.coerceIn(1024, 8192).toString(),
                "--parallel", "1",
            )
            pb.environment()["LD_LIBRARY_PATH"] = context.applicationInfo.nativeLibraryDir ?: ""
            val logFile = File(MavisForegroundService.workspaceDir(context), "llama-server.log")
            pb.redirectErrorStream(true)
            pb.redirectOutput(logFile)
            serverProcess = pb.start()
            Result.success("Started on-device llama-server with ${modelFile.name}")
        } catch (e: Exception) {
            Result.failure(e)
        }
    }

    fun stopServer() {
        serverProcess?.let { proc ->
            if (proc.isAlive) {
                proc.destroy()
            }
        }
        serverProcess = null
    }

    suspend fun downloadPreset(
        preset: ModelPreset,
        onProgress: (downloadedBytes: Long, totalBytes: Long) -> Unit,
    ): File = withContext(Dispatchers.IO) {
        val target = File(MavisForegroundService.modelsDir(context), preset.filename)
        val tmp = File(MavisForegroundService.modelsDir(context), "${preset.filename}.part")
        val conn = (URL(preset.url).openConnection() as HttpURLConnection).apply {
            instanceFollowRedirects = true
            connectTimeout = 20_000
            readTimeout = 60_000
        }
        conn.connect()
        if (conn.responseCode !in 200..299) {
            throw IllegalStateException("Download failed with HTTP ${conn.responseCode}")
        }
        val total = conn.contentLengthLong
        conn.inputStream.use { input ->
            FileOutputStream(tmp).use { output ->
                val buf = ByteArray(1024 * 64)
                var written = 0L
                while (true) {
                    val read = input.read(buf)
                    if (read <= 0) break
                    output.write(buf, 0, read)
                    written += read
                    onProgress(written, total)
                }
            }
        }
        if (target.exists()) target.delete()
        if (!tmp.renameTo(target)) {
            throw IllegalStateException("Could not finalize downloaded model ${target.name}")
        }
        target
    }

    suspend fun importModel(uri: Uri, displayName: String): File = withContext(Dispatchers.IO) {
        val safeName = displayName.replace(Regex("[^A-Za-z0-9._-]"), "_").let {
            if (it.endsWith(".gguf", ignoreCase = true)) it else "$it.gguf"
        }
        val dest = File(MavisForegroundService.modelsDir(context), safeName)
        context.contentResolver.openInputStream(uri)?.use { input ->
            FileOutputStream(dest).use { output ->
                input.copyTo(output, bufferSize = 1024 * 64)
            }
        } ?: throw IllegalStateException("Unable to read selected GGUF file.")
        dest
    }
}
