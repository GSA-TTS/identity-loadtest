import os
import sys
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock

sys.path.append(
    os.path.abspath(
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "load_testing")
    )
)

from lib import flow_ial2_proofing

"""
*** Walk do_ial2_proofing through the IdV steps with a fake client
"""

HOST = "http://idp.test"

PAGE = """
<html><head><meta name="csrf-token" content="meta-token"></head><body>
<form><input name="authenticity_token" value="form-token">
<input id="doc_auth_document_capture_session_uuid" value="dcs-uuid">
<input name="code" value="123456"></form>
Verified Account
</body></html>
"""

# Where the IdP sends a desktop user after each step (no in-person proofing).
# The first verify_info submit lands back on verify_info while the check runs.
REDIRECTS = {
    ("get", "/verify"): "/verify/welcome",
    ("put", "/verify/welcome"): "/verify/agreement",
    ("put", "/verify/agreement"): "/verify/hybrid_handoff",
    ("put", "/verify/hybrid_handoff"): "/verify/choose_id_type",
    ("put", "/verify/choose_id_type"): "/verify/document_capture",
    ("post", "/api/verify/images"): "/api/verify/images",
    ("put", "/verify/document_capture"): "/verify/ssn",
    ("put", "/verify/ssn"): "/verify/verify_info",
    ("put", "/verify/verify_info"): "/verify/verify_info",
    ("get", "/verify/verify_info"): "/verify/phone",
    ("put", "/verify/phone"): "/verify/phone_confirmation",
    ("put", "/verify/phone_confirmation"): "/verify/enter_password",
    ("put", "/verify/enter_password"): "/verify/personal_key",
    ("post", "/verify/personal_key"): "/account",
}


class FakeClient:
    def __init__(self):
        self.requests = []

    def __getattr__(self, method):
        @contextmanager
        def request(path, data=None, **kwargs):
            self.requests.append((method, path, data))
            resp = MagicMock()
            resp.url = HOST + REDIRECTS[(method, path)]
            resp.text = PAGE
            resp.content = PAGE
            yield resp

        return request


def test_do_ial2_proofing_completes_the_current_idv_flow(monkeypatch):
    monkeypatch.setattr(flow_ial2_proofing.time, "sleep", lambda _seconds: None)
    client = FakeClient()
    context = SimpleNamespace(client=client, license_front="front", license_back="back")

    resp = flow_ial2_proofing.do_ial2_proofing(context)

    assert resp.url == HOST + "/account"
    steps = [(method, path) for method, path, _data in client.requests]
    assert ("put", "/verify/choose_id_type") in steps
    assert ("get", "/verify/verify_info") in steps
    choose_id_type_data = next(
        data
        for method, path, data in client.requests
        if path == "/verify/choose_id_type"
    )
    assert choose_id_type_data["doc_auth[choose_id_type_preference]"] == (
        "drivers_license"
    )
