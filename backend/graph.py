"""Microsoft Graph client (application permissions) for portal -> Teams one-way sync."""
import base64
import json
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import httpx

GRAPH_ROOT = "https://graph.microsoft.com/v1.0"
_token_cache = {"value": None, "exp": datetime.min.replace(tzinfo=timezone.utc)}


class GraphError(Exception):
    def __init__(self, status: int, text: str):
        self.status = status
        self.text = text or ""
        super().__init__(f"Graph {status}: {self.text[:500]}")


def graph_configured() -> bool:
    return all(
        (os.environ.get(k) or "").strip()
        for k in ("GRAPH_TENANT_ID", "GRAPH_CLIENT_ID", "GRAPH_CLIENT_SECRET", "GRAPH_ORGANIZER")
    )


def organizer() -> str:
    return (os.environ.get("GRAPH_ORGANIZER") or "").strip()


def org_path(suffix: str = "") -> str:
    return f"/users/{quote(organizer(), safe='')}{suffix}"


def decode_token_claims(token: str) -> dict:
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload).decode("utf-8"))
    except Exception:
        return {}


async def get_token() -> str:
    now = datetime.now(timezone.utc)
    if _token_cache["value"] and _token_cache["exp"] > now + timedelta(seconds=60):
        return _token_cache["value"]
    tenant = os.environ["GRAPH_TENANT_ID"]
    data = {
        "client_id": os.environ["GRAPH_CLIENT_ID"],
        "client_secret": os.environ["GRAPH_CLIENT_SECRET"],
        "scope": "https://graph.microsoft.com/.default",
        "grant_type": "client_credentials",
    }
    url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post(url, data=data)
    if r.status_code >= 400:
        raise GraphError(r.status_code, r.text)
    j = r.json()
    _token_cache["value"] = j["access_token"]
    _token_cache["exp"] = now + timedelta(seconds=int(j.get("expires_in", 3600)))
    return j["access_token"]


async def graph_request(method: str, path: str, **kwargs):
    token = await get_token()
    headers = kwargs.pop("headers", {})
    headers["Authorization"] = f"Bearer {token}"
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.request(method, GRAPH_ROOT + path, headers=headers, **kwargs)
    if r.status_code >= 400:
        raise GraphError(r.status_code, r.text)
    if r.status_code == 204 or not r.content:
        return None
    return r.json()
