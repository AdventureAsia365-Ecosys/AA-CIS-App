"""AA-1111 SA-04 (S303): header trust stays on in the integration tests.

The API refuses the main admin secret + x-admin-role / x-admin-user-id unless the legacy login rollback switch is on
(api/core/staff_header_trust.py). The integration tests that call staff routes model that legacy caller, so header
trust stays on here, as in tests/unit/conftest.py; a test of the refusal itself opts in to the deployed behaviour with
the marker ``real_header_trust``. Imported by conftest.py (autouse).
"""
import pytest


@pytest.fixture(autouse=True)
def header_trust_on(request, monkeypatch):
    if "real_header_trust" not in request.keywords:
        from api.core import staff_header_trust
        monkeypatch.setattr(staff_header_trust, "header_trust_enabled", lambda: True)
