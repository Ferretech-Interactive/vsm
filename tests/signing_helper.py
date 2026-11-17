"""Make minisign keys and signatures in tests, in the format the minisign tool writes."""
import base64
import hashlib
import os

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


class Key:
    def __init__(self):
        self.secret = Ed25519PrivateKey.generate()
        self.id = os.urandom(8)
        raw = self.secret.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        self.public = base64.b64encode(b"Ed" + self.id + raw).decode()

    def sign(self, data: bytes, comment: str, algorithm: bytes = b"ED") -> str:
        signed = hashlib.blake2b(data, digest_size=64).digest() if algorithm == b"ED" else data
        signature = self.secret.sign(signed)
        overall = self.secret.sign(signature + comment.encode())
        line = base64.b64encode(algorithm + self.id + signature).decode()
        return f"untrusted comment: signature from minisign secret key\n{line}\ntrusted comment: {comment}\n{base64.b64encode(overall).decode()}\n"
