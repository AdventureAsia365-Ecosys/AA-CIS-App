"""AA-902: no integration test calls STS. Imported by conftest.py (autouse), moved out of it to keep conftest small.

The caller's account (acc2 on ECS) is AWS's documentation example account here.
"""
import pytest


@pytest.fixture(autouse=True)
def _no_sts_caller_identity(monkeypatch):
    """AA-902: no integration test calls STS; the caller's account (acc2 on ECS) is AWS's doc example."""
    monkeypatch.setattr("shared.aws_client.bronze.caller_account_id", lambda: "111122223333")
