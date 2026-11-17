import base64
from pathlib import Path

import pytest

from signing_helper import Key
from vsm import VsmError
from vsm.core import signing
from vsm.core.signing import parse_public_key, verify

DATA = b"0" * 64 + b"  vein_server_manager-9.0.0-py3-none-any.whl\n"


@pytest.fixture
def key(monkeypatch):
    k = Key()
    monkeypatch.setattr(signing, "PUBLIC_KEYS", [k.public])
    return k


def refused(data, sig, comment="vsm v9.0.0", match=None):
    with pytest.raises(VsmError, match=match):
        verify(data, sig, comment)


def test_a_valid_signature_is_accepted(key):
    verify(DATA, key.sign(DATA, "vsm v9.0.0"), "vsm v9.0.0")
    verify(DATA, key.sign(DATA, "vsm v9.0.0").replace("\n", "\r\n"), "vsm v9.0.0")  # saved on Windows


def test_changed_data_is_refused(key):
    refused(DATA + b" ", key.sign(DATA, "vsm v9.0.0"), match="not valid")


def test_the_signature_must_name_this_release(key):
    refused(DATA, key.sign(DATA, "vsm v8.0.0"), match="for 'vsm v8.0.0'")


def test_a_changed_trusted_comment_is_refused(key):
    forged = key.sign(DATA, "vsm v8.0.0").replace("vsm v8.0.0", "vsm v9.0.0")
    refused(DATA, forged, match="not valid")


def test_another_key_is_refused(key):
    refused(DATA, Key().sign(DATA, "vsm v9.0.0"), match="not signed by FerreTech")


def test_same_key_id_with_another_key_is_refused(key):
    impostor = Key()
    impostor.id = key.id
    refused(DATA, impostor.sign(DATA, "vsm v9.0.0"), match="not valid")


def test_the_legacy_format_is_refused(key):
    refused(DATA, key.sign(DATA, "vsm v9.0.0", algorithm=b"Ed"), match="unsupported")


def test_no_pinned_key_refuses_everything(key, monkeypatch):
    monkeypatch.setattr(signing, "PUBLIC_KEYS", [])
    refused(DATA, key.sign(DATA, "vsm v9.0.0"), match="no release signing key")


@pytest.mark.parametrize("damage", [
    lambda s: "",
    lambda s: s.split("\n", 1)[1],  # no untrusted comment
    lambda s: s + "extra line\n",
    lambda s: s.replace("trusted comment: ", "comment: "),
    lambda s: s.replace(s.split("\n")[1], s.split("\n")[1][:-4]),  # truncated signature
    lambda s: s.replace(s.split("\n")[3], "!!!!" + s.split("\n")[3][4:]),  # not base64
    lambda s: s + "x" * signing.MAX_SIGNATURE,
])
def test_malformed_signatures_are_refused(key, damage):
    refused(DATA, damage(key.sign(DATA, "vsm v9.0.0")))


def test_public_keys_are_checked_for_shape():
    with pytest.raises(VsmError):
        parse_public_key(base64.b64encode(b"Xx" + b"\0" * 40).decode())
    with pytest.raises(VsmError):
        parse_public_key("RWQ=")


FIXTURES = Path(__file__).parent / "fixtures"


def test_a_signature_made_by_minisign_with_the_release_key_is_accepted():
    """Signed once with the real tool and key (sign-sums.ps1 -Tag fixture), so the format is
    checked against minisign itself. "vsm fixture" can never match a release tag."""
    sums = (FIXTURES / "SHA256SUMS.txt").read_bytes()
    signature = (FIXTURES / "SHA256SUMS.txt.minisig").read_text(encoding="utf-8")
    verify(sums, signature, "vsm fixture")
    with pytest.raises(VsmError, match="not valid"):
        verify(sums + b"\n", signature, "vsm fixture")


def test_the_shipped_keys_parse():
    assert signing.PUBLIC_KEYS, "a manager without a pinned key can never update itself"
    for k in signing.PUBLIC_KEYS:
        key_id, public = parse_public_key(k)
        assert len(key_id) == 8 and len(public) == 32
