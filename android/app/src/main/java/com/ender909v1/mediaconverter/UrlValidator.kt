package com.ender909v1.mediaconverter

enum class MediaPlatform(val displayName: String) {
    YOUTUBE("YouTube"),
    FACEBOOK("Facebook"),
    TIKTOK("TikTok"),
}

object UrlValidator {
    private val youtubeRegex = Regex("^https?://([a-z0-9-]+\\.)*(youtube\\.com|youtu\\.be)/", RegexOption.IGNORE_CASE)
    private val facebookRegex = Regex("^https?://([a-z0-9-]+\\.)*(facebook\\.com|fb\\.watch|fb\\.com)/", RegexOption.IGNORE_CASE)
    private val tiktokRegex = Regex("^https?://([a-z0-9-]+\\.)*tiktok\\.com/", RegexOption.IGNORE_CASE)

    fun detectPlatform(url: String?): MediaPlatform? {
        val trimmed = url?.trim() ?: return null
        return when {
            youtubeRegex.containsMatchIn(trimmed) -> MediaPlatform.YOUTUBE
            facebookRegex.containsMatchIn(trimmed) -> MediaPlatform.FACEBOOK
            tiktokRegex.containsMatchIn(trimmed) -> MediaPlatform.TIKTOK
            else -> null
        }
    }

    fun isSupported(url: String?): Boolean = detectPlatform(url) != null

    fun extractFirstUrl(text: String?): String {
        if (text.isNullOrBlank()) return ""
        val match = Regex("https?://\\S+", RegexOption.IGNORE_CASE).find(text)
        return match?.value?.trim() ?: text.trim()
    }
}
