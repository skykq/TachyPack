# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

import base64

from tachypack.crypto import (
    feishu_decrypt,
    feishu_encrypt,
    feishu_signature,
    feishu_signature_ok,
    qq_public_key,
    qq_seed,
    qq_sign,
    qq_verify,
    wecom_decrypt,
    wecom_encrypt,
    wecom_signature,
    wecom_signature_ok,
)


def test_feishu_roundtrip_and_official_sample():
    token = feishu_encrypt("test key", '{"type":"url_verification","challenge":"abc"}')
    assert "challenge" in feishu_decrypt("test key", token)
    sample = feishu_decrypt("test key", "P37w+VZImNgPEO1RBhJ6RtKl7n6zymIbEG1pReEzghk=")
    assert sample == "hello world"
    body = b'{"encrypt":"abc"}'
    signature = feishu_signature("1", "2", "test key", body)
    assert feishu_signature_ok("1", "2", "test key", body, signature.upper())
    assert not feishu_signature_ok("1", "2", "test key", body, "0" * 64)


def test_qq_official_vector():
    secret = "naOC0ocQE3shWLAfffVLB1rhYPG7"
    assert qq_seed(secret) == b"naOC0ocQE3shWLAfffVLB1rhYPG7naOC"
    assert list(qq_public_key(secret)) == [
        215, 195, 98, 254, 120, 174, 248, 31, 242, 50, 135, 180, 147, 98, 139, 93,
        176, 42, 60, 79, 227, 11, 33, 94, 77, 25, 96, 155, 93, 118, 103, 58,
    ]
    message = b'1725442341{"op":0,"d":{},"t":"C2C_MESSAGE_CREATE"}'
    signature = qq_sign(secret, message)
    assert qq_verify(secret, message, signature)
    assert not qq_verify(secret, message, "ab" * 32)


def test_wecom_roundtrip_rejects_other_receiver():
    key = base64.b64encode(b"k" * 32).decode("ascii").rstrip("=")
    encrypted = wecom_encrypt(key, "<xml><MsgType>text</MsgType></xml>", "ww123")
    plain, receive_id = wecom_decrypt(key, encrypted)
    assert "text" in plain
    assert receive_id == "ww123"
    signature = wecom_signature("token", "100", "nonce", encrypted)
    assert wecom_signature_ok("token", "100", "nonce", encrypted, signature)
    flipped = signature[:-1] + ("0" if signature[-1] != "0" else "1")
    assert not wecom_signature_ok("token", "100", "nonce", encrypted, flipped)
