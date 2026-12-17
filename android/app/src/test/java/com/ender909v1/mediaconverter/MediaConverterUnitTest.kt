package com.ender909v1.mediaconverter

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MediaConverterUnitTest {
    @Test
    fun detectsSupportedPlatforms() {
        assertEquals(MediaPlatform.YOUTUBE, UrlValidator.detectPlatform("https://www.youtube.com/watch?v=jNQXAC9IVRw"))
        assertEquals(MediaPlatform.YOUTUBE, UrlValidator.detectPlatform("https://youtu.be/jNQXAC9IVRw"))
        assertEquals(MediaPlatform.FACEBOOK, UrlValidator.detectPlatform("https://www.facebook.com/watch/?v=123456"))
        assertEquals(MediaPlatform.FACEBOOK, UrlValidator.detectPlatform("https://fb.watch/abc123/"))
        assertEquals(MediaPlatform.TIKTOK, UrlValidator.detectPlatform("https://www.tiktok.com/@user/video/123456"))
        assertNull(UrlValidator.detectPlatform("https://example.com/video.mp4"))
    }

    @Test
    fun comparesVersionsCorrectly() {
        assertEquals(-1, UpdateChecker.compareVersions("2.0", "3.0.0"))
        assertEquals(0, UpdateChecker.compareVersions("v3.0", "3.0.0"))
        assertEquals(1, UpdateChecker.compareVersions("3.1.0", "3.0.9"))
    }

    @Test
    fun forcesUpdateOnEveryNewerRelease() {
        val forceJson = """
            {"latest_version":"3.1.0","min_version":"3.0.5","force_update":false,"release_notes":"Critical fix"}
        """.trimIndent()
        val forced = UpdateChecker.evaluateManifest("3.0.0", forceJson)
        assertTrue(forced.updateAvailable)
        assertTrue(forced.forceUpdate)

        val anyNewReleaseJson = """
            {"latest_version":"3.1.0","min_version":"3.0.0","force_update":false}
        """.trimIndent()
        val anyNewRelease = UpdateChecker.evaluateManifest("3.0.0", anyNewReleaseJson)
        assertTrue(anyNewRelease.updateAvailable)
        assertTrue(anyNewRelease.forceUpdate)

        val currentJson = """
            {"latest_version":"3.1.0","min_version":"3.1.0","force_update":true}
        """.trimIndent()
        val upToDate = UpdateChecker.evaluateManifest("3.1.0", currentJson)
        assertFalse(upToDate.updateAvailable)
        assertFalse(upToDate.forceUpdate)
    }

    @Test
    fun sanitizesUntrustedDownloadUrls() {
        val trusted = "https://github.com/Ender909v1/Media-Converter/releases/latest/download/Media-Converter-Android.apk"
        assertEquals(trusted, UpdateChecker.sanitizeDownloadUrl(trusted))
        assertEquals(
            UpdateChecker.DEFAULT_DOWNLOAD_URL,
            UpdateChecker.sanitizeDownloadUrl("https://evil.example.com/fake.apk"),
        )
    }
}
