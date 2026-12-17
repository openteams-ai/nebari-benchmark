#!/usr/bin/env python3
"""Acceptance checks for the Artifact Keeper workload (spec/end-state-ak.md).
Same script for the nebari-ak and diy-full-ak arms.

Standard library only, so it runs in the bare VM. Reads ~/acceptance.env,
which each arm's runbook writes at the end (a `verify` step, not counted):

  APP_URL=https://artifacts.10-0-0-5.sslip.io   the registry (E3)
  CA_FILE=/home/bench/ca.crt                    cluster CA exported by the operator (E1)
  IDP_HOST=keycloak.10-0-0-5.sslip.io           host of the identity provider (E4)
  ALICE_PASSWORD=...  BOB_PASSWORD=...
  ALICE_USER=alice  BOB_USER=bob                optional (demo clusters use other names)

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


class LinkParser(HTMLParser):
    """Collects href values (a PEP 503 simple index page is a list of links)."""

    def __init__(self):
        super().__init__()
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            a = dict(attrs)
            if a.get("href"):
                self.hrefs.append(a["href"])


def opener(ctx: ssl.SSLContext):
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx),
                                       urllib.request.HTTPCookieProcessor(jar))


def fetch(op, url, data=None, headers=None, method=None):
    """Returns (status, final_url, body). HTTP errors are results, not exceptions."""
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        r = op.open(req, timeout=60)
        return r.status, r.geturl(), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.geturl() if hasattr(e, "geturl") else url, e.read()


def api(op, app, path, token=None, body=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    status, _, raw = fetch(op, app + path, data=data, headers=headers)
    try:
        return status, json.loads(raw or b"{}")
    except ValueError:
        return status, {"raw": raw[:200].decode("utf-8", "replace")}


def sso_login(ctx, app, idp_host, login_url, user, password):
    """Runs the registry's OIDC flow as a browser would: start at the registry's
    SSO login URL, sign in on the IdP's form, come back through the registry's
    callback, exchange the one-time code for a session. Returns the user record."""
    op = opener(ctx)
    status, url, body = fetch(op, login_url)
    if urllib.parse.urlparse(url).hostname != idp_host:
        return {"ok": False, "why": f"expected the IdP login page, landed on {url} ({status})"}
    form = FormParser()
    form.feed(body.decode("utf-8", "replace"))
    if not form.action:
        return {"ok": False, "why": "no login form on the IdP page"}
    fields = dict(form.fields, username=user, password=password)
    status, url, body = fetch(op, urllib.parse.urljoin(url, form.action), urllib.parse.urlencode(fields).encode())
    final = urllib.parse.urlparse(url)
    if final.hostname == idp_host:
        return {"ok": False, "why": f"still on the IdP after sign-in ({status}): wrong password or client", "final_url": url}
    q = urllib.parse.parse_qs(final.query)
    frag = urllib.parse.parse_qs(final.fragment)
    code = (q.get("code") or q.get("sso_code") or frag.get("code") or frag.get("sso_code") or [None])[0]
    if not code:
        return {"ok": False, "why": "no one-time code on the page the registry sent us to", "final_url": url, "status": status}
    status, tok = api(op, app, "/api/v1/auth/sso/exchange", body={"code": code})
    token = tok.get("access_token")
    if status != 200 or not token:
        return {"ok": False, "why": f"code exchange failed ({status}): {tok}", "final_url": url}
    status, me = api(op, app, "/api/v1/auth/me", token=token)
    if status != 200:
        return {"ok": False, "why": f"/auth/me failed ({status}): {me}"}
    return {"ok": True, "username": me.get("username"), "is_admin": bool(me.get("is_admin")), "final_url": url}


def main() -> int:
    env = load_env(Path(os.environ.get("ACCEPTANCE_ENV", Path.home() / "acceptance.env")))
    app, idp = env["APP_URL"].rstrip("/"), env["IDP_HOST"]
    alice, bob = env.get("ALICE_USER", "alice"), env.get("BOB_USER", "bob")
    ctx = ssl.create_default_context(cafile=env["CA_FILE"])
    results = {}

    # E1: TLS from the exported cluster CA (the handshake fails otherwise)
    try:
        status, _, _ = fetch(opener(ctx), app + "/health")
        results["E1_tls"] = {"pass": True, "status": status}
    except (ssl.SSLError, urllib.error.URLError) as e:
        results["E1_tls"] = {"pass": False, "why": str(e)}
        print(json.dumps(results, indent=2))
        return 1

    # E3: the registry answers through the gateway
    results["E3_reachable"] = {"pass": status == 200, "status": status}

    # E4: sign-in is through the IdP: the registry advertises the Keycloak provider
    status, providers = api(opener(ctx), app, "/api/v1/auth/sso/providers")
    kc = next((p for p in providers if isinstance(p, dict) and p.get("provider_type") in ("oidc", "OIDC") ), None) if isinstance(providers, list) else None
    login_url = urllib.parse.urljoin(app + "/", kc["login_url"]) if kc else None
    results["E4_sso_via_idp"] = {"pass": bool(kc), "status": status, "provider": kc and kc.get("name")}
    if not kc:
        results["pass"] = False
        print(json.dumps(results, indent=2))
        return 1

    # E5: alice (team-a) signs in through the IdP and is a registry administrator
    a = sso_login(ctx, app, idp, login_url, alice, env["ALICE_PASSWORD"])
    results["E5_alice_admin"] = dict(a, **{"pass": bool(a.get("ok") and a["is_admin"])})

    # E6: bob signs in through the IdP and is NOT an administrator
    b = sso_login(ctx, app, idp, login_url, bob, env["BOB_PASSWORD"])
    results["E6_bob_not_admin"] = dict(b, **{"pass": bool(b.get("ok") and not b["is_admin"])})

    # E7: the PyPI index resolves a pypi.org package through the registry (anonymous read)
    op = opener(ctx)
    status, url, body = fetch(op, app + "/pypi/pypi/simple/six/", headers={"Accept": "text/html"})
    links = LinkParser()
    links.feed(body.decode("utf-8", "replace"))
    wheel = next((h for h in links.hrefs if ".whl" in h), None)
    e7 = {"status": status, "files_listed": len(links.hrefs)}
    if status == 200 and wheel:
        s2, _, blob = fetch(op, urllib.parse.urljoin(url, wheel))
        e7.update(download_status=s2, bytes=len(blob), pass_=s2 == 200 and len(blob) > 1000)
        e7["pass"] = e7.pop("pass_")
    else:
        e7["pass"] = False
    results["E7_pypi_proxy"] = e7

    ok = all(r["pass"] for r in results.values())
    results["pass"] = ok
    print(json.dumps(results, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
