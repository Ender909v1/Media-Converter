package com.ender909v1.mediaconverter

import android.app.Application
import android.util.Log
import com.yausername.ffmpeg.FFmpeg
import com.yausername.youtubedl_android.YoutubeDL
import com.yausername.youtubedl_android.YoutubeDLException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

class MediaConverterApp : Application() {
    private val appScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    @Volatile
    var engineReady: Boolean = false
        private set

    @Volatile
    var initError: String? = null
        private set

    override fun onCreate() {
        super.onCreate()
        appScope.launch {
            try {
                YoutubeDL.init(applicationContext)
                FFmpeg.init(applicationContext)
                engineReady = true
            } catch (e: YoutubeDLException) {
                initError = e.message ?: "Failed to initialize download engine."
                Log.e("MediaConverterApp", "Init failed", e)
            }
        }
    }
}
