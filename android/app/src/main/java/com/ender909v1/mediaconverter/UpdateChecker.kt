package com.ender909v1.mediaconverter

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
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
    const val ALLOWED_DOWNLOAD_PREFIX =
        "https://github.com/Ender909v1/Media-Converter/"

    fun sanitizeDownloadUrl(url: String?): String {
        val cleaned = url?.trim().orEmpty()
        return if (cleaned.startsWith(ALLOWED_DOWNLOAD_PREFIX)) cleaned else DEFAULT_DOWNLOAD_URL
    }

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
        val rawAndroidUrl = urls?.optString("android", "")?.ifBlank { null }
            ?: obj.optString("download_url", "").ifBlank { null }
            ?: DEFAULT_DOWNLOAD_URL
        val androidUrl = sanitizeDownloadUrl(rawAndroidUrl)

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

    suspend fun downloadApk(
        url: String,
        destFile: File,
        onProgress: (percent: Int, downloadedBytes: Long, totalBytes: Long) -> Unit,
    ): File = withContext(Dispatchers.IO) {
        val safeUrl = sanitizeDownloadUrl(url)
        if (!safeUrl.endsWith(".apk", ignoreCase = true)) {
            throw IllegalArgumentException("Update URL is not a direct APK link.")
        }

        val tmpFile = File(destFile.parentFile, "${destFile.name}.tmp")
        var currentUrl = safeUrl
        var redirects = 0
        var conn: HttpURLConnection? = null

        try {
            while (true) {
                val c = (URL(currentUrl).openConnection() as HttpURLConnection).apply {
                    instanceFollowRedirects = false
                    connectTimeout = 10000
                    readTimeout = 20000
                    setRequestProperty("User-Agent", "Media-Converter-Android")
                }
                val code = c.responseCode
                if (code in 300..399) {
                    val loc = c.getHeaderField("Location")
                    c.disconnect()
                    if (loc.isNullOrBlank() || redirects >= 6) {
                        throw IllegalStateException("Too many redirects while downloading APK.")
                    }
                    val nextUrl = URL(URL(currentUrl), loc).toString()
                    if (!nextUrl.startsWith("https://")) {
                        throw IllegalStateException("Blocked non-HTTPS redirect.")
                    }
                    currentUrl = nextUrl
                    redirects++
                    continue
                }
                conn = c
                if (code !in 200..299) {
                    throw IllegalStateException("Download failed (HTTP $code)")
                }
                val contentType = c.contentType.orEmpty().lowercase()
                if (contentType.contains("text/html")) {
                    throw IllegalStateException("Release asset is not ready yet.")
                }

                val total = c.contentLengthLong
                var downloaded = 0L
                val buf = ByteArray(16 * 1024)
                c.inputStream.use { input ->
                    FileOutputStream(tmpFile).use { output ->
                        while (true) {
                            val read = input.read(buf)
                            if (read <= 0) break
                            output.write(buf, 0, read)
                            downloaded += read
                            val pct = if (total > 0) ((downloaded * 100) / total).toInt().coerceIn(0, 100) else -1
                            onProgress(pct, downloaded, total)
                        }
                    }
                }
                break
            }

            // Verify ZIP/APK 'PK' magic header before installing
            val header = ByteArray(2)
            val validApk = tmpFile.length() >= 2 && tmpFile.inputStream().use { it.read(header) == 2 && header[0] == 0x50.toByte() && header[1] == 0x4B.toByte() }
            if (!validApk) {
                tmpFile.delete()
                throw IllegalStateException("Downloaded file is not a valid APK package.")
            }
            if (destFile.exists()) destFile.delete()
            if (!tmpFile.renameTo(destFile)) {
                tmpFile.copyTo(destFile, overwrite = true)
                tmpFile.delete()
            }
            destFile
        } catch (e: Exception) {
            tmpFile.delete()
            throw e
        } finally {
            conn?.disconnect()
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
