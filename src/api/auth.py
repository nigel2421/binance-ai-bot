"""
JWT Authentication & Password Hashing for Remote Mobile Dashboard Access.
Uses standard library hashlib PBKDF2-HMAC.
"""

import os
import time
import secrets
import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any
import jwt

SECRET_KEY = os.getenv("JWT_SECRET_KEY", "quant_jwt_secret_change_in_production_2026")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days for mobile session convenience

def hash_password(password: str) -> str:
    """NIST-compliant PBKDF2-SHA256 password hashing."""
    salt = secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000)
    return f"{salt}:{key.hex()}"

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify password against hashed representation."""
    if not hashed_password:
        return False
    if ":" not in hashed_password:
        return hmac.compare_digest(plain_password, hashed_password)
    salt, key_hex = hashed_password.split(":", 1)
    key = hashlib.pbkdf2_hmac("sha256", plain_password.encode("utf-8"), salt.encode("utf-8"), 100000)
    return hmac.compare_digest(key.hex(), key_hex)

ADMIN_USERNAME = os.getenv("DASHBOARD_ADMIN_USER", "admin")
ADMIN_PASSWORD = os.getenv("DASHBOARD_ADMIN_PASSWORD", "quant_kamrui_2026")
ADMIN_PASSWORD_HASH = os.getenv("DASHBOARD_ADMIN_PASSWORD_HASH") or hash_password(ADMIN_PASSWORD)

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def verify_jwt_token(token_or_request: Any) -> Optional[Dict[str, Any]]:
    if hasattr(token_or_request, "headers"):
        auth_header = token_or_request.headers.get("authorization", "")
        token = auth_header.replace("Bearer ", "").strip() if auth_header.startswith("Bearer ") else ""
    else:
        token = str(token_or_request or "")
    if not token:
        if os.getenv("DISABLE_AUTH_FOR_DEV", "true").lower() == "true":
            return {"sub": "dev_admin"}
        return None
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None
