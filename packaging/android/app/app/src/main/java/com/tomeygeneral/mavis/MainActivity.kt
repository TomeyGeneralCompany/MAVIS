package com.tomeygeneral.mavis

import android.Manifest
import android.annotation.SuppressLint
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.OpenableColumns
import android.provider.Settings
import android.view.View
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.chaquo.python.Python
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class MainActivity : AppCompatActivity() {
    private lateinit var webView: WebView
    private lateinit var aiPanel: ScrollView
    private lateinit var statusText: TextView
    private lateinit var machineCodeText: TextView
    private lateinit var lanUrlInput: EditText
    private lateinit var bootCheckbox: CheckBox
    private lateinit var aiManager: LocalAiManager

    private val notifPermLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { /* optional */ }

    private val importGgufLauncher = registerForActivityResult(
        ActivityResultContracts.OpenDocument(),
    ) { uri ->
        if (uri != null) {
            lifecycleScope.launch {
                val name = resolveDisplayName(uri) ?: "imported.gguf"
                statusText.text = "Importing $name…"
                try {
                    val file = aiManager.importModel(uri, name)
                    statusText.text = "Imported ${file.name} (${file.length() / (1024 * 1024)} MB)"
                } catch (e: Exception) {
                    statusText.text = "Import failed: ${e.message}"
                }
            }
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        aiManager = LocalAiManager(this)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            notifPermLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }

        MavisForegroundService.start(this)
        setContentView(buildRootView())
        bootStudioAndLoad()
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun buildRootView(): View {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#C90823"))
        }

        // Top navigation bar (Studio vs Local AI & Device)
        val nav = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setBackgroundColor(Color.parseColor("#99061B"))
            setPadding(16, 12, 16, 12)
        }
        val studioBtn = Button(this).apply {
            text = "Studio"
            setOnClickListener {
                webView.visibility = View.VISIBLE
                aiPanel.visibility = View.GONE
            }
        }
        val aiBtn = Button(this).apply {
            text = "Local AI & Device"
            setOnClickListener {
                webView.visibility = View.GONE
                aiPanel.visibility = View.VISIBLE
                refreshDeviceInfo()
            }
        }
        val reloadBtn = Button(this).apply {
            text = "Reload"
            setOnClickListener { webView.reload() }
        }
        nav.addView(studioBtn, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        nav.addView(aiBtn, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        nav.addView(reloadBtn)
        root.addView(nav)

        val contentFrame = FrameLayout(this)
        webView = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.allowFileAccess = false
            settings.allowContentAccess = false
            webChromeClient = WebChromeClient()
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                    val uri = request?.url ?: return true
                    val host = uri.host ?: ""
                    if (host == "127.0.0.1" || host == "localhost") {
                        return false
                    }
                    // Open Google OAuth, YouTube Studio, or external links in system browser
                    startActivity(Intent(Intent.ACTION_VIEW, uri))
                    return true
                }
            }
        }

        aiPanel = buildAiPanel().apply { visibility = View.GONE }
        contentFrame.addView(webView)
        contentFrame.addView(aiPanel)
        root.addView(contentFrame, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        return root
    }

    private fun buildAiPanel(): ScrollView {
        val prefs = getSharedPreferences(MavisApp.PREFS_NAME, Context.MODE_PRIVATE)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(32, 24, 32, 48)
            setBackgroundColor(Color.parseColor("#181014"))
        }

        fun heading(label: String) = TextView(this).apply {
            text = label
            textSize = 18f
            setTextColor(Color.parseColor("#01CAC4"))
            setPadding(0, 24, 0, 8)
        }

        statusText = TextView(this).apply {
            text = "Initializing MAVIS Android runtime…"
            setTextColor(Color.WHITE)
        }
        container.addView(heading("On-Device Runtime Status"))
        container.addView(statusText)

        container.addView(heading("Hardware Device Code (Perpetual License)"))
        machineCodeText = TextView(this).apply {
            text = "Computing…"
            setTextColor(Color.LTGRAY)
            setTextIsSelectable(true)
        }
        container.addView(machineCodeText)
        container.addView(Button(this).apply {
            text = "Copy Device Code"
            setOnClickListener {
                val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                cm.setPrimaryClip(ClipData.newPlainText("MAVIS Device Code", machineCodeText.text))
                Toast.makeText(this@MainActivity, "Copied Device Code", Toast.LENGTH_SHORT).show()
            }
        })

        container.addView(heading("On-Device AI (llama.cpp GGUF)"))
        for (preset in aiManager.presets) {
            container.addView(Button(this).apply {
                text = "Download ${preset.label}"
                setOnClickListener {
                    lifecycleScope.launch {
                        statusText.text = "Downloading ${preset.filename}…"
                        try {
                            val file = aiManager.downloadPreset(preset) { done, total ->
                                val mb = done / (1024 * 1024)
                                val totalMb = if (total > 0) total / (1024 * 1024) else preset.approxSizeMb.toLong()
                                runOnUiThread {
                                    statusText.text = "Downloading ${preset.filename}: $mb MB / $totalMb MB"
                                }
                            }
                            statusText.text = "Downloaded ${file.name}. Tap Start On-Device AI."
                        } catch (e: Exception) {
                            statusText.text = "Download error: ${e.message}"
                        }
                    }
                }
            })
        }

        container.addView(Button(this).apply {
            text = "Import Local .gguf Model"
            setOnClickListener { importGgufLauncher.launch(arrayOf("*/*")) }
        })

        container.addView(Button(this).apply {
            text = "Start On-Device llama-server"
            setOnClickListener {
                val model = aiManager.listInstalledModels().firstOrNull()
                if (model == null) {
                    statusText.text = "No .gguf model installed yet. Download or import one first."
                    return@setOnClickListener
                }
                val result = aiManager.startServer(model)
                if (result.isSuccess) {
                    prefs.edit().putString("ai_mode", "llama_cpp").putString("ai_url", "http://127.0.0.1:18080").apply()
                    applyUpstream("llama_cpp", "http://127.0.0.1:18080")
                    statusText.text = result.getOrNull()
                } else {
                    statusText.text = "Could not start llama-server: ${result.exceptionOrNull()?.message}"
                }
            }
        })

        container.addView(Button(this).apply {
            text = "Stop On-Device llama-server"
            setOnClickListener {
                aiManager.stopServer()
                statusText.text = "Stopped on-device llama-server."
            }
        })

        container.addView(heading("Optional LAN Ollama Server"))
        lanUrlInput = EditText(this).apply {
            hint = "http://192.168.1.50:11434"
            setText(prefs.getString("lan_ollama_url", ""))
            setTextColor(Color.WHITE)
            setHintTextColor(Color.GRAY)
        }
        container.addView(lanUrlInput)
        container.addView(Button(this).apply {
            text = "Use LAN Ollama"
            setOnClickListener {
                val url = lanUrlInput.text.toString().trim()
                if (!url.startsWith("http://") && !url.startsWith("https://")) {
                    statusText.text = "Enter a valid http:// or https:// Ollama URL."
                    return@setOnClickListener
                }
                prefs.edit()
                    .putString("ai_mode", "ollama")
                    .putString("ai_url", url)
                    .putString("lan_ollama_url", url)
                    .apply()
                applyUpstream("ollama", url)
                statusText.text = "Routed MAVIS writer to LAN Ollama: $url"
            }
        })

        container.addView(heading("Background Operation"))
        bootCheckbox = CheckBox(this).apply {
            text = "Start MAVIS automatically when device boots"
            setTextColor(Color.WHITE)
            isChecked = prefs.getBoolean("start_on_boot", true)
            setOnCheckedChangeListener { _, checked ->
                prefs.edit().putBoolean("start_on_boot", checked).apply()
            }
        }
        container.addView(bootCheckbox)

        container.addView(Button(this).apply {
            text = "Allow Unrestricted Battery (Background Ticks)"
            setOnClickListener { requestBatteryExemption() }
        })

        container.addView(Button(this).apply {
            text = "Run Scheduled Tick Now"
            setOnClickListener {
                lifecycleScope.launch(Dispatchers.IO) {
                    val py = Python.getInstance()
                    val res = py.getModule("android_runtime").callAttr(
                        "run_scheduled_tick",
                        MavisForegroundService.workspaceDir(this@MainActivity).absolutePath,
                        MavisForegroundService.voiceDir(this@MainActivity).absolutePath,
                        applicationInfo.nativeLibraryDir ?: "",
                        MavisForegroundService.androidId(this@MainActivity),
                    ).toString()
                    withContext(Dispatchers.Main) {
                        statusText.text = "Manual tick result: $res"
                    }
                }
            }
        })

        return ScrollView(this).apply { addView(container) }
    }

    private fun bootStudioAndLoad() {
        lifecycleScope.launch {
            val url = withContext(Dispatchers.IO) {
                MavisForegroundService.ensurePythonRuntimeStarted(applicationContext)
            }
            // Brief settle for server thread accept loop
            delay(150)
            webView.loadUrl(url)
            refreshDeviceInfo()
        }
    }

    private fun applyUpstream(mode: String, url: String) {
        lifecycleScope.launch(Dispatchers.IO) {
            if (Python.isStarted()) {
                Python.getInstance().getModule("android_runtime").callAttr("set_ai_upstream", mode, url)
            }
        }
    }

    private fun refreshDeviceInfo() {
        lifecycleScope.launch(Dispatchers.IO) {
            val code = try {
                if (Python.isStarted()) {
                    Python.getInstance().getModule("android_runtime").callAttr(
                        "get_machine_code",
                        MavisForegroundService.workspaceDir(this@MainActivity).absolutePath,
                        MavisForegroundService.voiceDir(this@MainActivity).absolutePath,
                        applicationInfo.nativeLibraryDir ?: "",
                        MavisForegroundService.androidId(this@MainActivity),
                    ).toString()
                } else {
                    "Python starting…"
                }
            } catch (e: Exception) {
                "Unavailable: ${e.message}"
            }
            val models = aiManager.listInstalledModels().joinToString(", ") { it.name }.ifBlank { "none" }
            val llamaInfo = when {
                aiManager.isRunning() -> "running on 127.0.0.1:18080"
                aiManager.hasBundledLlamaServer() -> "bundled (stopped)"
                else -> "not bundled in this debug build (use CI release APK or LAN Ollama)"
            }
            withContext(Dispatchers.Main) {
                machineCodeText.text = code
                statusText.text = "Studio: ${MavisForegroundService.currentStudioUrl}\n" +
                    "On-device llama-server: $llamaInfo\n" +
                    "Installed GGUF models: $models"
            }
        }
    }

    @SuppressLint("BatteryLife")
    private fun requestBatteryExemption() {
        val pm = getSystemService(PowerManager::class.java)
        if (pm != null && !pm.isIgnoringBatteryOptimizations(packageName)) {
            val intent = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                data = Uri.parse("package:$packageName")
            }
            startActivity(intent)
        } else {
            Toast.makeText(this, "Battery optimization already unrestricted.", Toast.LENGTH_SHORT).show()
        }
    }

    private fun resolveDisplayName(uri: Uri): String? {
        contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) return c.getString(0)
        }
        return null
    }

    override fun onDestroy() {
        aiManager.stopServer()
        super.onDestroy()
    }
}
