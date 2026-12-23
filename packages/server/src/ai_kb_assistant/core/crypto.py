"""本地敏感配置加密与掩码工具（使用标准库实现认证流加密）。"""

import base64
import hashlib
import hmac
import os

_PREFIX = "v1"
_ITERATIONS = 100_000


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, _ITERATIONS)


def _keystream(key: bytes, salt: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out.extend(hmac.new(key, salt + counter.to_bytes(4, "big"), hashlib.sha256).digest())
        counter += 1
    return bytes(out[:length])


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value.encode("ascii"))


def encrypt_secret(plain: str, passphrase: str) -> str:
    """加密明文密钥，输出格式：v1:<salt>:<tag>:<cipher>。"""
    salt = os.urandom(16)
    key = _derive_key(passphrase, salt)
    data = plain.encode("utf-8")
    cipher = bytes(a ^ b for a, b in zip(data, _keystream(key, salt, len(data))))
    tag = hmac.new(key, cipher, hashlib.sha256).digest()
    return f"{_PREFIX}:{_b64(salt)}:{_b64(tag)}:{_b64(cipher)}"


def decrypt_secret(payload: str, passphrase: str) -> str:
    """解密加密密钥；格式或校验失败时抛出 ValueError。"""
    parts = payload.split(":")
    if len(parts) != 4 or parts[0] != _PREFIX:
        raise ValueError("不支持的密钥格式")
    salt, tag, cipher = _unb64(parts[1]), _unb64(parts[2]), _unb64(parts[3])
    key = _derive_key(passphrase, salt)
    expected = hmac.new(key, cipher, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("密钥校验失败")
    plain = bytes(a ^ b for a, b in zip(cipher, _keystream(key, salt, len(cipher))))
    return plain.decode("utf-8")


def mask_secret(plain: str) -> str:
    """生成前端可展示的掩码，绝不返回明文。"""
    if not plain:
        return ""
    if len(plain) <= 4:
        return "****"
    return f"{plain[:3]}****{plain[-4:]}"
