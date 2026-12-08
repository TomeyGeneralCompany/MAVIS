"""Publisher-side offline one-time license tool. Keep the private key outside GitHub."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mavis.activation import (
    PUBLIC_KEY,
    format_license_key,
    generate_keypair_pem,
    mint_license,
    verify_license,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--init-keys", action="store_true", help="Generate a new Ed25519 publisher keypair.")
    parser.add_argument("--verify", type=Path, help="Verify a license key file or signed activation JSON.")
    parser.add_argument("--public-key", type=Path, default=PUBLIC_KEY, help="Ed25519 public key PEM path.")
    parser.add_argument("--private-key", type=Path, help="Ed25519 private key PEM path (keep offline).")
    parser.add_argument("--device", help="64-character hardware device code shown in MAVIS.")
    parser.add_argument("--customer", default="", help="Optional buyer name or email embedded in license.")
    parser.add_argument("--order-ref", default="", help="Optional one-time payment/order reference.")
    parser.add_argument("--bind-scripture", action="store_true", help="Bind license to current MAVIS scripture digest.")
    parser.add_argument("--format", choices=("json", "key", "both"), default="both",
                        help="Output format when minting (default: write JSON to --output and print MAV1 key).")
    parser.add_argument("--output", type=Path, help="Destination file for the signed activation.")
    args = parser.parse_args()

    if args.init_keys:
        if not args.private_key or not args.public_key:
            parser.error("--init-keys requires --private-key and --public-key.")
        if args.private_key.exists() or args.public_key.exists():
            parser.error("Refusing to overwrite an existing key file.")
        priv_pem, pub_pem = generate_keypair_pem()
        args.private_key.parent.mkdir(parents=True, exist_ok=True)
        args.public_key.parent.mkdir(parents=True, exist_ok=True)
        args.private_key.write_bytes(priv_pem)
        args.private_key.chmod(0o600)
        args.public_key.write_bytes(pub_pem)
        args.public_key.chmod(0o644)
        print("Generated Ed25519 private key (KEEP OFFLINE):", args.private_key)
        print("Generated Ed25519 public key (ship in mavis/activation-public.pem):", args.public_key)
        return

    if args.verify:
        raw = args.verify.read_text(encoding="utf-8")
        device = args.device
        if device is None:
            # Verify signature and schema against the device embedded in the file.
            from mavis.activation import parse_license_input
            device = parse_license_input(raw).get("payload", {}).get("device")
        payload = verify_license(raw, device=device, public_key=args.public_key)
        print("VALID one-time perpetual MAVIS license:")
        print(json.dumps(payload, indent=2, sort_keys=True))
        return

    if not args.private_key or not args.device:
        parser.error("Minting requires --private-key and --device.")
    if not re.fullmatch(r"[a-f0-9]{64}", args.device):
        parser.error("Device code must be the 64-character hex code shown in MAVIS.")
    if args.output and args.output.exists():
        parser.error("Refusing to replace an existing activation file.")

    envelope = mint_license(
        args.private_key.read_bytes(),
        args.device,
        customer=args.customer,
        order_ref=args.order_ref,
        bind_scripture=args.bind_scripture,
    )
    key_str = format_license_key(envelope)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        if args.format == "key":
            args.output.write_text(key_str + "\n", encoding="utf-8")
        else:
            args.output.write_text(json.dumps(envelope, indent=2) + "\n", encoding="utf-8")
        args.output.chmod(0o600)
        print("Issued one-time perpetual machine activation:", args.output)
    if args.format in ("key", "both") or not args.output:
        print("License key (MAV1):")
        print(key_str)


if __name__ == "__main__":
    main()
