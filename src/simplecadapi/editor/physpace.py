"""Small client for the documented PhySpaceAI Org API. Credentials stay in memory."""

import json
import re
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class CloudError(Exception):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def org_url(value):
    url = urlsplit(value.strip())
    if (
        url.scheme != "https"
        or not re.fullmatch(r"[a-zA-Z0-9.-]+(:443)?", url.netloc)
        or url.path not in ("", "/")
        or url.query
        or url.fragment
    ):
        raise ValueError("Use the HTTPS origin of your PhySpaceAI Org")
    return "https://" + url.netloc


def connect(org):
    import getpass
    import warnings

    base = org_url(org)
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            key = getpass.getpass(f"PhySpaceAI Org API Key ({base}): ").strip()
        except (getpass.GetPassWarning, EOFError):
            raise ValueError("Start the editor in an interactive terminal") from None
    return PhySpace(base, key)


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,200}", value):
        raise ValueError("Invalid identifier")
    return value


def field(body, name, limit):
    value = body.get(name)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("Invalid " + name)
    return value.strip()


class PhySpace:
    def __init__(self, org, key):
        self.base = org_url(org)
        if not key.startswith("cad_sk_") or not key.isascii() or not key.isprintable():
            raise ValueError("Expected a PhySpaceAI Org API Key")
        self._key = key
        self._http = build_opener(_NoRedirect())

    def _call(self, path, data=None):
        return self._request("/threads" + path, data)

    def _request(self, path, data=None):
        req = Request(
            self.base + "/v1" + path,
            data=json.dumps(data).encode() if data is not None else None,
            headers={
                "Authorization": "Bearer " + self._key,
                "Content-Type": "application/json",
            },
        )
        try:
            with self._http.open(req, timeout=20) as response:
                raw = response.read(8_388_609)
                if len(raw) > 8_388_608:
                    raise CloudError("RESPONSE_TOO_LARGE")
                return json.loads(raw) if raw else {}
        except HTTPError as exc:
            with exc:
                raise CloudError(f"HTTP {exc.code}") from None
        except (OSError, ValueError):
            raise CloudError("CONNECTION_FAILED") from None

    def execute(self, action, body):
        if action == "models":
            return self._request("/models")
        if action == "threads":
            params = {"limit": 50}
            if body.get("cursor"):
                params["cursor"] = field(body, "cursor", 20)
            return self._call("?" + urlencode(params))
        if action == "create":
            return self._call("", {"title": field(body, "title", 100)})
        path = "/" + identifier(body.get("thread"))
        if action == "messages":
            after = body.get("after", 0)
            if type(after) is not int or after < 0:
                raise ValueError("Invalid cursor")
            return self._call(f"{path}/messages?after_seq={after}&limit=100")
        if action == "send":
            payload = {
                "text": field(body, "text", 16000),
                "client_message_id": identifier(body.get("client_message_id")),
            }
            for name, limit in (("model", 120), ("effort", 16)):
                if body.get(name) not in (None, ""):
                    payload[name] = field(body, name, limit)
            if "effort" in payload and "model" not in payload:
                raise ValueError("Select a model before setting effort")
            return self._call(path + "/messages", payload)
        if action == "answer":
            return self._call(
                path + "/answer",
                {
                    "part_id": identifier(body.get("part_id")),
                    "answer": field(body, "text", 4000),
                },
            )
        if action == "cancel":
            return self._call(path + "/cancel", {})
        raise ValueError("Unknown action")
