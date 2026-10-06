"""Microsoft Graph client (application permissions) for portal -> Teams one-way sync."""
import base64
import json
import os
import re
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


def organizer_id() -> str:
    """Object id (GUID) of the organizer. Required by the /onlineMeetings endpoints
    (which reject UPN/email); calendar & drive endpoints accept the UPN."""
    return (os.environ.get("GRAPH_ORGANIZER_ID") or "").strip() or organizer()


def org_path(suffix: str = "") -> str:
    return f"/users/{quote(organizer(), safe='')}{suffix}"


def om_path(suffix: str = "") -> str:
    return f"/users/{quote(organizer_id(), safe='')}{suffix}"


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


_team_cache = {}


async def resolve_team_and_channel(team_name: str, channel_name: str = "General") -> dict:
    key = (team_name, channel_name)
    if key in _team_cache:
        return _team_cache[key]
    escaped = team_name.replace("'", "''")
    g = await graph_request("GET", "/groups", params={
        "$select": "id,displayName,resourceProvisioningOptions",
        "$filter": f"displayName eq '{escaped}'"})
    teams = [x for x in g.get("value", []) if "Team" in (x.get("resourceProvisioningOptions") or [])]
    if not teams:
        raise GraphError(404, f"No Microsoft Team named '{team_name}' was found.")
    team_id = teams[0]["id"]
    ch = await graph_request("GET", f"/teams/{team_id}/channels", params={"$select": "id,displayName,membershipType"})
    channel = next((c for c in ch.get("value", []) if (c.get("displayName") or "").casefold() == channel_name.casefold()), None)
    if not channel:
        raise GraphError(404, f"Channel '{channel_name}' not found in team '{team_name}'.")
    res = {"team_id": team_id, "team_name": teams[0].get("displayName"),
           "channel_id": channel["id"], "channel_name": channel.get("displayName")}
    _team_cache[key] = res
    return res


async def post_channel_message(team_id: str, channel_id: str, html: str):
    return await graph_request(
        "POST", f"/teams/{team_id}/channels/{channel_id}/messages",
        json={"body": {"contentType": "html", "content": html}})


# ---- Recording recap: resolve online meeting -> recordings -> shareable link ----

async def resolve_online_meeting(join_url: str) -> dict:
    j = await graph_request("GET", om_path("/onlineMeetings"),
                            params={"$filter": f"JoinWebUrl eq '{join_url}'", "$top": "2"})
    vals = (j or {}).get("value", [])
    if not vals:
        raise GraphError(404, "No Teams online meeting matches this join link.")
    return vals[0]


async def list_recordings(meeting_id: str) -> list[dict]:
    j = await graph_request("GET", om_path(f"/onlineMeetings/{quote(meeting_id, safe='')}/recordings"))
    return (j or {}).get("value", [])


def drive_item_from_content_url(content_url: str):
    parts = [p for p in (content_url or "").split("?")[0].split("/") if p]
    try:
        i = parts.index("drives")
        if parts[i + 2] == "items":
            return parts[i + 1], parts[i + 3]
    except (ValueError, IndexError):
        pass
    return None


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def _parse_dt(t: str):
    try:
        return datetime.fromisoformat((t or "").replace("Z", "+00:00"))
    except Exception:
        return None


async def _recording_mp4s() -> list[dict]:
    """Scheduled-meeting recordings land in the organizer's OneDrive /Recordings folder."""
    sel = {"$select": "id,name,webUrl,file,size,createdDateTime,parentReference"}
    files: list[dict] = []
    try:
        j = await graph_request("GET", org_path("/drive/root:/Recordings:/children"), params=sel)
        files = (j or {}).get("value", [])
    except GraphError as e:
        if e.status != 404:
            raise
    if not files:
        j = await graph_request("GET", org_path("/drive/root/search(q='Meeting Recording')"), params=sel)
        files = (j or {}).get("value", [])
    return [x for x in files if x.get("file") and (x.get("name") or "").lower().endswith(".mp4")]


async def find_recording_item(subject: str = "", near_time: str | None = None):
    files = await _recording_mp4s()
    if not files:
        raise GraphError(404, "The recording file is not available in the organizer's OneDrive yet.")
    subj = _norm(subject)
    if subj:
        matches = [f for f in files if subj in _norm(f.get("name"))]
        if matches:
            files = matches
    nt = _parse_dt(near_time) if near_time else None
    if nt:
        files = sorted(files, key=lambda f: abs(((_parse_dt(f.get("createdDateTime")) or nt) - nt).total_seconds()))
        best = files[0]
    else:
        best = max(files, key=lambda x: x.get("createdDateTime", ""))
    return best["parentReference"]["driveId"], best["id"]


async def create_share_link(drive_id: str, item_id: str):
    path = f"/drives/{quote(drive_id, safe='')}/items/{quote(item_id, safe='')}/createLink"
    try:
        p = await graph_request("POST", path, json={"type": "view", "scope": "anonymous"})
        return (p.get("link") or {}).get("webUrl"), "anonymous"
    except GraphError as e:
        if e.status not in (400, 403):
            raise
        p = await graph_request("POST", path, json={"type": "view", "scope": "organization"})
        return (p.get("link") or {}).get("webUrl"), "organization"


# ---- Change-notification subscriptions (recording availability) ----

def _sub_expiration(minutes: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S.0000000Z")


async def create_subscription(resource: str, notification_url: str, lifecycle_url: str,
                              client_state: str, minutes: int = 4200) -> dict:
    body = {
        "changeType": "created",
        "notificationUrl": notification_url,
        "lifecycleNotificationUrl": lifecycle_url,
        "resource": resource,
        "expirationDateTime": _sub_expiration(minutes),
        "clientState": client_state,
    }
    return await graph_request("POST", "/subscriptions", json=body)


async def renew_subscription(sid: str, minutes: int = 4200) -> dict:
    return await graph_request("PATCH", f"/subscriptions/{quote(sid, safe='')}",
                               json={"expirationDateTime": _sub_expiration(minutes)})


async def delete_subscription(sid: str):
    return await graph_request("DELETE", f"/subscriptions/{quote(sid, safe='')}")


async def list_subscriptions() -> list[dict]:
    j = await graph_request("GET", "/subscriptions")
    return (j or {}).get("value", [])


async def get_online_meeting(meeting_id: str) -> dict:
    return await graph_request("GET", om_path(f"/onlineMeetings/{quote(meeting_id, safe='')}"),
                               params={"$select": "id,joinWebUrl,subject"})
