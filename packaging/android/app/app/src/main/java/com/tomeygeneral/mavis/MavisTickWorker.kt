package com.tomeygeneral.mavis

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform

class MavisTickWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        return try {
            if (!Python.isStarted()) {
                Python.start(AndroidPlatform(applicationContext))
            }
            val py = Python.getInstance()
            val mod = py.getModule("android_runtime")
            mod.callAttr(
                "run_scheduled_tick",
                MavisForegroundService.workspaceDir(applicationContext).absolutePath,
                MavisForegroundService.voiceDir(applicationContext).absolutePath,
                applicationContext.applicationInfo.nativeLibraryDir ?: "",
                MavisForegroundService.androidId(applicationContext),
            )
            Result.success()
        } catch (_: Exception) {
            Result.retry()
        }
    }
}
