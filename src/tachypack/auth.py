# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import hashlib
import hmac


def same_secret(got: str, expected: str) -> bool:
    """Compare two tokens without leaking the expected length."""
    if not got or not expected:
        return False
    left = hashlib.sha256(got.encode("utf-8")).digest()
    right = hashlib.sha256(expected.encode("utf-8")).digest()
    return hmac.compare_digest(left, right)
