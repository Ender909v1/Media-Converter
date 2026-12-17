<div align="center">

<img src="source/static/icons/icon.svg" alt="Media Converter icon" width="88" height="88">

# Media Converter

**Download YouTube, Facebook, and TikTok videos as MP4 or MP3 — on Windows and Mobile.**
Free, no ads, with built-in force-update support and a matching purple rounded-square icon.

![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-7C3AED)
![Mobile](https://img.shields.io/badge/Mobile-PWA%20%2B%20Android%20APK-7C3AED)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB)

[**Download for Windows (.exe)**](https://github.com/Ender909v1/Media-Converter/releases/latest/download/Media.Converter.exe) · [**Download for Android (.apk)**](https://github.com/Ender909v1/Media-Converter/releases/latest/download/Media-Converter-Android.apk) · [**All Releases**](https://github.com/Ender909v1/Media-Converter/releases/latest)

</div>

---

## Download

- **Windows (`.exe`):** [`Media.Converter.exe`](https://github.com/Ender909v1/Media-Converter/releases/latest/download/Media.Converter.exe) — double-click to run (FFmpeg included).
- **Android (`.apk`):** [`Media-Converter-Android.apk`](https://github.com/Ender909v1/Media-Converter/releases/latest/download/Media-Converter-Android.apk) — standalone mobile app, or use the built-in **Phone App** Wi-Fi PWA for iOS & Android.
- **Releases Page:** [github.com/Ender909v1/Media-Converter/releases/latest](https://github.com/Ender909v1/Media-Converter/releases/latest)

---

## Features

| | |
|---|---|
| **YouTube, Facebook & TikTok** | Paste a single link from YouTube, Facebook, or TikTok and convert to **MP4** (H.264 + AAC) or **MP3** (~245 kbps VBR audio). |
| **Batch / Playlist** | Paste a YouTube playlist link or multiple links from YouTube, Facebook, and TikTok (one per line), and download all as a `.zip`. |
| **Phone App (2 ways)** | **1) Installable PWA + Wi-Fi QR Companion** for iOS & Android directly from the desktop/web app.<br>**2) Standalone Android App** (`android/`) built with `youtubedl-android` + FFmpeg (supports Android Share Sheet). |
| **Force Update** | Checks `version.json` on GitHub (`latest_version`, `min_version`). **Every** newer release forces an update with a non-dismissible modal and HTTP `426` API guard. |
| **Sign-in & Cookies** | Supports in-app YouTube sign-in (desktop), Firefox/Chrome/Edge/Brave cookies, or exported `cookies.txt` for restricted/private videos. |
| **Cancel & Dark Mode** | Cancel running downloads anytime; follows system light/dark mode. |

---

## Project Structure

```
Media-Converter/
├── version.json                 # Remote update & force-update manifest
├── scripts/
│   └── generate_icons.py        # Generates PC (.ico, .svg) & Mobile (PWA, iOS, Android) icons
├── source/
│   ├── app.py                   # Flask backend (yt-dlp, update API, PWA, Wi-Fi Phone Server)
│   ├── updater.py               # Version comparison & force-update evaluator
│   ├── desktop.py               # Native Windows window (pywebview)
│   ├── build.bat                # Builds single-file "Media Converter.exe"
│   ├── requirements.txt
│   ├── static/                  # Purple rounded-square icons, manifest.webmanifest, sw.js
│   └── templates/index.html     # Responsive Desktop + Mobile PWA UI
├── android/                     # Standalone Android Kotlin app (youtubedl-android + FFmpeg)
├── tests/
│   └── test_app.py              # Automated backend, update, PWA, and security tests
└── .github/workflows/build.yml  # CI build for Windows .exe and Android .apk
```

---

## Run & Build on Windows

Requires **Windows** and **Python 3.11+**:

```bat
cd source
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
build.bat
```

`build.bat` creates **`Media Converter.exe`** in the repository root.

Run without building:

| Mode | Command |
|---|---|
| Desktop window | `source\.venv\Scripts\python source\desktop.py` |
| Local web app | `source\.venv\Scripts\python source\app.py` (open `http://127.0.0.1:5000`) |
| LAN Phone mode | `source\.venv\Scripts\python source\app.py --lan` (or toggle **Phone App → Start Phone Server** in the UI) |

---

## Standalone Android App

The `android/` folder is a complete Android Studio / Gradle project (`com.ender909v1.mediaconverter`) using `io.github.junkfood02.youtubedl-android:0.18.1` + bundled FFmpeg:

- Open `android/` in Android Studio or run via GitHub Actions (`.github/workflows/build.yml`).
- Or run locally with Gradle: `cd android && gradle testDebugUnitTest assembleDebug`.

---

## Run Automated Tests

```bat
source\.venv\Scripts\python -m unittest discover -s tests -v
```
