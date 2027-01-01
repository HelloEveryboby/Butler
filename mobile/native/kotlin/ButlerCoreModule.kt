package com.butler.mobile

import android.util.Base64
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import com.facebook.react.bridge.Arguments
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod
import com.facebook.react.bridge.ReadableMap
import org.json.JSONObject
import java.io.File
import java.security.SecureRandom

class ButlerCoreModule(private val context: ReactApplicationContext) :
    ReactContextBaseJavaModule(context) {

    private val prefs = context.getSharedPreferences("butler_core", android.content.Context.MODE_PRIVATE)

    override fun getName(): String = "ButlerCore"

    private fun defaultWorkspace(): String {
        val dir = File(context.filesDir, "butler")
        if (!dir.exists()) dir.mkdirs()
        return dir.absolutePath
    }

    private fun ensureToken(): String {
        val existing = prefs.getString("api_token", null)
        if (!existing.isNullOrBlank()) return existing
        val bytes = ByteArray(32)
        SecureRandom().nextBytes(bytes)
        val token = Base64.encodeToString(
            bytes,
            Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING
        )
        prefs.edit().putString("api_token", token).apply()
        return token
    }

    @ReactMethod
    fun startCore(options: ReadableMap, promise: Promise) {
        Thread {
            try {
                if (!Python.isStarted()) {
                    Python.start(AndroidPlatform(context))
                }
                val workspace = options.getString("workspace") ?: defaultWorkspace()
                val token = options.getString("token") ?: ensureToken()
                val port = if (options.hasKey("port")) options.getInt("port") else 8787
                val provider = options.getString("provider") ?: ""
                val model = options.getString("model") ?: ""
                val baseUrl = options.getString("baseUrl") ?: ""
                val localFirst = options.hasKey("localFirst") && options.getBoolean("localFirst")
                val runtimePath = options.getString("runtimePath") ?: ""

                File(workspace).mkdirs()
                prefs.edit()
                    .putString("api_token", token)
                    .putString("workspace", workspace)
                    .putInt("port", port)
                    .apply()

                val module = Python.getInstance().getModule("butler_entry")
                val raw = module.callAttr(
                    "start",
                    workspace,
                    token,
                    port,
                    provider,
                    model,
                    baseUrl,
                    localFirst,
                    runtimePath
                ).toString()
                val json = JSONObject(raw)
                if (!json.optBoolean("ok", false)) {
                    promise.reject("CORE_START_FAILED", json.optString("error", "内核启动失败"))
                    return@Thread
                }
                val result = Arguments.createMap().apply {
                    putString("token", json.optString("token", token))
                    putString("url", json.optString("url", "http://127.0.0.1:$port"))
                    putString("workspace", json.optString("workspace", workspace))
                }
                promise.resolve(result)
            } catch (error: Throwable) {
                promise.reject("CORE_START_FAILED", error.message ?: "内核启动失败", error)
            }
        }.start()
    }

    @ReactMethod
    fun stopCore(promise: Promise) {
        try {
            if (Python.isStarted()) {
                Python.getInstance().getModule("butler_entry").callAttr("stop")
            }
            promise.resolve(true)
        } catch (error: Throwable) {
            promise.reject("CORE_STOP_FAILED", error.message ?: "内核停止失败", error)
        }
    }

    @ReactMethod
    fun getToken(promise: Promise) {
        promise.resolve(prefs.getString("api_token", null) ?: ensureToken())
    }

    @ReactMethod
    fun getWorkspace(promise: Promise) {
        promise.resolve(prefs.getString("workspace", null) ?: defaultWorkspace())
    }
}
