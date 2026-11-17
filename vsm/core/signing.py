"""Linux releases: check that a release's SHA256SUMS.txt was signed by this project.

`release.ps1` signs the checksum file with minisign (`SHA256SUMS.txt.minisig`) on every release,
betas included, with the trusted comment `vsm <tag>`. A Linux manager installs a self-update only
if that signature is valid for one of the keys below and names the release being installed.
Windows checks Authenticode instead (`vsm/desktop/updater.py`).

Format (https://jedisct1.github.io/minisign/): a public key is base64 of "Ed" + key id (8 bytes)
+ Ed25519 key (32 bytes). A signature file has four lines: an untrusted comment, base64 of
"ED" + key id + Ed25519 signature of the file's BLAKE2b-512 hash, the trusted comment, and base64
of a signature over (that signature + the trusted comment's text). The legacy "Ed" form, which
signs the file itself, is refused.

Rotating the key: a release signed with the old key adds the new one here; a later release, signed
with the new key, removes the old one. If a key leaks, remove it and release with its replacement.
"""
from __future__ import annotations

import base64
import binascii
import hashlib

from .. import VsmError

# minisign public keys (the second line of minisign.pub) allowed to sign releases.
PUBLIC_KEYS: list[str] = [
    "RWRi4bmjV/ClCJRShVGlPYwiY1UV5SdSIX2aiemzoc7enwk5WyjyF+NT",  # created 2026-11-16
]

MAX_SIGNATURE = 8 * 1024
_UNTRUSTED = "untrusted comment: "
_TRUSTED = "trusted comment: "


def _b64(text: str, size: int) -> bytes:
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError):
        raw = b""
    if len(raw) != size:
        raise VsmError("The release signature is malformed; nothing was installed.")
    return raw


def parse_public_key(text: str) -> tuple[bytes, bytes]:
    """(key id, Ed25519 public key) of a minisign public key line."""
    raw = _b64(text, 42)
    if raw[:2] != b"Ed":
        raise VsmError("The release signature is malformed; nothing was installed.")
    return raw[2:10], raw[10:]


def verify(data: bytes, minisig: str, trusted_comment: str, keys: list[str] | None = None) -> None:
    """Raise VsmError unless `minisig` is a valid signature of `data` by a pinned key whose
    trusted comment is exactly `trusted_comment`."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    keys = PUBLIC_KEYS if keys is None else keys
    if not keys:
        raise VsmError("This manager has no release signing key; nothing was installed.")
    if len(minisig) > MAX_SIGNATURE:
        raise VsmError("The release signature is malformed; nothing was installed.")
    lines = minisig.replace("\r\n", "\n").rstrip("\n").split("\n")
    if len(lines) != 4 or not lines[0].startswith(_UNTRUSTED) or not lines[2].startswith(_TRUSTED):
        raise VsmError("The release signature is malformed; nothing was installed.")
    sig = _b64(lines[1], 74)
    comment = lines[2][len(_TRUSTED):]
    global_sig = _b64(lines[3], 64)
    if sig[:2] != b"ED":
        raise VsmError("The release signature uses an unsupported format; nothing was installed.")
    key_id, signature = sig[2:10], sig[10:]

    trusted = {kid: pk for kid, pk in (parse_public_key(k) for k in keys)}
    if key_id not in trusted:
        raise VsmError("The release is not signed by FerreTech Interactive; nothing was installed.")
    public = Ed25519PublicKey.from_public_bytes(trusted[key_id])
    try:
        public.verify(signature, hashlib.blake2b(data, digest_size=64).digest())
        public.verify(global_sig, signature + comment.encode("utf-8"))
    except InvalidSignature:
        raise VsmError("The release signature is not valid; nothing was installed.") from None
    if comment != trusted_comment:
        raise VsmError(f"The release signature is for {comment!r}, not {trusted_comment!r}; nothing was installed.")
