"""Operator credentials for legacy integration clients. No production bypass."""

import os
import secrets

import pytest
from fastapi.testclient import TestClient

for key in (
    "CRM_OPERATOR_TOKEN",
    "APP_SECRET_KEY",
    "TYPEBOT_WEBHOOK_SECRET",
    "WA_WEBHOOK_SECRET",
):
    os.environ.setdefault(key, secrets.token_hex(32))
os.environ["ENABLE_DEV_ENDPOINTS"] = "true"
os.environ["CRM_ALLOW_EXTERNAL"] = "false"


@pytest.fixture(autouse=True)
def operator_header(monkeypatch, request):
    if request.module.__name__.endswith(("test_hardening", "test_buyers")):
        return
    original = TestClient.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self.headers["Authorization"] = "Bearer " + os.environ["CRM_OPERATOR_TOKEN"]

    monkeypatch.setattr(TestClient, "__init__", init)
