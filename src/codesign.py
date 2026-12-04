# Signatures for the code packs HotSDonut.exe downloads (launcher.py): RSA-3072, PKCS#1 v1.5 with SHA-256, in plain
# Python (no extra library in the exe). The exe holds only the public key (launcher.PUBKEY); the private key stays on
# the maintainer's PC (KEYFILE, outside every repository) and signs each pack's manifest (make_dist.py --code).
import json, hmac, hashlib, secrets, pathlib

E = 65537
KEYFILE = pathlib.Path.home() / ".hotsdonut" / "code_signing_key.json"
_DI = bytes.fromhex("3031300d060960864801650304020105000420")      # DigestInfo prefix of SHA-256
_SMALL = [p for p in range(3, 2000) if all(p % q for q in range(2, int(p ** 0.5) + 1))]


def _probable_prime(n, rounds=40):
    if n < 2 or any(n % p == 0 for p in _SMALL if p < n):
        return n in _SMALL
    d, s = n - 1, 0
    while d % 2 == 0:
        d, s = d // 2, s + 1
    for _ in range(rounds):
        x = pow(secrets.randbelow(n - 3) + 2, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(s - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def _prime(bits):
    while True:
        p = secrets.randbits(bits) | (3 << (bits - 2)) | 1
        if (p - 1) % E and _probable_prime(p):
            return p


def keygen(bits=3072):
    while True:
        p, q = _prime(bits // 2), _prime(bits // 2)
        n = p * q
        if p != q and n.bit_length() == bits:
            lam = (p - 1) * (q - 1) // __import__("math").gcd(p - 1, q - 1)
            return {"n": format(n, "x"), "d": format(pow(E, -1, lam), "x")}


def _em(msg, k):
    t = _DI + hashlib.sha256(msg).digest()
    return b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t


def canonical(manifest):
    """the bytes a manifest's signature covers: every field but "sig", sorted"""
    return json.dumps({k: v for k, v in manifest.items() if k != "sig"}, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def sign(msg, key):
    n, d = int(key["n"], 16), int(key["d"], 16)
    k = (n.bit_length() + 7) // 8
    return format(pow(int.from_bytes(_em(msg, k), "big"), d, n), "x")


def verify(msg, sig, n_hex):
    try:
        n, s = int(n_hex, 16), int(sig, 16)
    except (TypeError, ValueError):
        return False
    k = (n.bit_length() + 7) // 8
    if not 0 < s < n:
        return False
    return hmac.compare_digest(pow(s, E, n).to_bytes(k, "big"), _em(msg, k))


def load_key():
    return json.loads(KEYFILE.read_text("utf-8"))


if __name__ == "__main__":          # python codesign.py --new: make the key pair (once; keep a backup of KEYFILE)
    import sys
    if "--new" in sys.argv:
        if KEYFILE.exists():
            raise SystemExit(f"{KEYFILE} already exists: a new key would make every exe out there refuse new code")
        KEYFILE.parent.mkdir(parents=True, exist_ok=True)
        KEYFILE.write_text(json.dumps(keygen()), "utf-8")
        print(KEYFILE)
    print("public key (launcher.PUBKEY):", load_key()["n"])
