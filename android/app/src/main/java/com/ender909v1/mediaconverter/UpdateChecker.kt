package com.ender909v1.mediaconverter

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

data class UpdateStatus(
    val currentVersion: String,
    val latestVersion: String,
    val minVersion: String,
    val updateAvailable: Boolean,
    val forceUpdate: Boolean,
    val releaseNotes: String,
    val downloadUrl: String,
    val error: String? = null,
)

object UpdateChecker {
    const val DEFAULT_MANIFEST_URL =
        "https://raw.githubusercontent.com/Ender909v1/Media-Converter/main/version.json"
    const val DEFAULT_DOWNLOAD_URL =
        "https://github.com/Ender909v1/Media-Converter/releases/latest"

    fun parseVersion(version: String): List<Int> {
        val cleaned = version.trim().removePrefix("v").removePrefix("V")
        val nums = Regex("\\d+").findAll(cleaned).map { it.value.toIntOrNull() ?: 0 }.toList()
        return if (nums.isEmpty()) listOf(0) else nums
    }

    fun compareVersions(a: String, b: String): Int {
        val pa = parseVersion(a)
        val pb = parseVersion(b)
        val maxLen = maxOf(pa.size, pb.size)
        for (i in 0 until maxLen) {
            val va = pa.getOrElse(i) { 0 }
            val vb = pb.getOrElse(i) { 0 }
            if (va < vb) return -1
            if (va > vb) return 1
        }
        return 0
    }

    fun evaluateManifest(currentVersion: String, jsonText: String): UpdateStatus {
        val obj = JSONObject(jsonText)
        val latest = obj.optString("latest_version", currentVersion).ifBlank { currentVersion }
        val minVer = obj.optString("min_version", currentVersion).ifBlank { currentVersion }
        val updateAvailable = compareVersions(currentVersion, latest) < 0
        val forceUpdate = updateAvailable || (compareVersions(currentVersion, minVer) < 0)

        val urls = obj.optJSONObject("download_urls")
        val androidUrl = urls?.optString("android", "")?.ifBlank { null }
            ?: obj.optString("download_url", "").ifBlank { null }
            ?: DEFAULT_DOWNLOAD_URL

        return UpdateStatus(
            currentVersion = currentVersion,
            latestVersion = latest,
            minVersion = minVer,
            updateAvailable = updateAvailable,
            forceUpdate = forceUpdate,
            releaseNotes = obj.optString("release_notes", ""),
            downloadUrl = androidUrl,
        )
    }

    suspend fun checkForUpdate(
        currentVersion: String,
        manifestUrl: String = DEFAULT_MANIFEST_URL,
    ): UpdateStatus = withContext(Dispatchers.IO) {
        try {
            val conn = (URL(manifestUrl).openConnection() as HttpURLConnection).apply {
                connectTimeout = 4000
                readTimeout = 4000
                setRequestProperty("User-Agent", "Media-Converter-Android/$currentVersion")
            }
            conn.useDisconnect {
                val code = conn.responseCode
                if (code !in 200..299) {
                    throw IllegalStateException("HTTP $code")
                }
                val body = conn.inputStream.bufferedReader().use { it.readText() }
                evaluateManifest(currentVersion, body)
            }
        } catch (e: Exception) {
            UpdateStatus(
                currentVersion = currentVersion,
                latestVersion = currentVersion,
                minVersion = currentVersion,
                updateAvailable = false,
                forceUpdate = false,
                releaseNotes = "",
                downloadUrl = DEFAULT_DOWNLOAD_URL,
                error = e.message,
            )
        }
    }

    private inline fun <T> HttpURLConnection.useDisconnect(block: () -> T): T {
        return try {
            block()
        } finally {
            disconnect()
        }
    }
}
