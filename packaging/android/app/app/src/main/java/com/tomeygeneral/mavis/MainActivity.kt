package com.tomeygeneral.mavis

import android.annotation.SuppressLint
import android.app.Activity
import android.net.Uri
import android.os.Bundle
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient

class MainActivity : Activity() {
    private val studioUrl = "http://127.0.0.1:8765/"
    private lateinit var webView: WebView

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        webView = WebView(this)
        setContentView(webView)

        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
        }

        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val uri: Uri = request.url
                // Lock the wrapper strictly to the local MAVIS loopback server.
                return !(uri.scheme == "http" && uri.host == "127.0.0.1" && uri.port == 8765)
            }

            override fun onReceivedError(
                view: WebView,
                request: WebResourceRequest,
                error: WebResourceError
            ) {
                if (!request.isForMainFrame) return
                val html = """
                    <!doctype html><html><body style="font:16px/1.5 system-ui;padding:24px;color:#183536;background:#f5f7f7">
                    <h2>MAVIS local engine is not running</h2>
                    <p>Start MAVIS in Termux by running <code>mavis</code>, then tap Retry.</p>
                    <p><button onclick="location.href='$studioUrl'" style="background:#00a9b4;color:#fff;border:0;padding:12px 20px;border-radius:6px;font-size:16px">Retry</button></p>
                    </body></html>
                """.trimIndent()
                view.loadDataWithBaseURL(null, html, "text/html", "utf-8", null)
            }
        }

        webView.loadUrl(studioUrl)
    }

    override fun onBackPressed() {
        if (webView.canGoBack()) {
            webView.goBack()
        } else {
            super.onBackPressed()
        }
    }
}
