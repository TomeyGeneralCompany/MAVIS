package com.tomeygeneral.mavis

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val action = intent.action ?: return
        if (action == Intent.ACTION_BOOT_COMPLETED || action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            val prefs = context.getSharedPreferences(MavisApp.PREFS_NAME, Context.MODE_PRIVATE)
            if (prefs.getBoolean("start_on_boot", true)) {
                MavisForegroundService.start(context)
            }
        }
    }
}
