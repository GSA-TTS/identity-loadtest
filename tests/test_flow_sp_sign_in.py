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

from lib import flow_sp_sign_in

"""
*** Walk the SP sign in flow through sign in and log out with a fake client
"""

HOST = "http://idp.test"
SP_HOST = "http://sp.test"
FIXDIR = os.path.join(os.path.dirname(__file__), "fixtures")

IDP_PAGE = """
<html><body>
<form><input name="authenticity_token" value="idp-token">
<input name="code" value="123456"></form>
</body></html>
"""

with open(os.path.join(FIXDIR, "sp_signed_in.html")) as f:
    SP_SIGNED_IN_PAGE = f.read()

LOGOUT_CONFIRM_PAGE = IDP_PAGE.replace(
    "<body>", "<body><h1>Do you want to sign out of Login.gov?</h1>"
)

# Where each request ends up after redirects, and what it shows there.
# The person has used the SP before, so there is no consent page.
RESPONSES = {
    ("get", SP_HOST): (SP_HOST + "/", "<html><body>Sign in</body></html>"),
    ("get", SP_HOST + "/auth/request?aal=&ial=1"): (HOST + "/", IDP_PAGE),
    ("post", "/"): (HOST + "/login/two_factor/sms", IDP_PAGE),
    ("post", "/login/two_factor/sms"): (SP_HOST + "/", SP_SIGNED_IN_PAGE),
    # The SP's /handle-logout redirects to the IdP logout page
    ("post", SP_HOST + "/handle-logout"): (
        HOST
        + "/openid_connect/logout?client_id=urn%3Agov%3Agsa%3Aopenidconnect%3Asp%3Asinatra"
        + "&post_logout_redirect_uri=http%3A%2F%2Fsp.test%2Flogout&state=abc123",
        LOGOUT_CONFIRM_PAGE,
    ),
    ("post", "/openid_connect/logout"): (
        SP_HOST + "/",
        "<html><body>You have been logged out.</body></html>",
    ),
}


class FakeClient:
    def __init__(self):
        self.requests = []
        self.cookies = MagicMock()

    def __getattr__(self, method):
        @contextmanager
        def request(path, data=None, **kwargs):
            self.requests.append((method, path, data))
            url, page = RESPONSES[(method, path)]
            resp = MagicMock()
            resp.url = url
            resp.text = page
            resp.content = page
            yield resp

        return request


def test_do_sign_in_logs_out_with_the_sp_logout_form(monkeypatch):
    monkeypatch.setenv("SP_HOST", SP_HOST)
    monkeypatch.setenv("NUM_USERS", "10")
    client = FakeClient()
    context = SimpleNamespace(client=client)

    flow_sp_sign_in.do_sign_in(context, visited={})

    steps = [(method, path) for method, path, _data in client.requests]
    assert steps[-2:] == [
        ("post", SP_HOST + "/handle-logout"),
        ("post", "/openid_connect/logout"),
    ]
    sp_logout_data = client.requests[-2][2]
    assert sp_logout_data == {"authenticity_token": "sp-csrf-token"}
    idp_logout_data = client.requests[-1][2]
    assert idp_logout_data["_method"] == "delete"
    assert idp_logout_data["state"] == "abc123"
