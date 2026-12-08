"""MAVIS one-time perpetual license checkout & hardware-locked fulfillment WSGI app.

Run behind an HTTPS reverse proxy. Never commit Stripe secrets or Ed25519 private keys.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from mavis.activation import format_license_key, mint_license

DEVICE_RE = re.compile(r"^[a-f0-9]{64}$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")


def stripe(path, data=None):
    request = Request(
        "https://api.stripe.com/v1/" + path,
        data=None if data is None else urlencode(data).encode("utf-8"),
        headers={"Authorization": "Bearer " + os.environ["STRIPE_SECRET_KEY"]},
    )
    with urlopen(request, timeout=10) as result:
        return json.load(result)


def _read_json_body(environ, limit=16_384):
    try:
        size = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError as exc:
        raise ValueError("Invalid Content-Length.") from exc
    if size <= 0 or size > limit:
        raise ValueError("Invalid request body size.")
    raw = environ["wsgi.input"].read(size)
    parsed = json.loads(raw.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("Request body must be a JSON object.")
    return parsed


def _init_db(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS licenses ("
        "token_hash TEXT PRIMARY KEY, "
        "checkout TEXT NOT NULL, "
        "device TEXT NOT NULL, "
        "issued_license TEXT)"
    )


def _mint_for_checkout(device, checkout_id, customer_email=""):
    key_path = os.environ.get("MAVIS_ACTIVATION_PRIVATE_KEY", "").strip()
    if not key_path:
        return None
    pem = Path(key_path).read_bytes()
    return mint_license(
        pem,
        device,
        customer=customer_email,
        order_ref=checkout_id,
    )


def application(environ, start_response):
    def response(status, data):
        start_response(
            status,
            [
                ("Content-Type", "application/json"),
                ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
            ],
        )
        return [json.dumps(data).encode("utf-8")]

    path = environ.get("PATH_INFO", "")
    method = environ.get("REQUEST_METHOD", "")
    if path == "/return" and method == "GET":
        return response(
            "200 OK",
            {"message": "Payment received. Return to MAVIS to retrieve your one-time hardware-locked license key."},
        )
    if (path, method) not in {("/checkout", "POST"), ("/status", "GET")}:
        return response("404 Not Found", {})

    try:
        price = os.environ["STRIPE_PRICE_ID"]
        return_url = os.environ["MAVIS_BILLING_PUBLIC_URL"].rstrip("/") + "/return"
        authorization = environ.get("HTTP_AUTHORIZATION", "")
        token = authorization.removeprefix("Bearer ")
        valid_token = authorization.startswith("Bearer ") and bool(TOKEN_RE.fullmatch(token))
        if not valid_token:
            return response("401 Unauthorized", {"error": "Missing or invalid authorization token."})
        digest = hashlib.sha256(token.encode("ascii")).hexdigest()

        with closing(sqlite3.connect(os.environ["MAVIS_BILLING_DB"])) as db, db:
            _init_db(db)
            if path == "/checkout":
                try:
                    body = _read_json_body(environ)
                except ValueError as exc:
                    return response("400 Bad Request", {"error": str(exc)})
                device = str(body.get("device", "")).strip().lower()
                if not DEVICE_RE.fullmatch(device):
                    return response("400 Bad Request", {"error": "Valid 64-character hardware device code is required."})

                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT checkout, device, issued_license FROM licenses WHERE token_hash=?",
                    (digest,),
                ).fetchone()
                if row:
                    prev_checkout, prev_device, _ = row
                    if prev_device != device:
                        return response(
                            "409 Conflict",
                            {"error": "This license checkout is already bound to a different computer."},
                        )
                    previous = stripe("checkout/sessions/" + prev_checkout)
                    if previous.get("status") == "open":
                        return response("200 OK", {"url": previous["url"], "license_type": "perpetual"})
                    if previous.get("status") != "expired":
                        return response(
                            "409 Conflict",
                            {"error": "A one-time license has already been purchased for this order."},
                        )
                session = stripe(
                    "checkout/sessions",
                    {
                        "mode": "payment",
                        "line_items[0][price]": price,
                        "line_items[0][quantity]": 1,
                        "success_url": return_url,
                        "cancel_url": return_url,
                        "client_reference_id": digest,
                        "metadata[product]": "mavis",
                        "metadata[license_type]": "perpetual",
                        "metadata[device]": device,
                    },
                )
                db.execute(
                    "INSERT OR REPLACE INTO licenses (token_hash, checkout, device, issued_license) VALUES (?, ?, ?, NULL)",
                    (digest, session["id"], device),
                )
                return response("200 OK", {"url": session["url"], "license_type": "perpetual"})

            # GET /status — verify one-time payment and return hardware-locked perpetual license once paid.
            row = db.execute(
                "SELECT checkout, device, issued_license FROM licenses WHERE token_hash=?",
                (digest,),
            ).fetchone()
            if not row:
                return response("200 OK", {"active": False, "state": "unpurchased", "license_type": "perpetual"})
            checkout_id, device, cached_license = row
            if cached_license:
                envelope = json.loads(cached_license)
                return response(
                    "200 OK",
                    {
                        "active": True,
                        "state": "paid",
                        "license_type": "perpetual",
                        "device": device,
                        "license": envelope,
                        "license_key": format_license_key(envelope),
                    },
                )
            checkout = stripe("checkout/sessions/" + checkout_id)
            paid = (
                checkout.get("mode") == "payment"
                and checkout.get("status") == "complete"
                and checkout.get("payment_status") == "paid"
            )
            if not paid:
                return response(
                    "200 OK",
                    {
                        "active": False,
                        "state": "pending",
                        "license_type": "perpetual",
                        "url": checkout.get("url"),
                    },
                )
            customer_email = (checkout.get("customer_details") or {}).get("email", "")
            envelope = _mint_for_checkout(device, checkout_id, customer_email=customer_email)
            result = {
                "active": True,
                "state": "paid",
                "license_type": "perpetual",
                "device": device,
            }
            if envelope is not None:
                db.execute(
                    "UPDATE licenses SET issued_license=? WHERE token_hash=?",
                    (json.dumps(envelope, sort_keys=True), digest),
                )
                result["license"] = envelope
                result["license_key"] = format_license_key(envelope)
            return response("200 OK", result)
    except (KeyError, ValueError, OSError, sqlite3.Error, HTTPError, URLError):
        return response("503 Service Unavailable", {"error": "License fulfillment is temporarily unavailable."})
