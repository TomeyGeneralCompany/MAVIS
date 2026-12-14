package com.tomeygeneral.mavis

import android.app.Notification
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.provider.Settings
import androidx.core.app.NotificationCompat
import com.chaquo.python.Python
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import java.io.File

class MavisForegroundService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onCreate() {
        super.onCreate()
        val notification = buildNotification("Starting local MAVIS studio…")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }

        scope.launch {
            try {
                val url = ensurePythonRuntimeStarted(applicationContext)
                val nm = getSystemService(android.app.NotificationManager::class.java)
                nm?.notify(NOTIFICATION_ID, buildNotification("Studio live on $url"))
            } catch (e: Exception) {
                val nm = getSystemService(android.app.NotificationManager::class.java)
                nm?.notify(NOTIFICATION_ID, buildNotification("Startup error: ${e.message}"))
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        return START_STICKY
    }

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun buildNotification(text: String): Notification {
        val openIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val pi = PendingIntent.getActivity(
            this,
            0,
            openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        return NotificationCompat.Builder(this, MavisApp.CHANNEL_ID)
            .setContentTitle("MAVIS Control Room")
            .setContentText(text)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentIntent(pi)
            .setOngoing(true)
            .build()
    }

    companion object {
        const val NOTIFICATION_ID = 4101
        @Volatile
        var currentStudioUrl: String = "http://127.0.0.1:8765"
            private set

        fun workspaceDir(context: Context): File = File(context.filesDir, "workspace").apply { mkdirs() }
        fun voiceDir(context: Context): File = File(context.filesDir, "voice").apply { mkdirs() }
        fun modelsDir(context: Context): File = File(context.filesDir, "models").apply { mkdirs() }

        fun androidId(context: Context): String =
            Settings.Secure.getString(context.contentResolver, Settings.Secure.ANDROID_ID) ?: ""

        fun ensurePythonRuntimeStarted(context: Context): String {
            if (!Python.isStarted()) {
                Python.start(com.chaquo.python.android.AndroidPlatform(context.applicationContext))
            }
            val py = Python.getInstance()
            val mod = py.getModule("android_runtime")
            val prefs = context.getSharedPreferences(MavisApp.PREFS_NAME, Context.MODE_PRIVATE)
            val upstreamMode = prefs.getString("ai_mode", "llama_cpp") ?: "llama_cpp"
            val upstreamUrl = prefs.getString("ai_url", "http://127.0.0.1:18080") ?: "http://127.0.0.1:18080"
            mod.callAttr("set_ai_upstream", upstreamMode, upstreamUrl)

            val url = mod.callAttr(
                "start_server",
                workspaceDir(context).absolutePath,
                voiceDir(context).absolutePath,
                context.applicationInfo.nativeLibraryDir ?: "",
                androidId(context),
                8765,
            ).toString()
            currentStudioUrl = url
            return url
        }

        fun start(context: Context) {
            val intent = Intent(context, MavisForegroundService::class.java)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }
    }
}
