# Copyright 2026 skykq
# SPDX-License-Identifier: Apache-2.0

import pytest
from fastapi.testclient import TestClient

from tachypack.gateway import create_app

from support import make_settings


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client
