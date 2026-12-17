"""Automated test suite for Media Converter backend, force-updater, PWA, and LAN companion."""
from __future__ import annotations

import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIR = ROOT / "source"
if str(SOURCE_DIR) not in sys.path:
    sys.path.insert(0, str(SOURCE_DIR))

import app as mc_app  # noqa: E402
import updater  # noqa: E402


class _ManifestServer:
    """Tiny local HTTP server serving a configurable version.json manifest."""

    def __init__(self, payload: dict | None = None, status: int = 200):
        self.payload = payload or {}
        self.status = status
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if outer.status != 200:
                    self.send_response(outer.status)
                    self.end_headers()
                    return
                body = json.dumps(outer.payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        self.url = f"http://127.0.0.1:{self.port}/version.json"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()


class MediaConverterTests(unittest.TestCase):
    def setUp(self):
        self.client = mc_app.app.test_client()
        self.prev_update_env = os.environ.get("MEDIA_CONVERTER_UPDATE_URL")

    def tearDown(self):
        if self.prev_update_env is None:
            os.environ.pop("MEDIA_CONVERTER_UPDATE_URL", None)
        else:
            os.environ["MEDIA_CONVERTER_UPDATE_URL"] = self.prev_update_env
        mc_app.lan_controller.stop()

    def test_platform_detection_and_url_validation(self):
        self.assertEqual(mc_app.detect_platform("https://www.youtube.com/watch?v=jNQXAC9IVRw"), "youtube")
        self.assertEqual(mc_app.detect_platform("https://youtu.be/jNQXAC9IVRw"), "youtube")
        self.assertEqual(mc_app.detect_platform("https://www.facebook.com/watch/?v=123"), "facebook")
        self.assertEqual(mc_app.detect_platform("https://fb.watch/abc123/"), "facebook")
        self.assertEqual(mc_app.detect_platform("https://www.tiktok.com/@user/video/123456"), "tiktok")
        self.assertEqual(mc_app.detect_platform("https://vm.tiktok.com/ZM12345/"), "tiktok")
        self.assertIsNone(mc_app.detect_platform("https://vimeo.com/123456"))
        self.assertIsNone(mc_app.detect_platform("not a url"))

        res = self.client.post("/api/start", json={"url": "https://example.com/vid", "format": "mp4", "mode": "link"})
        self.assertEqual(res.status_code, 400)
        self.assertIn("YouTube, Facebook, and TikTok only", res.get_json()["error"])

    def test_version_comparison_and_manifest_evaluation(self):
        self.assertEqual(updater.compare_versions("2.0", "3.0.0"), -1)
        self.assertEqual(updater.compare_versions("v3.0", "3.0.0"), 0)
        self.assertEqual(updater.compare_versions("3.1.0", "3.0.9"), 1)

        forced = updater.evaluate_manifest("3.0.0", {
            "latest_version": "3.2.0",
            "min_version": "3.1.0",
            "force_update": False,
        })
        self.assertTrue(forced["update_available"])
        self.assertTrue(forced["force_update"])

        explicit_force = updater.evaluate_manifest("3.0.0", {
            "latest_version": "3.0.1",
            "min_version": "2.0.0",
            "force_update": True,
        })
        self.assertTrue(explicit_force["update_available"])
        self.assertTrue(explicit_force["force_update"])

        forced_any_new = updater.evaluate_manifest("3.0.0", {
            "latest_version": "3.1.0",
            "min_version": "3.0.0",
            "force_update": False,
        })
        self.assertTrue(forced_any_new["update_available"])
        self.assertTrue(forced_any_new["force_update"])

        up_to_date = updater.evaluate_manifest("3.1.0", {
            "latest_version": "3.1.0",
            "min_version": "3.1.0",
            "force_update": True,
        })
        self.assertFalse(up_to_date["update_available"])
        self.assertFalse(up_to_date["force_update"])

    def test_force_update_endpoint_and_api_start_426_block(self):
        trusted_url = "https://github.com/Ender909v1/Media-Converter/releases/download/v9.1.0/Media.Converter.exe"
        manifest = {
            "latest_version": "9.1.0",
            "min_version": "9.0.0",
            "force_update": False,
            "release_notes": "Security and extractor update",
            "download_urls": {"windows": trusted_url},
        }
        with _ManifestServer(manifest) as srv:
            os.environ["MEDIA_CONVERTER_UPDATE_URL"] = srv.url
            upd = self.client.get("/api/update?refresh=1")
            self.assertEqual(upd.status_code, 200)
            data = upd.get_json()
            self.assertTrue(data["force_update"])
            self.assertTrue(data["update_available"])
            self.assertEqual(data["download_url"], trusted_url)

            blocked = self.client.post("/api/start", json={
                "url": "https://www.youtube.com/watch?v=jNQXAC9IVRw",
                "format": "mp4",
                "mode": "link",
            })
            self.assertEqual(blocked.status_code, 426)
            self.assertTrue(blocked.get_json()["force_update"])

        # Untrusted external URL must be sanitized to DEFAULT_DOWNLOAD_PAGE
        untrusted = updater.evaluate_manifest("3.0.0", {
            "latest_version": "9.1.0",
            "download_urls": {"windows": "https://evil.example.com/payload.exe"},
        })
        self.assertEqual(untrusted["download_url"], updater.DEFAULT_DOWNLOAD_PAGE)

    def test_update_fails_open_when_manifest_unavailable(self):
        with _ManifestServer(status=404) as srv:
            os.environ["MEDIA_CONVERTER_UPDATE_URL"] = srv.url
            upd = self.client.get("/api/update?refresh=1")
            self.assertEqual(upd.status_code, 200)
            data = upd.get_json()
            self.assertFalse(data["force_update"])
            self.assertFalse(data["update_available"])
            self.assertIsNotNone(data["error"])

    def test_pwa_routes_icons_and_html_branding(self):
        html_res = self.client.get("/")
        self.assertEqual(html_res.status_code, 200)
        html = html_res.get_data(as_text=True)
        self.assertIn("Media Converter", html)
        self.assertIn("force-update-dialog", html)
        self.assertIn("env(safe-area-inset-top", html)
        self.assertIn("Supported apps", html)
        self.assertIn("brand-youtube", html)
        self.assertIn("brand-facebook", html)
        self.assertIn("brand-tiktok", html)
        self.assertIn("YouTube", html)
        self.assertIn("Facebook", html)
        self.assertIn("TikTok", html)

        manifest_res = self.client.get("/manifest.webmanifest")
        self.assertEqual(manifest_res.status_code, 200)
        manifest = json.loads(manifest_res.get_data(as_text=True))
        self.assertEqual(manifest["name"], "Media Converter")
        self.assertEqual(manifest["theme_color"], "#7C3AED")

        sw_res = self.client.get("/sw.js")
        self.assertEqual(sw_res.status_code, 200)
        self.assertEqual(sw_res.headers.get("Service-Worker-Allowed"), "/")

        for icon_name in (
            "icon.svg",
            "icon.ico",
            "icon-192.png",
            "icon-512.png",
            "icon-maskable-512.png",
            "apple-touch-icon.png",
            "splash.png",
        ):
            r = self.client.get(f"/static/icons/{icon_name}")
            self.assertEqual(r.status_code, 200, f"Missing icon: {icon_name}")
            self.assertGreater(len(r.data), 100)

        self.assertTrue(Path(mc_app.get_ffmpeg()).is_file())
        self.assertTrue(hasattr(mc_app.get_yt_dlp(), "YoutubeDL"))

    def test_phone_companion_and_remote_security_guard(self):
        info_res = self.client.get("/api/phone-info", environ_base={"REMOTE_ADDR": "127.0.0.1"})
        self.assertEqual(info_res.status_code, 200)
        info = info_res.get_json()
        self.assertTrue(info["is_local"])
        self.assertFalse(info["lan_enabled"])

        # Enable LAN server from localhost
        on_res = self.client.post(
            "/api/phone-access",
            json={"enabled": True},
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
        )
        self.assertEqual(on_res.status_code, 200)
        on_data = on_res.get_json()
        self.assertTrue(on_data["lan_enabled"])
        self.assertIn("<svg", on_data["qr_svg"])

        # Disable LAN server from localhost
        off_res = self.client.post(
            "/api/phone-access",
            json={"enabled": False},
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
        )
        self.assertEqual(off_res.status_code, 200)
        self.assertFalse(off_res.get_json()["lan_enabled"])

        # Non-localhost client must be blocked from PC cookie/LAN settings
        remote_env = {"REMOTE_ADDR": "192.168.1.45"}
        self.assertEqual(
            self.client.post("/api/settings", json={"cookie_source": "none"}, environ_base=remote_env).status_code,
            403,
        )
        self.assertEqual(
            self.client.post("/api/signout", json={}, environ_base=remote_env).status_code,
            403,
        )
        self.assertEqual(
            self.client.post("/api/phone-access", json={"enabled": True}, environ_base=remote_env).status_code,
            403,
        )
        remote_settings = self.client.get("/api/settings", environ_base=remote_env).get_json()
        self.assertTrue(remote_settings.get("local_only"))
        self.assertEqual(remote_settings.get("cookie_file"), "")

    def test_update_download_and_install_guards(self):
        remote_env = {"REMOTE_ADDR": "192.168.1.45"}
        self.assertEqual(self.client.get("/api/update/progress", environ_base=remote_env).status_code, 403)
        self.assertEqual(
            self.client.post("/api/update/download", json={"url": "https://github.com/Ender909v1/Media-Converter/releases/latest/download/Media.Converter.exe"}, environ_base=remote_env).status_code,
            403,
        )
        self.assertEqual(self.client.post("/api/update/install", environ_base=remote_env).status_code, 403)

        bad_dl = self.client.post(
            "/api/update/download",
            json={"url": "https://evil.example.com/malware.exe"},
            environ_base={"REMOTE_ADDR": "127.0.0.1"},
        )
        self.assertEqual(bad_dl.status_code, 400)

        script = updater.build_windows_updater_script(
            Path(r"C:\Apps\Media Converter.exe"),
            Path(r"C:\Apps\Media Converter.exe.new"),
        )
        self.assertIn("move /Y", script)
        self.assertIn('start ""', script)
        self.assertIn('del "%~f0"', script)

        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            good_exe = Path(tmp) / "good.exe"
            good_exe.write_bytes(b"MZ" + b"\x00" * 100)
            bad_exe = Path(tmp) / "bad.exe"
            bad_exe.write_bytes(b"<html>not an exe</html>")
            self.assertTrue(updater.is_valid_pe_exe(good_exe))
            self.assertFalse(updater.is_valid_pe_exe(bad_exe))


if __name__ == "__main__":
    unittest.main()
