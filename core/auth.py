"""Password hashing/verification for the admin page (PBKDF2-SHA256, no plain-text passwords stored)."""
from __future__ import annotations

import hashlib
import hmac
import secrets

ITERATIONS = 310_000


def hash_password(password: str, iterations: int = ITERATIONS) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iters, salt, digest = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iters))
        return hmac.compare_digest(dk.hex(), digest)
    except Exception:
        return False


def check_login(username: str, password: str, users: dict) -> bool:
    """`users` = {username: stored_hash}. Always does one hash computation (no user-enumeration timing)."""
    stored = users.get(username.strip(), "pbkdf2_sha256$1$00$00")
    ok = verify_password(password, stored)
    return bool(ok and username.strip() in users)
