"""Offline packaging and dependency hygiene checks."""
import ast
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PackagingTests(unittest.TestCase):
    def test_provision_and_license_scripts_compile(self):
        for rel in ("packaging/provision.py", "packaging/windows/provision.py", "packaging/issue_activation.py"):
            ast.parse((ROOT / rel).read_text(encoding="utf-8"))

    def test_installer_provisions_runtimes(self):
        script = (ROOT / "packaging/provision.py").read_text(encoding="utf-8")
        for marker in ("ollama", "qwen3:4b", "qwen-tts", "sha256", "model-files.json"):
            self.assertIn(marker, script)

    def test_one_time_licensing_and_stripped_bloat(self):
        for removed in (
            "mavis/subscription.py",
            "billing_service/app.py",
            "packaging/windows/mavis-wsl.iss",
            "packaging/windows/MAVIS.ps1",
            "packaging/windows/install-wsl.sh",
            "packaging/icon.svg",
        ):
            self.assertFalse((ROOT / removed).exists(), f"Removed file still present: {removed}")

        reqs = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        for unneeded in ("requests", "python-dotenv", "langcodes", "cryptography"):
            self.assertNotIn(unneeded, reqs)

        deb_source = (ROOT / "packaging/deb.py").read_text(encoding="utf-8")
        self.assertNotIn("subscription.json", deb_source)
        self.assertIn("LICENSE", deb_source)
        self.assertIn("THIRD_PARTY_LICENSES.md", deb_source)

        win_build = (ROOT / "packaging/windows/build.ps1").read_text(encoding="utf-8")
        self.assertNotIn("subscription.json", win_build)
        self.assertNotIn("win64-gpl.zip", win_build)
        self.assertIn("packaging/windows/mavis-native.iss", win_build)
        self.assertIn("LICENSE", win_build)
        self.assertIn("THIRD_PARTY_LICENSES.md", win_build)

    def test_postinst_installs_runtimes(self):
        self.assertIn("packaging/provision.py", (ROOT / "packaging/postinst").read_text(encoding="utf-8"))

    def test_no_case_insensitive_path_collisions(self):
        seen = {}
        for path in sorted(ROOT.rglob("*")):
            if ".git" in path.parts or "__pycache__" in path.parts:
                continue
            rel = path.relative_to(ROOT).as_posix()
            key = rel.lower()
            self.assertNotIn(key, seen, f"Case-insensitive collision: {seen.get(key)} vs {rel}")
            seen[key] = rel


    def test_all_platform_wrappers_present_and_valid(self):
        import json
        import xml.etree.ElementTree as ET
        for py_rel in (
            "packaging/macos/macos_launcher.py",
            "packaging/macos/provision.py",
            "packaging/chromeos/build_deb.py",
            "packaging/android/sync_android_python.py",
            "packaging/android/app/app/src/main/python/android_runtime.py",
        ):
            ast.parse((ROOT / py_rel).read_text(encoding="utf-8"))
        for sh_rel in (
            "packaging/macos/build_dmg.sh",
            "packaging/chromeos/chromeos-launch.sh",
            "packaging/android/install-termux.sh",
            "packaging/android/mavis-android.sh",
        ):
            self.assertTrue((ROOT / sh_rel).is_file(), f"Missing {sh_rel}")
        for xml_rel in (
            "packaging/android/app/app/src/main/AndroidManifest.xml",
            "packaging/android/app/app/src/main/res/xml/network_security_config.xml",
            "packaging/android/app/app/src/main/res/values/strings.xml",
            "packaging/android/app/app/src/main/res/values/themes.xml",
        ):
            ET.fromstring((ROOT / xml_rel).read_text(encoding="utf-8"))
        for kt_rel in (
            "MavisApp.kt",
            "MavisForegroundService.kt",
            "MavisTickWorker.kt",
            "BootReceiver.kt",
            "LocalAiManager.kt",
            "MainActivity.kt",
        ):
            self.assertTrue(
                (ROOT / "packaging/android/app/app/src/main/java/com/tomeygeneral/mavis" / kt_rel).is_file(),
                f"Missing {kt_rel}",
            )
        self.assertTrue((ROOT / "packaging/macos/MavisNativeApp.swift").is_file())
        self.assertTrue((ROOT / "packaging/chromeos/mavis-chromeos.desktop").is_file())
        self.assertTrue((ROOT / "packaging/chromeos/mavis-tick.service").is_file())
        self.assertTrue((ROOT / "packaging/chromeos/mavis-tick.timer").is_file())
        chrome_manifest = json.loads((ROOT / "packaging/chromeos/manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual(chrome_manifest["display"], "standalone")
        self.assertTrue((ROOT / ".github/workflows/macos-installer.yml").is_file())
        self.assertTrue((ROOT / ".github/workflows/windows-installer.yml").is_file())
        self.assertTrue((ROOT / ".github/workflows/android-apk.yml").is_file())
        self.assertTrue((ROOT / ".github/workflows/kaios-build.yml").is_file())
        self.assertTrue((ROOT / "packaging/kaios/native/mavis_kaios_daemon.c").is_file())
        self.assertTrue((ROOT / "packaging/kaios/native/Makefile").is_file())
        self.assertTrue((ROOT / "packaging/kaios/native/install-kaios-adb.sh").is_file())
        self.assertTrue((ROOT / "packaging/kaios/native/mavis-kaios-start.sh").is_file())


    def test_kaios_packages_build_cleanly(self):
        import json, tempfile, zipfile
        import importlib.util
        spec = importlib.util.spec_from_file_location('build_kaios', ROOT / 'packaging/kaios/build_kaios.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        build_kaios = mod.build
        ast.parse((ROOT / "packaging/kaios/build_kaios.py").read_text(encoding="utf-8"))
        m2 = json.loads((ROOT / "packaging/kaios/app/manifest.webapp").read_text(encoding="utf-8"))
        m3 = json.loads((ROOT / "packaging/kaios/app/manifest.webmanifest").read_text(encoding="utf-8"))
        self.assertEqual(m2["type"], "privileged")
        self.assertIn("systemXHR", m2["permissions"])
        self.assertIn("systemXHR", m3["b2g_features"]["permissions"])
        with tempfile.TemporaryDirectory() as tmp:
            v2, v3 = build_kaios(Path(tmp))
            with zipfile.ZipFile(v2) as z2:
                self.assertEqual(set(z2.namelist()), {"metadata.json", "application.zip"})
                with zipfile.ZipFile(z2.open("application.zip")) as inner:
                    self.assertIn("manifest.webapp", inner.namelist())
                    self.assertIn("app.js", inner.namelist())
                    self.assertIn("icons/icon-56.png", inner.namelist())
            with zipfile.ZipFile(v3) as z3:
                self.assertIn("manifest.webmanifest", z3.namelist())
                self.assertIn("app.js", z3.namelist())
                self.assertIn("icons/icon-112.png", z3.namelist())


if __name__ == "__main__":
    unittest.main()
