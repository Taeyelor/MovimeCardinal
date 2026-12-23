import base64
import hashlib
import hmac
import os


SALT_BYTES = 16
NONCE_BYTES = 16
TAG_BYTES = 32
PBKDF2_ROUNDS = 100_000


def wallet_secret():
    secret = os.environ.get("CARDINAL_WALLET_SECRET", "").strip()
    if len(secret) < 32:
        raise ValueError("Set CARDINAL_WALLET_SECRET to a random value of at least 32 characters.")
    return secret


def _derive(secret, salt):
    return hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, PBKDF2_ROUNDS, dklen=32)


def _keystream(key, nonce, length):
    out = bytearray()
    counter = 0
    while len(out) < length:
        out.extend(hashlib.sha256(key + nonce + counter.to_bytes(8, "big")).digest())
        counter += 1
    return bytes(out[:length])


def encrypt(secret, plaintext):
    if not plaintext:
        raise ValueError("Nothing to encrypt.")
    salt = os.urandom(SALT_BYTES)
    nonce = os.urandom(NONCE_BYTES)
    key = _derive(secret, salt)
    data = plaintext.encode("utf-8")
    cipher = bytes(a ^ b for a, b in zip(data, _keystream(key, nonce, len(data))))
    tag = hmac.new(key, salt + nonce + cipher, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(salt + nonce + cipher + tag).decode("ascii")


def decrypt(secret, token):
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii"))
    except (ValueError, TypeError) as error:
        raise ValueError("Stored wallet key is unreadable.") from error
    if len(raw) < SALT_BYTES + NONCE_BYTES + TAG_BYTES:
        raise ValueError("Stored wallet key is unreadable.")
    salt = raw[:SALT_BYTES]
    nonce = raw[SALT_BYTES:SALT_BYTES + NONCE_BYTES]
    cipher = raw[SALT_BYTES + NONCE_BYTES:-TAG_BYTES]
    tag = raw[-TAG_BYTES:]
    key = _derive(secret, salt)
    expected = hmac.new(key, salt + nonce + cipher, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("Stored wallet key failed its integrity check.")
    data = bytes(a ^ b for a, b in zip(cipher, _keystream(key, nonce, len(cipher))))
    return data.decode("utf-8")
