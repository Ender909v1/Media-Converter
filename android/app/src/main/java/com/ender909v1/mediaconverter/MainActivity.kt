package com.ender909v1.mediaconverter

import android.Manifest
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.View
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.widget.doAfterTextChanged
import androidx.lifecycle.lifecycleScope
import com.ender909v1.mediaconverter.databinding.ActivityMainBinding
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.yausername.youtubedl_android.YoutubeDL
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.UUID

class MainActivity : AppCompatActivity() {
    private lateinit var binding: ActivityMainBinding
    private var activeProcessId: String? = null
    private var forceUpdateDialog: AlertDialog? = null
    private var latestDownloadUrl: String = UpdateChecker.DEFAULT_DOWNLOAD_URL
    private var pendingDownloadAfterPerm: Boolean = false

    private val storagePermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted && pendingDownloadAfterPerm) {
            pendingDownloadAfterPerm = false
            startDownload()
        } else if (!granted) {
            pendingDownloadAfterPerm = false
            binding.statusText.text = "Storage permission is needed on Android 9 and lower."
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)

        ViewCompat.setOnApplyWindowInsetsListener(binding.rootScrollView) { view, windowInsets ->
            val safe = windowInsets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout()
            )
            val ime = windowInsets.getInsets(WindowInsetsCompat.Type.ime())
            view.setPadding(safe.left, safe.top, safe.right, maxOf(safe.bottom, ime.bottom))
            windowInsets
        }
        ViewCompat.requestApplyInsets(binding.rootScrollView)

        binding.versionChip.text = "v${BuildConfig.VERSION_NAME}"

        binding.urlInput.doAfterTextChanged { text ->
            val platform = UrlValidator.detectPlatform(text?.toString())
            if (platform != null) {
                binding.platformChip.visibility = View.VISIBLE
                binding.platformChip.text = platform.displayName
                val iconRes = when (platform) {
                    MediaPlatform.YOUTUBE -> R.drawable.ic_brand_youtube
                    MediaPlatform.FACEBOOK -> R.drawable.ic_brand_facebook
                    MediaPlatform.TIKTOK -> R.drawable.ic_brand_tiktok
                }
                binding.platformChip.setChipIconResource(iconRes)
                binding.platformChip.chipIconTint = null
            } else {
                binding.platformChip.visibility = View.GONE
            }
        }

        binding.pasteBtn.setOnClickListener {
            val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            val text = clipboard.primaryClip?.getItemAt(0)?.coerceToText(this)?.toString()
            if (!text.isNullOrBlank()) {
                binding.urlInput.setText(UrlValidator.extractFirstUrl(text))
            }
        }

        binding.downloadBtn.setOnClickListener {
            if (Build.VERSION.SDK_INT <= Build.VERSION_CODES.P &&
                ContextCompat.checkSelfPermission(this, Manifest.permission.WRITE_EXTERNAL_STORAGE)
                != PackageManager.PERMISSION_GRANTED
            ) {
                pendingDownloadAfterPerm = true
                storagePermissionLauncher.launch(Manifest.permission.WRITE_EXTERNAL_STORAGE)
            } else {
                startDownload()
            }
        }

        binding.cancelBtn.setOnClickListener {
            activeProcessId?.let { id ->
                binding.statusText.text = "Cancelling…"
                DownloadManager.cancel(id)
            }
        }

        binding.dismissBannerBtn.setOnClickListener {
            binding.updateBannerCard.visibility = View.GONE
        }
        binding.downloadBannerBtn.setOnClickListener {
            openExternalUrl(latestDownloadUrl)
        }

        binding.updateEngineBtn.setOnClickListener {
            updateYtDlpEngine()
        }

        handleShareIntent(intent)
        checkAppUpdates()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleShareIntent(intent)
    }

    private fun handleShareIntent(intent: Intent?) {
        if (intent?.action == Intent.ACTION_SEND && intent.type == "text/plain") {
            val shared = intent.getStringExtra(Intent.EXTRA_TEXT)
            if (!shared.isNullOrBlank()) {
                binding.urlInput.setText(UrlValidator.extractFirstUrl(shared))
            }
        }
    }

    private fun checkAppUpdates() {
        lifecycleScope.launch {
            val status = UpdateChecker.checkForUpdate(BuildConfig.VERSION_NAME)
            latestDownloadUrl = status.downloadUrl
            if (status.forceUpdate) {
                binding.updateBannerCard.visibility = View.GONE
                showForceUpdateDialog(status)
            } else {
                forceUpdateDialog?.dismiss()
                forceUpdateDialog = null
                if (status.updateAvailable) {
                    binding.updateBannerText.text =
                        "Media Converter v${status.latestVersion} is available (installed v${status.currentVersion})."
                    binding.updateBannerCard.visibility = View.VISIBLE
                }
            }
        }
    }

    private fun showForceUpdateDialog(status: UpdateStatus) {
        if (forceUpdateDialog?.isShowing == true) return
        val notes = if (status.releaseNotes.isNotBlank()) "\n\n${status.releaseNotes}" else ""
        forceUpdateDialog = MaterialAlertDialogBuilder(this)
            .setTitle(R.string.update_required_title)
            .setMessage(
                "A required update is needed to continue.\n" +
                    "Installed: v${status.currentVersion}\n" +
                    "New version: v${status.latestVersion}$notes"
            )
            .setCancelable(false)
            .setPositiveButton(R.string.download_update, null)
            .setNegativeButton(R.string.check_again, null)
            .create()
            .apply {
                setOnShowListener {
                    getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                        openExternalUrl(status.downloadUrl)
                    }
                    getButton(AlertDialog.BUTTON_NEGATIVE).setOnClickListener {
                        checkAppUpdates()
                    }
                }
                show()
            }
    }

    private fun startDownload() {
        val rawUrl = binding.urlInput.text?.toString()?.trim().orEmpty()
        if (!UrlValidator.isSupported(rawUrl)) {
            binding.statusText.text = "Please paste a valid YouTube, Facebook, or TikTok link."
            return
        }

        val format = if (binding.formatGroup.checkedButtonId == R.id.btnMp3) {
            OutputFormat.MP3
        } else {
            OutputFormat.MP4
        }

        val processId = UUID.randomUUID().toString()
        activeProcessId = processId
        binding.downloadBtn.isEnabled = false
        binding.cancelBtn.visibility = View.VISIBLE
        binding.progressBar.isIndeterminate = true
        binding.statusText.text = "Starting ${format.ext.uppercase()} download…"

        lifecycleScope.launch {
            try {
                val file = DownloadManager.download(this@MainActivity, rawUrl, format, processId) { progress, eta, _ ->
                    runOnUiThread {
                        if (progress >= 0f) {
                            binding.progressBar.isIndeterminate = false
                            binding.progressBar.progress = progress.toInt().coerceIn(0, 100)
                            binding.statusText.text = "Downloading… ${progress.toInt()}% (ETA ${eta}s)"
                        } else {
                            binding.progressBar.isIndeterminate = true
                            binding.statusText.text = "Converting to ${format.ext.uppercase()}…"
                        }
                    }
                }
                binding.progressBar.isIndeterminate = false
                binding.progressBar.progress = 100
                binding.statusText.text = "Saved: ${file.name}\nFolder: Downloads/MediaConverter"
            } catch (e: Exception) {
                binding.progressBar.isIndeterminate = false
                binding.statusText.text = "Error: ${e.message ?: "Download failed or cancelled."}"
            } finally {
                activeProcessId = null
                binding.downloadBtn.isEnabled = true
                binding.cancelBtn.visibility = View.GONE
            }
        }
    }

    private fun updateYtDlpEngine() {
        binding.updateEngineBtn.isEnabled = false
        binding.statusText.text = "Updating yt-dlp engine…"
        lifecycleScope.launch {
            try {
                val result = withContext(Dispatchers.IO) {
                    YoutubeDL.init(applicationContext)
                    YoutubeDL.updateYoutubeDL(applicationContext, YoutubeDL.UpdateChannel.STABLE)
                }
                binding.statusText.text = "yt-dlp update status: ${result?.name ?: "OK"}"
            } catch (e: Exception) {
                binding.statusText.text = "Engine update failed: ${e.message}"
            } finally {
                binding.updateEngineBtn.isEnabled = true
            }
        }
    }

    private fun openExternalUrl(url: String) {
        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
    }
}
