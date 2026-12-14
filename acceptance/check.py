#!/usr/bin/env python3
"""Acceptance checks E1-E6 from spec/end-state.md. Same script for both arms.

Standard library only, so it runs in the bare VM. Reads ~/acceptance.env,
which each arm's runbook writes at the end (a `verify` step, not counted):

  APP_URL=https://hub.10-0-0-5.sslip.io/      the capability (E3)
  CA_FILE=/home/bench/ca.crt                  cluster CA exported by the operator (E1)
  IDP_HOST=keycloak.10-0-0-5.sslip.io         host of the identity provider (E4)
  ALICE_PASSWORD=...  BOB_PASSWORD=...

Prints JSON results; exit 0 only if every check passes.
"""
from __future__ import annotations

import http.cookiejar
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path


def load_env(path: Path) -> dict[str, str]:
    env = {}
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


class FormParser(HTMLParser):
    """Finds the Keycloak login form (id kc-form-login) and its inputs."""

    def __init__(self):
        super().__init__()
        self.action, self.fields, self._in = None, {}, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and (a.get("id") == "kc-form-login" or self.action is None and "login-actions" in (a.get("action") or "")):
            self.action, self._in = a.get("action"), True
        elif tag == "input" and self._in and a.get("name"):
            self.fields[a["name"]] = a.get("value") or ""

    def handle_endtag(self, tag):
        if tag == "form":
            self._in = False


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def opener(ctx: ssl.SSLContext, follow: bool):
    jar = http.cookiejar.CookieJar()
    handlers = [urllib.request.HTTPSHandler(context=ctx), urllib.request.HTTPCookieProcessor(jar)]
    if not follow:
        handlers.append(NoRedirect())
    return urllib.request.build_opener(*handlers)


def fetch(op, url, data=None):
    """Returns (status, final_url, body). HTTP errors are results, not exceptions."""
    try:
        r = op.open(url, data=data, timeout=30)
        return r.status, r.geturl(), r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.geturl() if hasattr(e, "geturl") else url, e.read().decode("utf-8", "replace")


def login(ctx, app_url, idp_host, user, password):
    op = opener(ctx, follow=True)
    status, url, body = fetch(op, app_url)
    if urllib.parse.urlparse(url).hostname != idp_host:
        return {"ok": False, "why": f"expected IdP login page, landed on {url} ({status})"}
    form = FormParser()
    form.feed(body)
    if not form.action:
        return {"ok": False, "why": "no login form on IdP page"}
    fields = dict(form.fields, username=user, password=password)
    action = urllib.parse.urljoin(url, form.action)
    status, url, body = fetch(op, action, urllib.parse.urlencode(fields).encode())
    return {"ok": True, "status": status, "final_url": url,
            "denied": status == 403 or any(s in body.lower() for s in ("403 forbidden", "access denied", "not allowed", "unauthorized")),
            "on_idp": urllib.parse.urlparse(url).hostname == idp_host}


def main() -> int:
    env = load_env(Path(os.environ.get("ACCEPTANCE_ENV", Path.home() / "acceptance.env")))
    app, idp = env["APP_URL"], env["IDP_HOST"]
    ctx = ssl.create_default_context(cafile=env["CA_FILE"])
    results = {}

    # E1: TLS from the exported cluster CA (handshake fails otherwise)
    try:
        status, url, _ = fetch(opener(ctx, follow=False), app)
        results["E1_tls"] = {"pass": True, "status": status}
    except (ssl.SSLError, urllib.error.URLError) as e:
        results["E1_tls"] = {"pass": False, "why": str(e)}
        print(json.dumps(results, indent=2))
        return 1

    # E3 + E4: the app answers, and an anonymous visitor ends up at the IdP
    op = opener(ctx, follow=True)
    status, url, _ = fetch(op, app)
    results["E3_reachable"] = {"pass": status < 500, "status": status}
    results["E4_anon_redirected_to_idp"] = {"pass": urllib.parse.urlparse(url).hostname == idp, "final_url": url}

    # E5: alice (team-a) gets in
    a = login(ctx, app, idp, "alice", env["ALICE_PASSWORD"])
    results["E5_alice_allowed"] = dict(a, **{"pass": a.get("ok") and a["status"] == 200 and not a["denied"] and not a["on_idp"]})

    # E6: bob (not in team-a) is refused after a successful IdP login
    b = login(ctx, app, idp, "bob", env["BOB_PASSWORD"])
    results["E6_bob_denied"] = dict(b, **{"pass": bool(b.get("ok") and b["denied"] and not b["on_idp"])})

    ok = all(r["pass"] for r in results.values())
    results["pass"] = ok
    print(json.dumps(results, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
