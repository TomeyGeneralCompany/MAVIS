"""Offline packaging and license hygiene checks. No external downloads or root access required."""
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

    def test_one_time_licensing_and_no_subscription_artifacts(self):
        self.assertFalse((ROOT / "mavis/subscription.py").exists())
        deb_source = (ROOT / "packaging/deb.py").read_text(encoding="utf-8")
        self.assertNotIn("subscription.json", deb_source)
        self.assertNotIn("--billing-url", deb_source)
        self.assertIn("LICENSE", deb_source)
        self.assertIn("THIRD_PARTY_LICENSES.md", deb_source)

        win_build = (ROOT / "packaging/windows/build.ps1").read_text(encoding="utf-8")
        self.assertNotIn("subscription.json", win_build)
        self.assertNotIn("win64-gpl.zip", win_build)
        self.assertIn("LICENSE", win_build)
        self.assertIn("THIRD_PARTY_LICENSES.md", win_build)

        self.assertTrue((ROOT / "LICENSE").is_file())
        self.assertTrue((ROOT / "THIRD_PARTY_LICENSES.md").is_file())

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

    def test_windows_installers_reference_distinct_scripts(self):
        self.assertTrue((ROOT / "packaging/windows/mavis-native.iss").is_file())
        self.assertTrue((ROOT / "packaging/windows/mavis-wsl.iss").is_file())
        self.assertIn("packaging/windows/mavis-native.iss",
                      (ROOT / "packaging/windows/build.ps1").read_text(encoding="utf-8"))
        self.assertIn("packaging/windows/mavis-wsl.iss",
                      (ROOT / ".github/workflows/release-crossplatform.yml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
