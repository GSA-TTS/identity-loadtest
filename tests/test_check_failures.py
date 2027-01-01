import os
import sys
from unittest.mock import MagicMock

import locust
import pytest
import requests
from locust.clients import ResponseContextManager

sys.path.append(
    os.path.abspath(
        os.path.join(os.path.dirname(os.path.dirname(__file__)), "load_testing")
    )
)

from lib import flow_sign_in, flow_sign_up, flow_sp_sign_in

"""
*** Count what Locust records as a failure when a flow finds the wrong page
"""

HOST = "http://idp.test"
SP_HOST = "http://sp.test"
FIXDIR = os.path.join(os.path.dirname(__file__), "fixtures")

IDP_PAGE = """
<html><body>
<form><input name="authenticity_token" value="idp-token">
<input name="code" value="123456"></form>
<a id="confirm-now" href="/sign_up/email/confirm?confirmation_token=abc">Confirm</a>
</body></html>
"""
NO_TOKEN_PAGE = "<html><body>Sign in</body></html>"


class FakeClient:
    """
    Answers each request with a page and wraps it in Locust's own
    ResponseContextManager, which reports it on locust.events.request the
    way HttpSession does.
    """

    def __init__(self, pages):
        self.pages = pages
        self.cookies = MagicMock()

    def __getattr__(self, method):
        def request(path, name=None, **kwargs):
            url, page = self.pages[(method, path)]
            resp = requests.Response()
            resp.status_code = 200
            resp.url = url
            resp._content = page.encode()
            resp.request = MagicMock()
            meta = {
                "request_type": method.upper(),
                "name": name or path,
                "response_time": 10,
                "response_length": len(page),
                "response": resp,
                "context": {},
                "exception": None,
                "start_time": 0,
                "url": url,
            }
            return ResponseContextManager(resp, locust.events.request, meta)

        return request


@pytest.fixture
def recorded():
    events = []

    def listener(request_type, name, exception=None, **kwargs):
        events.append((request_type, name, exception))

    locust.events.request.add_listener(listener)
    yield events
    locust.events.request.remove_listener(listener)


def failures(events):
    return [(name, str(exc)) for _type, name, exc in events if exc is not None]


def sign_in_pages(overrides={}):
    pages = {
        ("get", "/"): (HOST + "/", IDP_PAGE),
        ("post", "/"): (HOST + "/login/two_factor/sms", IDP_PAGE),
        ("post", "/login/two_factor/sms"): (HOST + "/account", IDP_PAGE),
    }
    pages.update(overrides)
    return pages


def run_sign_in(monkeypatch, pages):
    monkeypatch.setenv("NUM_USERS", "10")
    context = MagicMock()
    context.client = FakeClient(pages)
    flow_sign_in.do_sign_in(context, visited={})


def test_a_good_sign_in_records_no_failures(monkeypatch, recorded):
    run_sign_in(monkeypatch, sign_in_pages())

    assert len(recorded) == 3
    assert failures(recorded) == []


def test_a_missing_token_is_one_failure(monkeypatch, recorded):
    pages = sign_in_pages({("get", "/"): (HOST + "/", NO_TOKEN_PAGE)})

    with pytest.raises(locust.exception.RescheduleTask):
        run_sign_in(monkeypatch, pages)

    assert failures(recorded) == [("/", "Could not find authenticity_token on page")]


def test_a_wrong_page_is_one_failure(monkeypatch, recorded):
    # A wrong code sends the person back to the code page instead of /account
    pages = sign_in_pages(
        {
            ("post", "/login/two_factor/sms"): (
                HOST + "/login/two_factor/sms",
                IDP_PAGE,
            )
        }
    )

    with pytest.raises(locust.exception.RescheduleTask):
        run_sign_in(monkeypatch, pages)

    assert failures(recorded) == [("/login/two_factor/sms", "Not at account page")]


def test_a_missing_confirmation_link_is_one_failure(monkeypatch, recorded):
    context = MagicMock()
    context.client = FakeClient(
        {
            ("get", "/sign_up/enter_email"): (HOST + "/sign_up/enter_email", IDP_PAGE),
            ("post", "/sign_up/enter_email"): (
                HOST + "/sign_up/verify_email",
                IDP_PAGE.replace('id="confirm-now" ', ""),
            ),
        }
    )

    with pytest.raises(locust.exception.RescheduleTask):
        flow_sign_up.do_sign_up(context)

    assert len(failures(recorded)) == 1
    assert failures(recorded)[0][0] == "/sign_up/enter_email"
    assert "CONFIRM NOW" in failures(recorded)[0][1]


def test_a_missing_sp_logout_link_is_one_failure(monkeypatch, recorded):
    with open(os.path.join(FIXDIR, "sp_without_session.html")) as f:
        sp_page_without_logout_link = f.read()
    monkeypatch.setenv("SP_HOST", SP_HOST)
    monkeypatch.setenv("NUM_USERS", "10")
    context = MagicMock()
    context.client = FakeClient(
        {
            ("get", SP_HOST): (SP_HOST + "/", sp_page_without_logout_link),
            ("get", SP_HOST + "/auth/request?aal=&ial=1"): (HOST + "/", IDP_PAGE),
            ("post", "/"): (HOST + "/login/two_factor/sms", IDP_PAGE),
            ("post", "/login/two_factor/sms"): (
                SP_HOST + "/",
                sp_page_without_logout_link,
            ),
        }
    )

    with pytest.raises(locust.exception.RescheduleTask):
        flow_sp_sign_in.do_sign_in(context, visited={})

    assert failures(recorded) == [
        ("/login/two_factor/sms", "Could not find SP Log out link")
    ]


def test_a_missing_query_string_value_is_one_failure(recorded):
    from lib.flow_helper import querystring_value

    with pytest.raises(locust.exception.RescheduleTask):
        querystring_value(HOST + "/openid_connect/logout?client_id=x", "state")

    assert failures(recorded) == [
        ("/openid_connect/logout", "No state in the query string")
    ]


def test_a_rejected_one_time_code_records_no_failures(monkeypatch, recorded):
    # The incorrect code flow expects the IdP's current error message
    invalid_code_page = IDP_PAGE.replace(
        "<body>",
        "<body>That one-time code is invalid. Try again or request a new code.",
    )
    monkeypatch.setenv("SP_HOST", SP_HOST)
    monkeypatch.setenv("NUM_USERS", "10")
    context = MagicMock()
    context.client = FakeClient(
        {
            ("get", SP_HOST): (SP_HOST + "/", NO_TOKEN_PAGE),
            ("get", SP_HOST + "/auth/request?aal=&ial=1"): (HOST + "/", IDP_PAGE),
            ("post", "/"): (HOST + "/login/two_factor/sms", IDP_PAGE),
            ("get", "/"): (HOST + "/login/two_factor/sms", IDP_PAGE),
            ("post", "/login/two_factor/sms"): (
                HOST + "/login/two_factor/sms",
                invalid_code_page,
            ),
        }
    )

    flow_sp_sign_in.do_sign_in_incorrect_sms_otp(context, visited={})

    assert len(recorded) == 6
    assert failures(recorded) == []
