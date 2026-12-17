package com.ender909v1.mediaconverter

import android.content.Context
import android.media.MediaScannerConnection
import android.os.Environment
import com.yausername.ffmpeg.FFmpeg
import com.yausername.youtubedl_android.YoutubeDL
import com.yausername.youtubedl_android.YoutubeDLRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.util.UUID

enum class OutputFormat(val ext: String) {
    MP4("mp4"),
    MP3("mp3"),
}

object DownloadManager {
    fun outputDirectory(): File {
        val downloads = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS)
        val dir = File(downloads, "MediaConverter")
        if (!dir.exists()) dir.mkdirs()
        return dir
    }

    suspend fun download(
        context: Context,
        url: String,
        format: OutputFormat,
        processId: String = UUID.randomUUID().toString(),
        onProgress: (Float, Long, String) -> Unit,
    ): File = withContext(Dispatchers.IO) {
        YoutubeDL.init(context.applicationContext)
        FFmpeg.init(context.applicationContext)

        val outDir = outputDirectory()
        val before = outDir.listFiles()?.map { it.name }?.toSet() ?: emptySet()

        val request = YoutubeDLRequest(url)
        request.addOption("--no-playlist")
        request.addOption("--no-mtime")
        request.addOption("--restrict-filenames")
        request.addOption("-o", "${outDir.absolutePath}/%(title).100s.%(ext)s")

        if (format == OutputFormat.MP3) {
            request.addOption("-f", "bestaudio/best")
            request.addOption("-x")
            request.addOption("--audio-format", "mp3")
            request.addOption("--audio-quality", "0")
            request.addOption("--add-metadata")
            request.addOption("--postprocessor-args", "ffmpeg:-af volume=-1.5dB")
        } else {
            request.addOption("-f", "bv*[ext=mp4]+ba[ext=m4a]/bv*+ba/b[ext=mp4]/b")
            request.addOption("-S", "vcodec:h264,res,fps,acodec:aac")
            request.addOption("--merge-output-format", "mp4")
            request.addOption("--remux-video", "mp4")
        }

        YoutubeDL.execute(request, processId) { progress, etaInSeconds, line ->
            onProgress(progress, etaInSeconds, line)
        }

        val created = outDir.listFiles()
            ?.filter { it.isFile && it.extension.equals(format.ext, ignoreCase = true) }
            ?.sortedByDescending { it.lastModified() }
            ?: emptyList()

        val target = created.firstOrNull { it.name !in before } ?: created.firstOrNull()
            ?: throw IllegalStateException("Download completed but no .${format.ext} file was found.")

        MediaScannerConnection.scanFile(
            context.applicationContext,
            arrayOf(target.absolutePath),
            null,
            null,
        )
        target
    }

    fun cancel(processId: String) {
        YoutubeDL.destroyProcessById(processId)
    }
}
