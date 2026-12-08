"""Tests for MAVIS one-time perpetual license checkout & hardware-locked fulfillment."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from billing_service.app import application
from mavis.activation import generate_keypair_pem, verify_license


class OneTimeLicenseBillingTests(unittest.TestCase):
    def test_one_time_checkout_mints_hardware_locked_perpetual_license(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            priv_pem, pub_pem = generate_keypair_pem()
            priv_path = root / "private.pem"
            pub_path = root / "public.pem"
            priv_path.write_bytes(priv_pem)
            pub_path.write_bytes(pub_pem)
            device = "a" * 64
            other_device = "b" * 64

            env = {
                "STRIPE_PRICE_ID": "price_mavis_onetime",
                "MAVIS_BILLING_DB": str(root / "billing.db"),
                "MAVIS_BILLING_PUBLIC_URL": "https://example.com/billing",
                "MAVIS_ACTIVATION_PRIVATE_KEY": str(priv_path),
            }
            with patch.dict(os.environ, env), patch("billing_service.app.stripe") as stripe:
                def call(path, method="GET", body=None, expected_status="200 OK"):
                    raw = b"" if body is None else json.dumps(body).encode("utf-8")
                    statuses = []
                    environ = {
                        "PATH_INFO": path,
                        "REQUEST_METHOD": method,
                        "HTTP_AUTHORIZATION": "Bearer " + ("a" * 43),
                        "CONTENT_LENGTH": str(len(raw)),
                        "wsgi.input": io.BytesIO(raw),
                    }
                    result = application(environ, lambda status, _: statuses.append(status))
                    self.assertEqual(statuses, [expected_status])
                    return json.loads(b"".join(result))

                # Recurring billing portal is permanently removed
                call("/portal", "POST", expected_status="404 Not Found")

                # Unpurchased status
                self.assertFalse(call("/status")["active"])

                # Invalid device code rejected
                call("/checkout", "POST", body={"device": "bad"}, expected_status="400 Bad Request")

                # One-time checkout creates mode=payment bound to hardware device
                stripe.return_value = {"id": "cs_onetime_1", "url": "https://checkout.stripe.com/pay/test"}
                checkout_res = call("/checkout", "POST", body={"device": device})
                self.assertIn("url", checkout_res)
                self.assertEqual(checkout_res["license_type"], "perpetual")
                stripe_args = stripe.call_args.args[1]
                self.assertEqual(stripe_args["mode"], "payment")
                self.assertEqual(stripe_args["metadata[device]"], device)
                self.assertEqual(stripe_args["metadata[license_type]"], "perpetual")

                # Cannot re-bind the same checkout token to a different computer
                call("/checkout", "POST", body={"device": other_device}, expected_status="409 Conflict")

                # Pending checkout stays inactive
                stripe.return_value = {
                    "mode": "payment",
                    "status": "open",
                    "payment_status": "unpaid",
                    "url": "https://checkout.stripe.com/pay/test",
                }
                pending = call("/status")
                self.assertFalse(pending["active"])
                self.assertEqual(pending["state"], "pending")

                # Paid one-time checkout mints and caches a valid hardware-locked perpetual license
                stripe.return_value = {
                    "mode": "payment",
                    "status": "complete",
                    "payment_status": "paid",
                    "customer_details": {"email": "buyer@example.com"},
                }
                paid = call("/status")
                self.assertTrue(paid["active"])
                self.assertEqual(paid["state"], "paid")
                self.assertEqual(paid["license_type"], "perpetual")
                self.assertTrue(paid["license_key"].startswith("MAV1."))

                verified = verify_license(paid["license_key"], device=device, public_key=pub_path)
                self.assertEqual(verified["device"], device)
                self.assertEqual(verified["license_type"], "perpetual")
                self.assertEqual(verified["customer"], "buyer@example.com")
                self.assertEqual(verified["order_ref"], "cs_onetime_1")

                # Subsequent /status call serves cached license without re-minting
                stripe.reset_mock()
                cached = call("/status")
                self.assertEqual(cached["license_key"], paid["license_key"])
                stripe.assert_not_called()

    def test_recurring_subscription_module_removed(self):
        self.assertFalse((Path(__file__).resolve().parents[1] / "mavis/subscription.py").exists())


if __name__ == "__main__":
    unittest.main()
