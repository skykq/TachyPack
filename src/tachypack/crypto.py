# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

"""Platform callback crypto for Feishu, WeCom, and QQ official bots.

The algorithms follow the vendors' published callback documents.
This file is not copied from their SDKs.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def _same(left: str, right: str) -> bool:
    if len(left) != len(right):
        return False
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


def feishu_signature(timestamp: str, nonce: str, encrypt_key: str, body: bytes) -> str:
    digest = hashlib.sha256()
    digest.update(timestamp.encode("utf-8"))
    digest.update(nonce.encode("utf-8"))
    digest.update(encrypt_key.encode("utf-8"))
    digest.update(body)
    return digest.hexdigest()


def feishu_signature_ok(timestamp: str, nonce: str, encrypt_key: str, body: bytes, got: str) -> bool:
    if not timestamp or not nonce or not encrypt_key or not got:
        return False
    return _same(feishu_signature(timestamp, nonce, encrypt_key, body), got.strip().lower())


def _feishu_key(encrypt_key: str) -> bytes:
    return hashlib.sha256(encrypt_key.encode("utf-8")).digest()


def feishu_decrypt(encrypt_key: str, encrypted_b64: str) -> str:
    raw = base64.b64decode(encrypted_b64)
    if len(raw) < 32 or (len(raw) - 16) % 16 != 0:
        raise ValueError("飞书密文长度不对")
    key = _feishu_key(encrypt_key)
    iv, data = raw[:16], raw[16:]
    decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    padded = decryptor.update(data) + decryptor.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    plain = unpadder.update(padded) + unpadder.finalize()
    return plain.decode("utf-8")


def feishu_encrypt(encrypt_key: str, plaintext: str) -> str:
    key = _feishu_key(encrypt_key)
    iv = os.urandom(16)
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plaintext.encode("utf-8")) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    data = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(iv + data).decode("ascii")


def wecom_key(encoding_aes_key: str) -> bytes:
    key = base64.b64decode(encoding_aes_key + "=")
    if len(key) != 32:
        raise ValueError("企业微信 EncodingAESKey 长度不对")
    return key


def _wecom_pad(data: bytes) -> bytes:
    count = 32 - (len(data) % 32)
    return data + bytes([count]) * count


def _wecom_unpad(data: bytes) -> bytes:
    if not data:
        raise ValueError("企业微信明文是空的")
    count = data[-1]
    if count < 1 or count > 32 or data[-count:] != bytes([count]) * count:
        raise ValueError("企业微信填充不对")
    return data[:-count]


def wecom_signature(token: str, timestamp: str, nonce: str, encrypted: str) -> str:
    parts = sorted([token, timestamp, nonce, encrypted])
    return hashlib.sha1("".join(parts).encode("utf-8")).hexdigest()


def wecom_signature_ok(token: str, timestamp: str, nonce: str, encrypted: str, got: str) -> bool:
    if not token or not timestamp or not nonce or not encrypted or not got:
        return False
    return _same(wecom_signature(token, timestamp, nonce, encrypted), got.strip().lower())


def wecom_encrypt(encoding_aes_key: str, plaintext: str, receive_id: str) -> str:
    key = wecom_key(encoding_aes_key)
    body = plaintext.encode("utf-8")
    msg = os.urandom(16) + struct.pack(">I", len(body)) + body + receive_id.encode("utf-8")
    padded = _wecom_pad(msg)
    encryptor = Cipher(algorithms.AES(key), modes.CBC(key[:16])).encryptor()
    data = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(data).decode("ascii")


def wecom_decrypt(encoding_aes_key: str, encrypted_b64: str) -> tuple[str, str]:
    key = wecom_key(encoding_aes_key)
    raw = base64.b64decode(encrypted_b64)
    if len(raw) < 32 or len(raw) % 16 != 0:
        raise ValueError("企业微信密文长度不对")
    decryptor = Cipher(algorithms.AES(key), modes.CBC(key[:16])).decryptor()
    padded = decryptor.update(raw) + decryptor.finalize()
    plain = _wecom_unpad(padded)
    if len(plain) < 20:
        raise ValueError("企业微信明文太短")
    msg_len = struct.unpack(">I", plain[16:20])[0]
    if msg_len < 0 or 20 + msg_len > len(plain):
        raise ValueError("企业微信消息长度不对")
    message = plain[20 : 20 + msg_len].decode("utf-8")
    receive_id = plain[20 + msg_len :].decode("utf-8")
    return message, receive_id


def qq_seed(secret: str) -> bytes:
    seed = secret
    while len(seed.encode("utf-8")) < 32:
        seed = seed + seed
    raw = seed.encode("utf-8")
    return raw[:32]


def qq_public_key(secret: str) -> bytes:
    private = Ed25519PrivateKey.from_private_bytes(qq_seed(secret))
    return private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def qq_sign(secret: str, message: bytes) -> str:
    private = Ed25519PrivateKey.from_private_bytes(qq_seed(secret))
    return private.sign(message).hex()


def qq_verify(secret: str, message: bytes, signature_hex: str) -> bool:
    if not secret or not signature_hex:
        return False
    try:
        signature = bytes.fromhex(signature_hex.strip())
    except ValueError:
        return False
    if len(signature) != 64:
        return False
    private = Ed25519PrivateKey.from_private_bytes(qq_seed(secret))
    try:
        private.public_key().verify(signature, message)
    except Exception:
        return False
    return True
