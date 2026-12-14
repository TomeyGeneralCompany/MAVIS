"""One-time perpetual hardware-locked licenses verified with Ed25519."""
import base64
import hashlib
import hmac
import ipaddress
import json
import os
import platform
import re
import secrets
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
import uuid

PUBLIC_KEY = Path(__file__).with_name("activation-public.pem")
MACHINE_ID = Path("/etc/machine-id")
DBUS_MACHINE_ID = Path("/var/lib/dbus/machine-id")
KEY_PREFIX = "MAV1"
PRODUCT_ID = "mavis"
LICENSE_TYPE_PERPETUAL = "perpetual"
GUMROAD_VERIFY_URL = "https://api.gumroad.com/v2/licenses/verify"
# Set this to your Gumroad MAVIS product_id once created, or override via MAVIS_GUMROAD_PRODUCT_ID.
GUMROAD_PRODUCT_ID = "qHZt4evxxbMH_I4zjcNl6g=="
GUMROAD_MAX_USES = 2
GUMROAD_RECEIPT_FORMAT = "MAV-GUM1"
_GUMROAD_KEY_RE = re.compile(r"^[A-Za-z0-9]{8}(?:-[A-Za-z0-9]{8}){3}$")

_ED25519_SPKI_PREFIX = bytes.fromhex("302a300506032b6570032100")
_ED25519_PKCS8_PREFIX = bytes.fromhex("302e020100300506032b657004220420")

# Pure-Python RFC 8032 Ed25519 (stdlib-only, no third-party crypto dependency).
_P = (1 << 255) - 19
_L = (1 << 252) + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _ed_xrecover(y):
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    if (x * x - xx) % _P != 0:
        raise ValueError("Point not on curve.")
    if x & 1:
        x = _P - x
    return x


_BY = 4 * pow(5, _P - 2, _P) % _P
_BX = _ed_xrecover(_BY)
_B = (_BX, _BY, 1, (_BX * _BY) % _P)


def _ed_add(p1, p2):
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = ((y1 - x1) * (y2 - x2)) % _P
    b = ((y1 + x1) * (y2 + x2)) % _P
    c = (2 * t1 * t2 * _D) % _P
    d = (2 * z1 * z2) % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _ed_mul(pt, e):
    res = (0, 1, 1, 0)
    cur = pt
    while e > 0:
        if e & 1:
            res = _ed_add(res, cur)
        cur = _ed_add(cur, cur)
        e >>= 1
    return res


def _ed_encode_point(pt):
    x, y, z, _ = pt
    zi = pow(z, _P - 2, _P)
    x = (x * zi) % _P
    y = (y * zi) % _P
    out = bytearray(y.to_bytes(32, "little"))
    if x & 1:
        out[31] |= 0x80
    return bytes(out)


def _ed_decode_point(raw):
    if len(raw) != 32:
        raise ValueError("Invalid Ed25519 point length.")
    y = int.from_bytes(raw, "little") & ((1 << 255) - 1)
    if y >= _P:
        raise ValueError("Invalid Ed25519 point encoding.")
    sign = (raw[31] >> 7) & 1
    x = _ed_xrecover(y)
    if (x & 1) != sign:
        if x == 0 and sign:
            raise ValueError("Invalid Ed25519 point sign.")
        x = _P - x
    return (x, y, 1, (x * y) % _P)


def _ed_public_from_seed(seed):
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes.")
    h = bytearray(hashlib.sha512(seed).digest())
    h[0] &= 248
    h[31] &= 63
    h[31] |= 64
    a = int.from_bytes(h[:32], "little")
    return _ed_encode_point(_ed_mul(_B, a))


def _ed_sign_raw(seed, message):
    if len(seed) != 32:
        raise ValueError("Ed25519 seed must be 32 bytes.")
    h = bytearray(hashlib.sha512(seed).digest())
    h[0] &= 248
    h[31] &= 63
    h[31] |= 64
    a = int.from_bytes(h[:32], "little")
    prefix = bytes(h[32:])
    pub = _ed_encode_point(_ed_mul(_B, a))
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % _L
    r_enc = _ed_encode_point(_ed_mul(_B, r))
    k = int.from_bytes(hashlib.sha512(r_enc + pub + message).digest(), "little") % _L
    s = (r + k * a) % _L
    return r_enc + s.to_bytes(32, "little")


def _ed_verify_raw(pub_bytes, signature, message):
    if len(pub_bytes) != 32 or len(signature) != 64:
        raise ValueError("Invalid Ed25519 key or signature size.")
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        raise ValueError("Non-canonical Ed25519 signature scalar.")
    r_pt = _ed_decode_point(signature[:32])
    a_pt = _ed_decode_point(pub_bytes)
    k = int.from_bytes(hashlib.sha512(signature[:32] + pub_bytes + message).digest(), "little") % _L
    lhs = _ed_mul(_B, s)
    rhs = _ed_add(r_pt, _ed_mul(a_pt, k))
    if _ed_encode_point(lhs) != _ed_encode_point(rhs):
        raise ValueError("Invalid Ed25519 signature.")


def _pem_to_der(pem_bytes, expected_label):
    text = pem_bytes.decode("ascii").strip()
    begin = f"-----BEGIN {expected_label}-----"
    end = f"-----END {expected_label}-----"
    if not text.startswith(begin) or not text.endswith(end):
        raise ValueError(f"Invalid {expected_label} PEM.")
    body = "".join(text[len(begin):-len(end)].split())
    return base64.b64decode(body, validate=True)


def _der_to_pem(der_bytes, label):
    b64 = base64.b64encode(der_bytes).decode("ascii")
    lines = [b64[i:i + 64] for i in range(0, len(b64), 64)]
    return f"-----BEGIN {label}-----\n" + "\n".join(lines) + f"\n-----END {label}-----\n"


def _verify_ed25519_pem(pem_bytes, signature, message):
    der = _pem_to_der(pem_bytes, "PUBLIC KEY")
    if len(der) != 44 or not der.startswith(_ED25519_SPKI_PREFIX):
        raise ValueError("Unsupported Ed25519 public key format.")
    _ed_verify_raw(der[12:], signature, message)


def _sign_ed25519_pem(pem_bytes, message):
    der = _pem_to_der(pem_bytes, "PRIVATE KEY")
    if len(der) != 48 or not der.startswith(_ED25519_PKCS8_PREFIX):
        raise ValueError("Unsupported Ed25519 private key format.")
    return _ed_sign_raw(der[16:], message)


def generate_keypair_pem():
    """Generate a new (private_pem, public_pem) Ed25519 pair as bytes."""
    seed = secrets.token_bytes(32)
    pub = _ed_public_from_seed(seed)
    priv_pem = _der_to_pem(_ED25519_PKCS8_PREFIX + seed, "PRIVATE KEY").encode("ascii")
    pub_pem = _der_to_pem(_ED25519_SPKI_PREFIX + pub, "PUBLIC KEY").encode("ascii")
    return priv_pem, pub_pem


class ActivationRequired(PermissionError):
    """Raised whenever MAVIS lacks a valid perpetual hardware-locked license."""

    def __init__(self, message, code="invalid"):
        super().__init__(message)
        self.code = code


def _clean_anchor(value):
    text = re.sub(r"\s+", " ", str(value or "")).strip().lower()
    if not text or text in {
        "none", "unknown", "default string", "to be filled by o.e.m.",
        "not specified", "not applicable", "00000000-0000-0000-0000-000000000000",
        "ffffffff-ffff-ffff-ffff-ffffffffffff", "00:00:00:00:00:00",
    }:
        return ""
    return text


def _read_text_quiet(path):
    try:
        return _clean_anchor(Path(path).read_text(encoding="utf-8", errors="ignore"))
    except OSError:
        return ""


def _linux_hardware_anchors(machine_file=None):
    """Collect deterministic non-privileged Linux hardware + OS anchors."""
    if machine_file is not None:
        try:
            value = Path(machine_file).read_text(encoding="ascii").strip().lower()
        except OSError as exc:
            raise ActivationRequired("Machine identifier unavailable.", code="hardware_unavailable") from exc
        if len(value) != 32 or any(c not in "0123456789abcdef" for c in value):
            raise ActivationRequired("Machine identifier is invalid.", code="hardware_unavailable")
        return {"machine_id": value}

    machine_id = ""
    for candidate in (MACHINE_ID, DBUS_MACHINE_ID):
        try:
            raw = candidate.read_text(encoding="ascii").strip().lower()
            if len(raw) == 32 and all(c in "0123456789abcdef" for c in raw):
                machine_id = raw
                break
        except OSError:
            continue
    if not machine_id:
        raise ActivationRequired("Machine identifier unavailable.", code="hardware_unavailable")

    anchors = {"machine_id": machine_id, "arch": _clean_anchor(platform.machine())}
    # World-readable DMI hardware attributes (consistent across root and desktop user).
    for key, dmi_path in (
        ("board_vendor", "/sys/class/dmi/id/board_vendor"),
        ("board_name", "/sys/class/dmi/id/board_name"),
        ("sys_vendor", "/sys/class/dmi/id/sys_vendor"),
        ("product_name", "/sys/class/dmi/id/product_name"),
    ):
        val = _read_text_quiet(dmi_path)
        if val:
            anchors[key] = val

    # Root filesystem UUID from kernel command line (readable by all users).
    cmdline = _read_text_quiet("/proc/cmdline")
    root_match = re.search(r"root=uuid=([0-9a-f-]+)", cmdline)
    if root_match:
        anchors["root_uuid"] = root_match.group(1)

    # First physical NIC MAC address (skip loopback and virtual bridge/docker/veth links).
    net_dir = Path("/sys/class/net")
    try:
        if net_dir.is_dir():
            for iface in sorted(net_dir.iterdir(), key=lambda p: p.name):
                name = iface.name
                if name == "lo" or name.startswith(("docker", "veth", "br-", "virbr", "tun", "tap", "wg")):
                    continue
                if not (iface / "device").exists():
                    continue
                mac = _read_text_quiet(iface / "address")
                if mac and re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
                    anchors["nic_mac"] = mac
                    break
    except OSError:
        pass
    return anchors


def _windows_hardware_anchors():
    """Collect deterministic non-admin Windows registry hardware + OS anchors."""
    import winreg
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
            0,
            winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
        ) as key:
            raw_guid = str(winreg.QueryValueEx(key, "MachineGuid")[0])
        guid = raw_guid.replace("-", "").strip().lower()
        if len(guid) != 32 or any(c not in "0123456789abcdef" for c in guid):
            raise ValueError("Invalid Windows MachineGuid")
    except (OSError, ValueError) as exc:
        raise ActivationRequired("Windows machine identifier unavailable.", code="hardware_unavailable") from exc

    anchors = {"machine_guid": guid, "arch": _clean_anchor(platform.machine())}
    bios_fields = (
        (r"HARDWARE\DESCRIPTION\System\BIOS", "BaseBoardManufacturer", "board_vendor"),
        (r"HARDWARE\DESCRIPTION\System\BIOS", "BaseBoardProduct", "board_name"),
        (r"HARDWARE\DESCRIPTION\System\BIOS", "SystemManufacturer", "sys_vendor"),
        (r"HARDWARE\DESCRIPTION\System\BIOS", "SystemProductName", "product_name"),
        (r"SYSTEM\CurrentControlSet\Control\SystemInformation", "ComputerHardwareId", "hw_id"),
    )
    for subkey, value_name, anchor_name in bios_fields:
        try:
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                subkey,
                0,
                winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
            ) as key:
                val = _clean_anchor(winreg.QueryValueEx(key, value_name)[0])
            if val and val.replace("-", "") != guid:
                anchors[anchor_name] = val
        except (OSError, ValueError, TypeError):
            continue
    return anchors


def _run_probe(cmd):
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=False)
        return res.stdout if res.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _macos_hardware_anchors():
    """Collect deterministic macOS IOPlatformUUID + hardware model anchors."""
    ioreg_out = _run_probe(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"])
    uuid_match = re.search(r'"IOPlatformUUID"\s*=\s*"([0-9A-Fa-f-]+)"', ioreg_out)
    if not uuid_match:
        raise ActivationRequired("macOS hardware identifier unavailable.", code="hardware_unavailable")
    platform_uuid = uuid_match.group(1).replace("-", "").lower()
    if len(platform_uuid) != 32 or any(c not in "0123456789abcdef" for c in platform_uuid):
        raise ActivationRequired("macOS hardware identifier is invalid.", code="hardware_unavailable")
    anchors = {"platform_uuid": platform_uuid, "arch": _clean_anchor(platform.machine())}
    serial_match = re.search(r'"IOPlatformSerialNumber"\s*=\s*"([^"]+)"', ioreg_out)
    if serial_match:
        serial = _clean_anchor(serial_match.group(1))
        if serial:
            anchors["serial"] = serial
    model = _clean_anchor(_run_probe(["sysctl", "-n", "hw.model"]))
    if model:
        anchors["hw_model"] = model
    return anchors


def _is_android():
    return bool(
        os.environ.get("ANDROID_ROOT")
        or os.environ.get("TERMUX_VERSION")
        or Path("/system/build.prop").exists()
    )


def _android_hardware_anchors():
    """Collect deterministic Android/Termux hardware + device identity anchors."""
    anchors = {"arch": _clean_anchor(platform.machine())}
    for prop, key in (
        ("ro.product.manufacturer", "manufacturer"),
        ("ro.product.model", "model"),
        ("ro.hardware", "hardware"),
        ("ro.board.platform", "board"),
        ("ro.build.fingerprint", "build_fp"),
    ):
        val = _clean_anchor(_run_probe(["getprop", prop]))
        if val:
            anchors[key] = val

    android_id = _clean_anchor(
        os.environ.get("MAVIS_ANDROID_ID", "")
        or _run_probe(["settings", "get", "secure", "android_id"])
    )
    if android_id and re.fullmatch(r"[0-9a-f]{16,64}", android_id):
        anchors["android_id"] = android_id
    else:
        # Termux/Linux fallback identifier (created during Termux setup with 0600 permissions)
        prefix = os.environ.get("PREFIX", "")
        candidates = [Path(prefix) / "etc/machine-id"] if prefix else []
        candidates.extend((MACHINE_ID, DBUS_MACHINE_ID))
        for candidate in candidates:
            try:
                raw = candidate.read_text(encoding="ascii").strip().lower()
                if len(raw) == 32 and all(c in "0123456789abcdef" for c in raw):
                    anchors["machine_id"] = raw
                    break
            except OSError:
                continue

    if "android_id" not in anchors and "machine_id" not in anchors:
        raise ActivationRequired("Android device identifier unavailable.", code="hardware_unavailable")
    return anchors


def hardware_anchors(machine_file=None):
    """Return the normalized dictionary of hardware anchors bound into machine_code()."""
    if machine_file is not None:
        return _linux_hardware_anchors(machine_file=machine_file)
    if os.name == "nt":
        return _windows_hardware_anchors()
    if sys.platform == "darwin":
        return _macos_hardware_anchors()
    if _is_android():
        return _android_hardware_anchors()
    anchors = _linux_hardware_anchors(machine_file=None)
    cros = _read_text_quiet("/dev/.cros_milestone")
    if cros:
        anchors["chromeos"] = cros
    return anchors


def machine_code(machine_file=None):
    """Return a deterministic 64-char hex hardware fingerprint for this machine."""
    anchors = hardware_anchors(machine_file=machine_file)
    canonical = json.dumps(anchors, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(("mavis-hwlock-v2:" + canonical).encode("ascii")).hexdigest()


def _legacy_machine_code(machine_file=None):
    """Compute legacy v1 machine code (single OS ID) only for backward compatibility with v1 licenses."""
    anchors = hardware_anchors(machine_file=machine_file)
    value = (
        anchors.get("machine_guid")
        or anchors.get("machine_id")
        or anchors.get("platform_uuid")
        or anchors.get("android_id")
        or ""
    )
    if not value:
        raise ActivationRequired("Machine identifier unavailable.", code="hardware_unavailable")
    return hashlib.sha256(("mavis-device-v1:" + value).encode("ascii")).hexdigest()


def payload_bytes(payload):
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _b64url_encode(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(text):
    padded = text + ("=" * ((4 - len(text) % 4) % 4))
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def format_license_key(license_data):
    """Encode a signed license dict as a compact copy-pasteable MAV1.<payload>.<sig> key."""
    if not isinstance(license_data, dict) or set(license_data) != {"payload", "signature"}:
        raise ValueError("Invalid signed license envelope.")
    raw_payload = payload_bytes(license_data["payload"])
    raw_sig = base64.b64decode(license_data["signature"], validate=True)
    return f"{KEY_PREFIX}.{_b64url_encode(raw_payload)}.{_b64url_encode(raw_sig)}"


def parse_license_input(raw):
    """Parse either a MAV1.<payload>.<sig> key string, a JSON string, or a dict."""
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        raise ActivationRequired("Activation key must be text or JSON.", code="invalid")
    text = raw.strip()
    if not text:
        raise ActivationRequired("Paste your one-time MAVIS license key.", code="missing")
    if text.startswith(KEY_PREFIX + "."):
        parts = text.split(".")
        if len(parts) != 3 or parts[0] != KEY_PREFIX:
            raise ActivationRequired("Invalid MAV1 license key format.", code="invalid")
        try:
            payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
            sig_bytes = _b64url_decode(parts[2])
            if len(sig_bytes) != 64:
                raise ValueError("Invalid signature length.")
            return {"payload": payload, "signature": base64.b64encode(sig_bytes).decode("ascii")}
        except (ValueError, UnicodeDecodeError) as exc:
            raise ActivationRequired("Invalid MAV1 license key encoding.", code="invalid") from exc
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise ActivationRequired("License must be a MAV1 key or valid signed JSON.", code="invalid") from exc
    if not isinstance(parsed, dict):
        raise ActivationRequired("Invalid license envelope.", code="invalid")
    return parsed


def mint_license(private_key_pem, device, *, license_id=None, customer="", order_ref="", bind_scripture=False):
    """Mint a signed perpetual single-machine license envelope (publisher-side offline tool/server)."""
    if not isinstance(device, str) or not re.fullmatch(r"[a-f0-9]{64}", device):
        raise ValueError("Device code must be a 64-character lowercase hex string.")
    payload = {
        "version": 2,
        "product": PRODUCT_ID,
        "license_type": LICENSE_TYPE_PERPETUAL,
        "device": device,
        "license_id": str(license_id or uuid.uuid4()),
        "issued_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if customer and str(customer).strip():
        payload["customer"] = str(customer).strip()[:120]
    if order_ref and str(order_ref).strip():
        payload["order_ref"] = str(order_ref).strip()[:120]
    if bind_scripture:
        import mavis
        payload["scripture_sha256"] = mavis.scripture_digest()
    signature = _sign_ed25519_pem(private_key_pem, payload_bytes(payload))
    return {"payload": payload, "signature": base64.b64encode(signature).decode("ascii")}


def _validate_payload_schema(payload):
    if not isinstance(payload, dict):
        raise ValueError("License payload must be an object.")
    version = payload.get("version")
    if type(version) is not int or version not in (1, 2):
        raise ValueError("Unsupported license version.")
    if version == 1:
        if set(payload) != {"version", "device", "license_id"}:
            raise ValueError("Invalid v1 license payload fields.")
    else:
        required = {"version", "product", "license_type", "device", "license_id", "issued_at"}
        allowed = required | {"customer", "order_ref", "scripture_sha256"}
        keys = set(payload)
        if not required.issubset(keys) or not keys.issubset(allowed):
            raise ValueError("Invalid v2 license payload fields.")
        if payload["product"] != PRODUCT_ID:
            raise ValueError("License is for a different product.")
        if payload["license_type"] != LICENSE_TYPE_PERPETUAL:
            raise ValueError("MAVIS requires a one-time perpetual license.")
        if not isinstance(payload["issued_at"], str) or not payload["issued_at"].strip():
            raise ValueError("Invalid license issue timestamp.")
        for optional in ("customer", "order_ref", "scripture_sha256"):
            if optional in payload and not isinstance(payload[optional], str):
                raise ValueError(f"Invalid {optional} field.")
    if not isinstance(payload["device"], str) or not re.fullmatch(r"[a-f0-9]{64}", payload["device"]):
        raise ValueError("Invalid device code in license.")
    if not isinstance(payload["license_id"], str) or not payload["license_id"].strip():
        raise ValueError("Invalid license identifier.")
    return version



def looks_like_gumroad_key(raw):
    """Return True if raw matches Gumroad's 32-char XXXXXXXX-XXXXXXXX-XXXXXXXX-XXXXXXXX format."""
    return isinstance(raw, str) and bool(_GUMROAD_KEY_RE.fullmatch(raw.strip()))


def _gumroad_receipt_mac(payload, device, public_key=None):
    pem_bytes = Path(public_key or PUBLIC_KEY).read_bytes()
    pub_der = _pem_to_der(pem_bytes, "PUBLIC KEY")
    mac_key = hashlib.sha256(pub_der + b":mav-gum1:" + device.encode("ascii")).digest()
    return hmac.new(mac_key, payload_bytes(payload), hashlib.sha256).hexdigest()


def verify_gumroad_key(raw_key, device=None, *, product_id=None, public_key=None, timeout=15):
    """Verify a Gumroad license key once online (uses <= 2) and bind a permanent offline receipt."""
    clean_key = str(raw_key or "").strip().upper()
    if not _GUMROAD_KEY_RE.fullmatch(clean_key):
        raise ActivationRequired("Invalid Gumroad license key format.", code="invalid")

    resolved_product_id = (
        str(product_id).strip()
        if product_id is not None
        else (os.environ.get("MAVIS_GUMROAD_PRODUCT_ID") or GUMROAD_PRODUCT_ID).strip()
    )
    if not resolved_product_id:
        raise ActivationRequired(
            "Gumroad online activation is not configured for this build yet. "
            "Set MAVIS_GUMROAD_PRODUCT_ID or paste a MAV1... license key.",
            code="invalid",
        )

    target_device = device if device is not None else machine_code()
    if not isinstance(target_device, str) or not re.fullmatch(r"[a-f0-9]{64}", target_device):
        raise ActivationRequired("Invalid local hardware device code.", code="invalid")

    body = urlencode({
        "product_id": resolved_product_id,
        "license_key": clean_key,
        "increment_uses_count": "true",
    }).encode("utf-8")
    req = Request(
        GUMROAD_VERIFY_URL,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": "MAVIS/0.3.1",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        detail = ""
        try:
            err_body = json.loads(exc.read().decode("utf-8", "replace"))
            detail = str(err_body.get("message") or "").strip()
        except Exception:
            pass
        raise ActivationRequired(
            detail or f"Gumroad rejected this license key (HTTP {exc.code}).",
            code="invalid",
        ) from exc
    except (URLError, OSError, ValueError) as exc:
        raise ActivationRequired(
            f"Could not contact Gumroad to verify license key: {exc}",
            code="invalid",
        ) from exc

    if not isinstance(data, dict) or data.get("success") is not True:
        msg = str(data.get("message") or "Gumroad license key was not accepted.") if isinstance(data, dict) else "Invalid Gumroad response."
        raise ActivationRequired(msg, code="invalid")

    uses = int(data.get("uses") or 1)
    if uses > GUMROAD_MAX_USES:
        raise ActivationRequired(
            f"This Gumroad license key has already reached its {GUMROAD_MAX_USES}-computer activation limit.",
            code="invalid",
        )

    purchase = data.get("purchase") if isinstance(data.get("purchase"), dict) else {}
    if purchase.get("refunded") or purchase.get("chargebacked") or purchase.get("disputed"):
        raise ActivationRequired("This Gumroad purchase has been refunded or disputed.", code="invalid")
    if purchase.get("subscription_ended_at") or purchase.get("subscription_cancelled_at") or purchase.get("subscription_failed_at"):
        raise ActivationRequired("This Gumroad license is no longer active.", code="invalid")
    resp_product_id = str(purchase.get("product_id") or "").strip()
    if resp_product_id and resp_product_id != resolved_product_id:
        raise ActivationRequired("This Gumroad license key belongs to a different product.", code="invalid")

    sale_id = str(purchase.get("sale_id") or purchase.get("order_number") or uuid.uuid4().hex[:12]).strip()
    customer = str(purchase.get("email") or purchase.get("full_name") or "").strip()[:120]
    payload = {
        "version": 2,
        "product": PRODUCT_ID,
        "license_type": LICENSE_TYPE_PERPETUAL,
        "source": "gumroad",
        "device": target_device,
        "license_id": f"gumroad:{sale_id}",
        "product_id": resolved_product_id,
        "key_sha256": hashlib.sha256(clean_key.encode("utf-8")).hexdigest(),
        "issued_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if customer:
        payload["customer"] = customer
    if sale_id:
        payload["order_ref"] = sale_id[:120]
    mac = _gumroad_receipt_mac(payload, target_device, public_key=public_key)
    return {"format": GUMROAD_RECEIPT_FORMAT, "payload": payload, "mac": mac}


def _verify_gumroad_receipt(envelope, device=None, public_key=None):
    try:
        if not isinstance(envelope, dict) or set(envelope) != {"format", "payload", "mac"}:
            raise ValueError("Invalid Gumroad receipt envelope.")
        if envelope["format"] != GUMROAD_RECEIPT_FORMAT:
            raise ValueError("Unsupported Gumroad receipt format.")
        payload = envelope["payload"]
        if not isinstance(payload, dict):
            raise ValueError("Invalid Gumroad receipt payload.")
        required = {"version", "product", "license_type", "source", "device", "license_id", "product_id", "key_sha256", "issued_at"}
        allowed = required | {"customer", "order_ref"}
        keys = set(payload)
        if not required.issubset(keys) or not keys.issubset(allowed):
            raise ValueError("Invalid Gumroad receipt fields.")
        if payload["version"] != 2 or payload["product"] != PRODUCT_ID or payload["license_type"] != LICENSE_TYPE_PERPETUAL or payload["source"] != "gumroad":
            raise ValueError("Invalid Gumroad receipt product or license type.")
        if not isinstance(payload["device"], str) or not re.fullmatch(r"[a-f0-9]{64}", payload["device"]):
            raise ValueError("Invalid device code in Gumroad receipt.")
        if not isinstance(payload["key_sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", payload["key_sha256"]):
            raise ValueError("Invalid key digest in Gumroad receipt.")
        if not isinstance(envelope["mac"], str) or not re.fullmatch(r"[a-f0-9]{64}", envelope["mac"]):
            raise ValueError("Invalid Gumroad receipt MAC.")
    except (ValueError, TypeError, KeyError) as exc:
        raise ActivationRequired("Invalid Gumroad activation receipt.", code="invalid") from exc

    expected_device = device if device is not None else machine_code()
    if payload["device"] != expected_device:
        raise ActivationRequired(
            "Hardware lock mismatch: this license belongs to a different computer.",
            code="hardware_mismatch",
        )
    try:
        expected_mac = _gumroad_receipt_mac(payload, expected_device, public_key=public_key)
    except (ValueError, OSError) as exc:
        raise ActivationRequired("Invalid Gumroad activation receipt.", code="invalid") from exc
    if not hmac.compare_digest(envelope["mac"], expected_mac):
        raise ActivationRequired("Gumroad activation receipt integrity check failed.", code="tampered")
    return payload


def verify_license(data, device=None, public_key=None, *, verify_scripture=True):
    """Cryptographically verify a one-time hardware-locked MAVIS license."""
    try:
        envelope = parse_license_input(data)
        if isinstance(envelope, dict) and envelope.get("format") == GUMROAD_RECEIPT_FORMAT:
            return _verify_gumroad_receipt(envelope, device=device, public_key=public_key)
        if not isinstance(envelope, dict) or set(envelope) != {"payload", "signature"}:
            raise ValueError("Invalid license envelope.")
        payload = envelope["payload"]
        version = _validate_payload_schema(payload)
        if not isinstance(envelope["signature"], str):
            raise ValueError("Invalid signature encoding.")
        signature = base64.b64decode(envelope["signature"], validate=True)
        pem_bytes = Path(public_key or PUBLIC_KEY).read_bytes()
        _verify_ed25519_pem(pem_bytes, signature, payload_bytes(payload))
    except ActivationRequired:
        raise
    except (ValueError, TypeError, KeyError, OSError) as exc:
        raise ActivationRequired("Invalid publisher signature or activation format.", code="invalid") from exc

    if verify_scripture:
        import mavis
        current_digest = mavis.scripture_digest()
        bound_digest = payload.get("scripture_sha256")
        if bound_digest is not None and bound_digest != current_digest:
            raise ActivationRequired("MAVIS integrity anchor mismatch.", code="tampered")

    if device is not None:
        expected_devices = {device}
    else:
        expected_devices = {machine_code()}
        if version == 1:
            expected_devices.add(_legacy_machine_code())

    if payload["device"] not in expected_devices:
        raise ActivationRequired(
            "Hardware lock mismatch: this license belongs to a different computer.",
            code="hardware_mismatch",
        )
    return payload


def license_path(root):
    return Path(root) / "activation.json"


def require_activation(root):
    path = license_path(root)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ActivationRequired(
            "MAVIS requires a one-time perpetual license for this computer.",
            code="missing",
        ) from exc
    except OSError as exc:
        raise ActivationRequired("MAVIS activation file could not be read.", code="invalid") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ActivationRequired("MAVIS activation file is corrupted.", code="invalid") from exc
    return verify_license(data)


def activation_status(root):
    """Inspect current activation/lockout state without raising."""
    try:
        device = machine_code()
    except ActivationRequired as exc:
        return {
            "active": False,
            "code": exc.code,
            "reason": str(exc),
            "device": "",
            "license_type": LICENSE_TYPE_PERPETUAL,
        }
    try:
        payload = require_activation(root)
        return {
            "active": True,
            "code": "ok",
            "reason": "Licensed for this computer.",
            "device": device,
            "device_short": f"{device[:12]}…{device[-8:]}",
            "license_id": payload["license_id"],
            "license_type": payload.get("license_type", LICENSE_TYPE_PERPETUAL),
            "customer": payload.get("customer", ""),
            "order_ref": payload.get("order_ref", ""),
            "issued_at": payload.get("issued_at", ""),
            "version": payload["version"],
        }
    except ActivationRequired as exc:
        return {
            "active": False,
            "code": exc.code,
            "reason": str(exc),
            "device": device,
            "device_short": f"{device[:12]}…{device[-8:]}",
            "license_type": LICENSE_TYPE_PERPETUAL,
        }


def install_activation(root, data):
    if looks_like_gumroad_key(data):
        envelope = verify_gumroad_key(data)
    else:
        envelope = parse_license_input(data)
    payload = verify_license(envelope)
    path = license_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(".activation.tmp")
    try:
        with temp.open("w", encoding="utf-8") as file:
            os.chmod(temp, 0o600)
            json.dump(envelope, file, sort_keys=True)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return payload


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _validate_appeal_url(url):
    parsed = urlsplit(str(url or "").strip())
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Appeal webhook must be a clean https:// URL.")
    host = parsed.hostname.lower().rstrip(".")
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local") or host.endswith(".internal"):
        raise ValueError("Appeal webhook host is not permitted.")
    try:
        infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError("Appeal webhook host could not be resolved.") from exc
    if not infos:
        raise ValueError("Appeal webhook host resolved to no addresses.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise ValueError("Appeal webhook must resolve to a public address.")
    return parsed.geturl()


def submit_appeal(root, email, note=""):
    """Create a hardware-transfer/reactivation ticket and optionally submit to an HTTPS webhook."""
    clean_email = str(email or "").strip()
    if not re.fullmatch(r"[^@\s]{1,64}@[^@\s]{1,253}\.[^@\s]{2,63}", clean_email):
        raise ValueError("Enter a valid contact email address.")
    clean_note = str(note or "").strip()[:1000]
    status = activation_status(root)
    ticket = {
        "product": PRODUCT_ID,
        "event": "hardware_transfer_appeal",
        "device": status["device"],
        "status_code": status["code"],
        "email": clean_email,
        "note": clean_note,
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    webhook = os.environ.get("MAVIS_APPEAL_WEBHOOK_URL", "").strip()
    if not webhook:
        return {"submitted": False, "mode": "manual", "ticket": ticket}
    safe_url = _validate_appeal_url(webhook)
    req = Request(
        safe_url,
        data=json.dumps(ticket, sort_keys=True).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "MAVIS-License/2.0"},
    )
    opener = build_opener(_NoRedirect())
    try:
        with opener.open(req, timeout=10) as resp:
            if not 200 <= resp.status < 300:
                raise ValueError("Support endpoint rejected the request.")
    except (HTTPError, URLError, OSError) as exc:
        raise ValueError("Could not reach the support endpoint. Copy the appeal text below instead.") from exc
    return {"submitted": True, "mode": "webhook", "ticket": ticket}
