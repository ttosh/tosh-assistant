import importlib.util
import sys
import time
import types
from pathlib import Path

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = Path(__file__).resolve().parent.parent
POOL_ID = "us-east-2_TESTPOOL"
ISSUER = f"https://cognito-idp.us-east-2.amazonaws.com/{POOL_ID}"
USER_CLIENT = "user-client"


def load(name, relative_path):
    """Import a file by path. The Lambda folders are not packages and reuse file names."""
    spec = importlib.util.spec_from_file_location(name, ROOT / relative_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="session")
def other_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def make_token(signing_key):
    def _make(key=None, **overrides):
        claims = {
            "iss": ISSUER,
            "sub": "user-1",
            "token_use": "access",
            "client_id": USER_CLIENT,
            "company": "globex",
            "exp": int(time.time()) + 600,
        }
        claims.update(overrides)
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(claims, key or signing_key, algorithm="RS256")

    return _make


@pytest.fixture
def trust_signing_key(signing_key):
    """Make a loaded Lambda module verify against the test key instead of fetching the pool's JWKS."""

    def _patch(module):
        public_key = signing_key.public_key()
        module._jwks = types.SimpleNamespace(
            get_signing_key_from_jwt=lambda token: types.SimpleNamespace(key=public_key)
        )
        return module

    return _patch


@pytest.fixture
def fake_boto3(monkeypatch):
    """Stand-in for boto3 so the pre-token Lambda can be imported without AWS."""
    table = types.SimpleNamespace(item=None)
    table.get_item = lambda **kwargs: {"Item": table.item} if table.item else {}
    module = types.ModuleType("boto3")
    module.resource = lambda service: types.SimpleNamespace(Table=lambda name: table)
    monkeypatch.setitem(sys.modules, "boto3", module)
    return table
