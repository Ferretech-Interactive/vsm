"""Check a minisign signature with the manager's own verifier (vsm/core/signing.py).

    python verify-signature.py <file> <file.minisig> <trusted comment> [public key]

Without a public key, the keys pinned in signing.py are used. Run by sign-sums.ps1 so a release is
uploaded only if a Linux manager would accept it.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from vsm import VsmError  # noqa: E402
from vsm.core.signing import verify  # noqa: E402

if len(sys.argv) not in (4, 5):
    sys.exit(__doc__)
data = Path(sys.argv[1]).read_bytes()
signature = Path(sys.argv[2]).read_text(encoding="utf-8")
try:
    verify(data, signature, sys.argv[3], keys=sys.argv[4:] or None)
except VsmError as e:
    sys.exit(f"The manager would refuse this signature: {e}")
print("The manager accepts this signature.")
