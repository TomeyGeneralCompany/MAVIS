"""Live localhost flow: unactivated/locked dashboard, MAV1 key activation, license & appeal endpoints."""
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from local_studio import Studio, serve
from mavis.activation import format_license_key, generate_keypair_pem, mint_license


class ActivationHttpTests(unittest.TestCase):
    def test_browser_requires_signed_machine_activation_and_shows_lockout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            priv_pem, pub_pem = generate_keypair_pem()
            public = root / "public.pem"
            public.write_bytes(pub_pem)
            device = "d" * 64
            wrong_device_license = mint_license(priv_pem, "e" * 64, license_id="other-pc")
            valid_license = mint_license(
                priv_pem,
                device,
                license_id="issued-to-one-device",
                customer="Studio Owner",
                order_ref="ORD-55",
            )
            mav1_key = format_license_key(valid_license)

            with patch("mavis.activation.PUBLIC_KEY", public), \
                 patch("mavis.activation.machine_code", return_value=device), \
                 patch("local_studio.machine_code", return_value=device):
                with serve(Studio(root), 0) as server:
                    thread = threading.Thread(target=server.serve_forever, daemon=True)
                    thread.start()
                    url = "http://127.0.0.1:" + str(server.server_port)
                    try:
                        with urlopen(url + "/") as response:
                            page = response.read().decode()
                        self.assertIn("Activate this computer", page)
                        self.assertIn("One-time perpetual single-machine license", page)
                        self.assertIn(device, page)
                        token = re.search(r"const token='([^']+)'", page).group(1)

                        # Unactivated requests are blocked with 403
                        for blocked_path in ("/overview", "/license"):
                            with self.assertRaises(HTTPError) as blocked:
                                urlopen(url + blocked_path)
                            self.assertEqual(blocked.exception.code, 403)
                        req = Request(url + "/jobs", data=b"{}", headers={"X-Studio-Token": token})
                        with self.assertRaises(HTTPError) as blocked:
                            urlopen(req)
                        self.assertEqual(blocked.exception.code, 403)

                        # Hardware-mismatch activation key is rejected with 403
                        bad_req = Request(
                            url + "/activation",
                            data=json.dumps({"license": json.dumps(wrong_device_license)}).encode(),
                            headers={"X-Studio-Token": token, "Content-Type": "application/json"},
                        )
                        with self.assertRaises(HTTPError) as rejected:
                            urlopen(bad_req)
                        self.assertEqual(rejected.exception.code, 403)

                        # Simulate copied activation.json from another machine -> Hardware Lockout banner
                        (root / "activation.json").write_text(json.dumps(wrong_device_license), encoding="utf-8")
                        with urlopen(url + "/") as response:
                            lockout_page = response.read().decode()
                        self.assertIn("Hardware Lockout", lockout_page)
                        self.assertIn("different computer", lockout_page)

                        # Hardware transfer appeal prepares ticket cleanly
                        appeal_req = Request(
                            url + "/activation/appeal",
                            data=json.dumps({"email": "owner@example.com", "note": "New PC"}).encode(),
                            headers={"X-Studio-Token": token, "Content-Type": "application/json"},
                        )
                        with urlopen(appeal_req) as response:
                            appeal_data = json.load(response)
                        self.assertEqual(appeal_data["ticket"]["device"], device)

                        # Activate using compact MAV1... one-time perpetual key
                        act_req = Request(
                            url + "/activation",
                            data=json.dumps({"license": mav1_key}).encode(),
                            headers={"X-Studio-Token": token, "Content-Type": "application/json"},
                        )
                        with urlopen(act_req) as response:
                            act_data = json.load(response)
                        self.assertTrue(act_data["active"])
                        self.assertEqual(act_data["license_type"], "perpetual")

                        # Dashboard & /license now open
                        with urlopen(url + "/") as response:
                            page = response.read().decode()
                        self.assertIn("Media Automation and Video Integration System", page)
                        self.assertNotIn("Activate this computer", page)

                        with urlopen(url + "/license") as response:
                            lic_info = json.load(response)
                        self.assertTrue(lic_info["active"])
                        self.assertEqual(lic_info["license_type"], "perpetual")
                        self.assertEqual(lic_info["license_id"], "issued-to-one-device")
                        self.assertEqual(lic_info["customer"], "Studio Owner")
                    finally:
                        server.shutdown()
                        thread.join()


    def test_lan_pair_requires_token_and_allows_kaios_origin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            priv_pem, pub_pem = generate_keypair_pem()
            public = root / "public.pem"
            public.write_bytes(pub_pem)
            device = "f" * 64
            valid = mint_license(priv_pem, device, license_id="kaios-host-license")
            (root / "activation.json").write_text(json.dumps(valid), encoding="utf-8")
            with patch("mavis.activation.PUBLIC_KEY", public), \
                 patch("mavis.activation.machine_code", return_value=device), \
                 patch("local_studio.machine_code", return_value=device):
                with serve(Studio(root), 0, lan_pair=True, bind_host="127.0.0.1") as server:
                    thread = threading.Thread(target=server.serve_forever, daemon=True)
                    thread.start()
                    url = "http://127.0.0.1:" + str(server.server_port)
                    try:
                        # KaiOS app:// origin receives scoped CORS header + licensed JSON
                        req = Request(
                            url + "/license",
                            headers={
                                "X-Studio-Token": server.studio_token,
                                "Origin": "app://mavis.tomeygeneral.com",
                            },
                        )
                        with urlopen(req) as resp:
                            self.assertEqual(resp.headers.get("Access-Control-Allow-Origin"), "app://mavis.tomeygeneral.com")
                            data = json.load(resp)
                        self.assertTrue(data["active"])
                        self.assertEqual(data["license_id"], "kaios-host-license")

                        # Random web origin does NOT receive CORS allow header
                        web_req = Request(
                            url + "/license",
                            headers={
                                "X-Studio-Token": server.studio_token,
                                "Origin": "https://evil.example",
                            },
                        )
                        with urlopen(web_req) as resp:
                            self.assertIsNone(resp.headers.get("Access-Control-Allow-Origin"))

                        # POST without valid pairing token is blocked
                        bad_post = Request(
                            url + "/schedule",
                            data=json.dumps({"videos_per_day": 2}).encode(),
                            headers={"X-Studio-Token": "wrong-token", "Content-Type": "application/json"},
                        )
                        with self.assertRaises(HTTPError) as blocked:
                            urlopen(bad_post)
                        self.assertEqual(blocked.exception.code, 403)
                    finally:
                        server.shutdown()
                        thread.join()


if __name__ == "__main__":
    unittest.main()
