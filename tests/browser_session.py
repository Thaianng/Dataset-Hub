"""Sign a test account in the way the web page does.

Partner and annotator accounts may not use API tokens or scripted clients, so tests that act as one carry a
browser session. Import this after `django.setup()`.
"""

import requests
from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
from django.contrib.sessions.backends.db import SessionStore
from django.middleware.csrf import _get_new_csrf_string

BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"


def browser_cookies(user) -> dict[str, str]:
    store = SessionStore()
    store[SESSION_KEY] = str(user.pk)
    store[BACKEND_SESSION_KEY] = settings.AUTHENTICATION_BACKENDS[0]
    store[HASH_SESSION_KEY] = user.get_session_auth_hash()
    store.create()
    return {settings.SESSION_COOKIE_NAME: store.session_key, settings.CSRF_COOKIE_NAME: _get_new_csrf_string()}


def browser_headers(user) -> dict[str, str]:
    """Headers for single `requests` calls."""
    cookies = browser_cookies(user)
    return {"User-Agent": BROWSER, "X-CSRFToken": cookies[settings.CSRF_COOKIE_NAME],
        "Cookie": "; ".join(f"{name}={value}" for name, value in cookies.items())}


def sign_in(session: requests.Session, user) -> None:
    cookies = browser_cookies(user)
    session.cookies.update(cookies)
    session.headers.update({"User-Agent": BROWSER, "X-CSRFToken": cookies[settings.CSRF_COOKIE_NAME]})
