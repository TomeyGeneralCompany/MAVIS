import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from mavis.activation import (
    ActivationRequired,
    activation_status,
    format_license_key,
    generate_keypair_pem,
    install_activation,
    machine_code,
    mint_license,
    payload_bytes,
    require_activation,
    submit_appeal,
    verify_license,
)


class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.priv_pem, self.pub_pem = generate_keypair_pem()
        self.priv = self.root / "private.pem"
        self.pub = self.root / "public.pem"
        self.priv.write_bytes(self.priv_pem)
        self.pub.write_bytes(self.pub_pem)
        self.device = "a" * 64
        self.license = mint_license(
            self.priv_pem,
            self.device,
            license_id="test-license",
            customer="Buyer One",
            order_ref="ORD-100",
            bind_scripture=True,
        )
        self.payload = self.license["payload"]
        self.key_str = format_license_key(self.license)

    def test_valid_perpetual_json_and_mav1_key_and_hardware_mismatch(self):
        self.assertTrue(self.key_str.startswith("MAV1."))
        self.assertEqual(verify_license(self.license, self.device, self.pub), self.payload)
        self.assertEqual(verify_license(self.key_str, self.device, self.pub), self.payload)
        with self.assertRaisesRegex(ActivationRequired, "different computer") as err:
            verify_license(self.license, "b" * 64, self.pub)
        self.assertEqual(err.exception.code, "hardware_mismatch")

    def test_rejects_tampered_forged_and_non_perpetual_licenses(self):
        # Tampered device
        forged = json.loads(json.dumps(self.license))
        forged["payload"]["device"] = "b" * 64
        with self.assertRaises(ActivationRequired):
            verify_license(forged, "b" * 64, self.pub)

        # Tampered signature
        bad_sig = json.loads(json.dumps(self.license))
        bad_sig["signature"] = base64.b64encode(b"x" * 64).decode("ascii")
        with self.assertRaises(ActivationRequired):
            verify_license(bad_sig, self.device, self.pub)

        # Signed by wrong private key
        other_priv, _ = generate_keypair_pem()
        other_lic = mint_license(other_priv, self.device)
        with self.assertRaises(ActivationRequired):
            verify_license(other_lic, self.device, self.pub)

        # Non-perpetual license_type must fail closed even if validly signed
        from mavis.activation import _sign_ed25519_pem
        sub_payload = dict(self.payload, license_type="subscription")
        sub_lic = {
            "payload": sub_payload,
            "signature": base64.b64encode(_sign_ed25519_pem(self.priv_pem, payload_bytes(sub_payload))).decode("ascii"),
        }
        with self.assertRaises(ActivationRequired):
            verify_license(sub_lic, self.device, self.pub)

        # Wrong product must fail closed even if validly signed
        wrong_prod = dict(self.payload, product="other-app")
        wrong_lic = {
            "payload": wrong_prod,
            "signature": base64.b64encode(_sign_ed25519_pem(self.priv_pem, payload_bytes(wrong_prod))).decode("ascii"),
        }
        with self.assertRaises(ActivationRequired):
            verify_license(wrong_lic, self.device, self.pub)

        # Tampered scripture digest must fail closed
        bad_scripture = dict(self.payload, scripture_sha256="0" * 64)
        bad_scripture_lic = {
            "payload": bad_scripture,
            "signature": base64.b64encode(_sign_ed25519_pem(self.priv_pem, payload_bytes(bad_scripture))).decode("ascii"),
        }
        with self.assertRaises(ActivationRequired) as err:
            verify_license(bad_scripture_lic, self.device, self.pub)
        self.assertEqual(err.exception.code, "tampered")

    def test_v1_legacy_license_backward_compatibility(self):
        from mavis.activation import _sign_ed25519_pem
        v1_payload = {"version": 1, "device": self.device, "license_id": "legacy-v1"}
        v1_lic = {
            "payload": v1_payload,
            "signature": base64.b64encode(_sign_ed25519_pem(self.priv_pem, payload_bytes(v1_payload))).decode("ascii"),
        }
        self.assertEqual(verify_license(v1_lic, self.device, self.pub), v1_payload)

    def test_install_status_and_copied_install_lockout(self):
        with patch("mavis.activation.PUBLIC_KEY", self.pub), patch("mavis.activation.machine_code", return_value=self.device):
            self.assertEqual(activation_status(self.root)["code"], "missing")
            with self.assertRaises(ActivationRequired):
                require_activation(self.root)
            install_activation(self.root, self.key_str)
            self.assertEqual(require_activation(self.root), self.payload)
            status = activation_status(self.root)
            self.assertTrue(status["active"])
            self.assertEqual(status["license_type"], "perpetual")
            self.assertEqual(status["customer"], "Buyer One")
            if os.name != "nt":
                self.assertEqual((self.root / "activation.json").stat().st_mode & 0o777, 0o600)

        # Simulate copying the activated folder to a second PC with a different hardware fingerprint
        with patch("mavis.activation.PUBLIC_KEY", self.pub), patch("mavis.activation.machine_code", return_value="c" * 64):
            status = activation_status(self.root)
            self.assertFalse(status["active"])
            self.assertEqual(status["code"], "hardware_mismatch")
            with self.assertRaisesRegex(ActivationRequired, "different computer"):
                require_activation(self.root)

    def test_machine_code_binds_machine_file_and_rejects_bad_ids(self):
        mfile = self.root / "machine-id"
        mfile.write_text("0123456789abcdef0123456789abcdef\n", encoding="ascii")
        code1 = machine_code(mfile)
        self.assertEqual(len(code1), 64)
        mfile.write_text("fedcba9876543210fedcba9876543210\n", encoding="ascii")
        code2 = machine_code(mfile)
        self.assertNotEqual(code1, code2)
        mfile.write_text("not-valid\n", encoding="ascii")
        with self.assertRaises(ActivationRequired):
            machine_code(mfile)

    def test_appeal_manual_and_ssrf_blocked(self):
        with patch("mavis.activation.PUBLIC_KEY", self.pub), patch("mavis.activation.machine_code", return_value=self.device):
            with patch.dict(os.environ, {"MAVIS_APPEAL_WEBHOOK_URL": ""}, clear=False):
                res = submit_appeal(self.root, "owner@example.com", "Replaced motherboard")
                self.assertFalse(res["submitted"])
                self.assertEqual(res["ticket"]["device"], self.device)
            for bad_url in (
                "http://example.com/hook",
                "https://127.0.0.1/hook",
                "https://localhost/hook",
                "https://169.254.169.254/latest/meta-data",
                "https://user:pass@example.com/hook",
            ):
                with patch.dict(os.environ, {"MAVIS_APPEAL_WEBHOOK_URL": bad_url}, clear=False):
                    with self.assertRaises(ValueError):
                        submit_appeal(self.root, "owner@example.com", "test")

    def test_offline_issue_activation_cli_mint_and_verify(self):
        out_file = self.root / "issued.json"
        res = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve().parents[1] / "packaging/issue_activation.py"),
                "--private-key", str(self.priv),
                "--device", self.device,
                "--customer", "CLI Buyer",
                "--order-ref", "ORD-CLI",
                "--output", str(out_file),
            ],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("MAV1.", res.stdout)
        verify_res = subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve().parents[1] / "packaging/issue_activation.py"),
                "--verify", str(out_file),
                "--public-key", str(self.pub),
                "--device", self.device,
            ],
            capture_output=True, text=True, check=True,
        )
        self.assertIn("VALID one-time perpetual MAVIS license", verify_res.stdout)


    def test_macos_and_android_hardware_locks(self):
        ioreg = '"IOPlatformUUID" = "12345678-1234-1234-1234-123456789ABC"\n"IOPlatformSerialNumber" = "C02TEST12345"'
        with patch("mavis.activation.os.name", "posix"), \
             patch("mavis.activation.sys.platform", "darwin"), \
             patch("mavis.activation._run_probe", side_effect=[ioreg, "Mac15,6"]):
            mac_code = machine_code()
            self.assertEqual(len(mac_code), 64)

        with patch("mavis.activation.os.name", "posix"), \
             patch("mavis.activation.sys.platform", "linux"), \
             patch("mavis.activation._is_android", return_value=True), \
             patch("mavis.activation._run_probe", side_effect=["Google", "Pixel 9", "tensor", "gs201", "fp1", "0123456789abcdef"]):
            android_code = machine_code()
            self.assertEqual(len(android_code), 64)
            self.assertNotEqual(mac_code, android_code)



    def test_gumroad_activation_binds_hardware_and_runs_offline(self):
        from mavis.activation import (
            GUMROAD_RECEIPT_FORMAT,
            looks_like_gumroad_key,
            verify_gumroad_key,
            verify_license,
            install_activation,
            require_activation,
        )

        key = "ABCD1234-EFGH5678-IJKL9012-MNOP3456"
        self.assertTrue(looks_like_gumroad_key(key))
        self.assertFalse(looks_like_gumroad_key("MAV1.abc.def"))

        ok_resp = json.dumps({
            "success": True,
            "uses": 1,
            "purchase": {
                "product_id": "prod_mavis_test",
                "sale_id": "SALE-999",
                "email": "buyer@example.com",
                "refunded": False,
                "chargebacked": False,
                "disputed": False,
            },
        }).encode("utf-8")

        class _FakeResp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return ok_resp

        with patch.dict(os.environ, {"MAVIS_GUMROAD_PRODUCT_ID": "prod_mavis_test"}), \
             patch("mavis.activation.PUBLIC_KEY", self.pub), \
             patch("mavis.activation.machine_code", return_value=self.device), \
             patch("mavis.activation.urlopen", return_value=_FakeResp()) as mock_open:
            payload = install_activation(self.root, key)
            self.assertEqual(payload["source"], "gumroad")
            self.assertEqual(payload["order_ref"], "SALE-999")
            self.assertEqual(mock_open.call_count, 1)

        with patch("mavis.activation.PUBLIC_KEY", self.pub), \
             patch("mavis.activation.machine_code", return_value=self.device), \
             patch("mavis.activation.urlopen", side_effect=AssertionError("Must stay offline")):
            verified = require_activation(self.root)
            self.assertEqual(verified["license_id"], "gumroad:SALE-999")

        other_device = "b" * 64
        with patch("mavis.activation.PUBLIC_KEY", self.pub), \
             patch("mavis.activation.machine_code", return_value=other_device):
            with self.assertRaises(ActivationRequired) as ctx:
                require_activation(self.root)
            self.assertEqual(ctx.exception.code, "hardware_mismatch")

        receipt = json.loads((self.root / "activation.json").read_text(encoding="utf-8"))
        self.assertEqual(receipt["format"], GUMROAD_RECEIPT_FORMAT)
        receipt["payload"]["customer"] = "tampered@example.com"
        with patch("mavis.activation.PUBLIC_KEY", self.pub):
            with self.assertRaises(ActivationRequired) as ctx:
                verify_license(receipt, device=self.device)
            self.assertEqual(ctx.exception.code, "tampered")

        over_resp = json.dumps({"success": True, "uses": 3, "purchase": {"product_id": "prod_mavis_test"}}).encode("utf-8")
        class _OverResp(_FakeResp):
            def read(self): return over_resp
        with patch.dict(os.environ, {"MAVIS_GUMROAD_PRODUCT_ID": "prod_mavis_test"}), \
             patch("mavis.activation.PUBLIC_KEY", self.pub), \
             patch("mavis.activation.urlopen", return_value=_OverResp()):
            with self.assertRaises(ActivationRequired):
                verify_gumroad_key(key, device=self.device)

        ref_resp = json.dumps({"success": True, "uses": 1, "purchase": {"product_id": "prod_mavis_test", "refunded": True}}).encode("utf-8")
        class _RefResp(_FakeResp):
            def read(self): return ref_resp
        with patch.dict(os.environ, {"MAVIS_GUMROAD_PRODUCT_ID": "prod_mavis_test"}), \
             patch("mavis.activation.PUBLIC_KEY", self.pub), \
             patch("mavis.activation.urlopen", return_value=_RefResp()):
            with self.assertRaises(ActivationRequired):
                verify_gumroad_key(key, device=self.device)

        with patch.dict(os.environ, {"MAVIS_GUMROAD_PRODUCT_ID": ""}, clear=False), \
             patch("mavis.activation.GUMROAD_PRODUCT_ID", ""):
            with self.assertRaises(ActivationRequired):
                verify_gumroad_key(key, device=self.device)


if __name__ == "__main__":
    unittest.main()
