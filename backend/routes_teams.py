import os
import re
from urllib.parse import quote

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from core import CONTENT_ID, api_router, db, require_admin
import graph

TEAM_NAME = os.environ.get("GRAPH_TEAM_NAME", "Fisher Family Organization")
CHANNEL_NAME = os.environ.get("GRAPH_CHANNEL_NAME", "General")

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME = re.compile(r"^\d{2}:\d{2}$")


class Attachment(BaseModel):
    title: str = ""
    link: str = ""


class TeamsMeetingIn(BaseModel):
    name: str = Field(default="Family Meeting", max_length=300)
    meetingDate: str = ""
    startTime: str = ""
    endTime: str = ""
    timezone: str = "America/Chicago"
    purpose: str = ""
    agenda: str = ""
    attachments: list[Attachment] = []
    postToChannel: bool = True
    inviteScope: str = "all"
    inviteRoles: list[str] = []
    inviteMemberIds: list[str] = []
    includeListEmail: bool = True


def _validate_dt(m: TeamsMeetingIn):
    if not _DATE.match(m.meetingDate or "") or not _TIME.match(m.startTime or "") or not _TIME.match(m.endTime or ""):
        raise HTTPException(status_code=400, detail="Set a valid date, start time and end time before creating the Teams meeting.")


async def _attendee_emails(body: "TeamsMeetingIn") -> list[str]:
    doc = await db.settings.find_one({"_id": CONTENT_ID})
    notif = ((doc or {}).get("content", {}) or {}).get("notifications") or {}
    emails: set[str] = set()
    if body.includeListEmail:
        le = (notif.get("listEmail") or "").strip().lower()
        if "@" in le:
            emails.add(le)
    member_q = None
    if body.inviteScope == "all":
        member_q = {"is_active": True}
    elif body.inviteScope == "roles" and body.inviteRoles:
        member_q = {"is_active": True, "role": {"$in": body.inviteRoles}}
    elif body.inviteScope == "members" and body.inviteMemberIds:
        member_q = {"is_active": True, "id": {"$in": body.inviteMemberIds}}
    if member_q is not None:
        async for m in db.members.find(member_q, {"email": 1}):
            e = (m.get("email") or "").strip().lower()
            if "@" in e:
                emails.add(e)
    emails.discard(graph.organizer().lower())
    return sorted(emails)


def _event_body_html(m: TeamsMeetingIn) -> str:
    parts = []
    if (m.purpose or "").strip():
        parts.append(f"<p><b>Purpose</b></p>{m.purpose}")
    if (m.agenda or "").strip():
        parts.append(f"<p><b>Agenda</b></p>{m.agenda}")
    atts = [a for a in m.attachments if (a.link or "").strip()]
    if atts:
        links = "".join(f'<li><a href="{a.link}">{(a.title or a.link)}</a></li>' for a in atts)
        parts.append(f"<p><b>Documents</b></p><ul>{links}</ul>")
    parts.append("<p style='color:#64748b;font-size:12px'>Created from the Fisher Family Portal.</p>")
    return "".join(parts)


def _event_payload(m: TeamsMeetingIn, attendees: list[str], with_online: bool = True) -> dict:
    tz = m.timezone or "America/Chicago"
    payload = {
        "subject": m.name or "Family Meeting",
        "body": {"contentType": "HTML", "content": _event_body_html(m)},
        "start": {"dateTime": f"{m.meetingDate}T{m.startTime}:00", "timeZone": tz},
        "end": {"dateTime": f"{m.meetingDate}T{m.endTime}:00", "timeZone": tz},
        "attendees": [{"emailAddress": {"address": a}, "type": "required"} for a in attendees],
    }
    if with_online:
        payload["isOnlineMeeting"] = True
        payload["onlineMeetingProvider"] = "teamsForBusiness"
    return payload


@api_router.get("/teams/status")
async def teams_status(fresh: bool = False, user: dict = Depends(require_admin)):
    if not graph.graph_configured():
        return {"configured": False, "organizer": graph.organizer(), "organizer_ok": False,
                "error": "Microsoft Graph is not configured on the server."}
    roles = []
    claims = {}
    if fresh:
        graph._token_cache["value"] = None
    try:
        tok = await graph.get_token()
        claims = graph.decode_token_claims(tok)
        roles = claims.get("roles") or []
    except graph.GraphError as e:
        return {"configured": True, "organizer": graph.organizer(), "organizer_ok": False,
                "status": e.status, "error": "Token error: " + e.text[:400]}
    diag = {"token_appid": claims.get("appid") or claims.get("azp"),
            "token_app_name": claims.get("app_displayname"),
            "token_tenant": claims.get("tid"),
            "token_type": ("application" if claims.get("idtyp") == "app" or not claims.get("scp") else "delegated")}
    has_cal = "Calendars.ReadWrite" in roles
    try:
        cal = await graph.graph_request("GET", graph.org_path("/calendar?$select=id,name,owner"))
        owner = (cal or {}).get("owner") or {}
        chan = {}
        try:
            tc = await graph.resolve_team_and_channel(TEAM_NAME, CHANNEL_NAME)
            chan = {"team_found": True, "team_name": tc["team_name"], "channel_name": tc["channel_name"]}
        except graph.GraphError as ce:
            chan = {"team_found": False, "team_status": ce.status, "team_error": ce.text[:200]}
        return {"configured": True, "organizer": graph.organizer(), "organizer_ok": True,
                "granted_roles": roles, "has_calendars_readwrite": has_cal, **diag, **chan,
                "organizer_name": owner.get("name"), "organizer_mail": owner.get("address"),
                "calendar_id": (cal or {}).get("id")}
    except graph.GraphError as e:
        return {"configured": True, "organizer": graph.organizer(), "organizer_ok": False,
                "status": e.status, "granted_roles": roles, "has_calendars_readwrite": has_cal, **diag,
                "error": e.text[:600]}


def _channel_message_html(m: TeamsMeetingIn, join_url: str) -> str:
    when = f"{m.meetingDate} {m.startTime}&ndash;{m.endTime} ({m.timezone})"
    parts = [f"<h3>{m.name or 'Family Meeting'}</h3>", f"<p><b>When:</b> {when}</p>"]
    if (m.purpose or "").strip():
        parts.append(f"<p><b>Purpose</b></p>{m.purpose}")
    if (m.agenda or "").strip():
        parts.append(f"<p><b>Agenda</b></p>{m.agenda}")
    atts = [a for a in m.attachments if (a.link or "").strip()]
    if atts:
        links = "".join(f'<li><a href="{a.link}">{(a.title or a.link)}</a></li>' for a in atts)
        parts.append(f"<p><b>Documents</b></p><ul>{links}</ul>")
    parts.append(f'<p><a href="{join_url}">Join the Microsoft Teams meeting</a></p>')
    return "".join(parts)


@api_router.post("/teams/meetings")
async def create_teams_meeting(body: TeamsMeetingIn, user: dict = Depends(require_admin)):
    if not graph.graph_configured():
        raise HTTPException(status_code=400, detail="Microsoft Teams integration is not configured.")
    _validate_dt(body)
    attendees = await _attendee_emails(body)
    try:
        e = await graph.graph_request("POST", graph.org_path("/events"), json=_event_payload(body, attendees))
    except graph.GraphError as ex:
        raise HTTPException(status_code=400, detail=f"Microsoft Graph error creating meeting: {ex.text[:400]}")
    om = e.get("onlineMeeting") or {}
    join_url = om.get("joinUrl")
    out = {"graphEventId": e.get("id"), "joinUrl": join_url, "webLink": e.get("webLink"),
           "attendeeCount": len(attendees), "channel_posted": False}
    if body.postToChannel and join_url:
        try:
            tc = await graph.resolve_team_and_channel(TEAM_NAME, CHANNEL_NAME)
            await graph.post_channel_message(tc["team_id"], tc["channel_id"], _channel_message_html(body, join_url))
            out.update(channel_posted=True, channel_name=tc["channel_name"], team_name=tc["team_name"])
        except graph.GraphError as ce:
            out.update(channel_posted=False, channel_status=ce.status, channel_error=ce.text[:300])
    return out


@api_router.patch("/teams/meetings/{event_id}")
async def update_teams_meeting(event_id: str, body: TeamsMeetingIn, user: dict = Depends(require_admin)):
    if not graph.graph_configured():
        raise HTTPException(status_code=400, detail="Microsoft Teams integration is not configured.")
    _validate_dt(body)
    attendees = await _attendee_emails(body)
    try:
        e = await graph.graph_request(
            "PATCH", graph.org_path(f"/events/{quote(event_id, safe='')}"),
            json=_event_payload(body, attendees, with_online=False))
    except graph.GraphError as ex:
        if ex.status in (404, 410):
            raise HTTPException(status_code=404, detail="This Teams meeting no longer exists. Create it again.")
        raise HTTPException(status_code=400, detail=f"Microsoft Graph error updating meeting: {ex.text[:400]}")
    om = (e or {}).get("onlineMeeting") or {}
    return {"graphEventId": event_id, "joinUrl": om.get("joinUrl"), "webLink": (e or {}).get("webLink"),
            "attendeeCount": len(attendees)}


@api_router.post("/teams/meetings/{event_id}/recording")
async def fetch_meeting_recording(event_id: str, user: dict = Depends(require_admin)):
    if not graph.graph_configured():
        raise HTTPException(status_code=400, detail="Microsoft Teams integration is not configured.")
    try:
        ev = await graph.graph_request(
            "GET", graph.org_path(f"/events/{quote(event_id, safe='')}"),
            params={"$select": "id,subject,onlineMeeting,start"})
    except graph.GraphError as ex:
        if ex.status in (404, 410):
            raise HTTPException(status_code=404, detail="This Teams meeting no longer exists.")
        raise HTTPException(status_code=400, detail=f"Microsoft Graph error reading meeting: {ex.text[:300]}")
    join = ((ev or {}).get("onlineMeeting") or {}).get("joinUrl")
    if not join:
        raise HTTPException(status_code=400, detail="This meeting has no Teams online meeting attached.")
    try:
        om = await graph.resolve_online_meeting(join)
        recs = await graph.list_recordings(om["id"])
    except graph.GraphError as ex:
        if ex.status == 403:
            raise HTTPException(status_code=403, detail=(
                "Microsoft blocked reading the recording. The admin must grant "
                "'OnlineMeetingRecording.Read.All' consent and apply a Teams application access "
                "policy for the organizer, then try again."))
        raise HTTPException(status_code=400, detail=f"Microsoft Graph error reading recordings: {ex.text[:300]}")
    if not recs:
        raise HTTPException(status_code=409, detail=(
            "The recording isn't published yet. Teams usually posts it within a few minutes "
            "of the meeting ending — try again shortly."))
    rec = max(recs, key=lambda x: x.get("createdDateTime", ""))
    try:
        ids = graph.drive_item_from_content_url(rec.get("recordingContentUrl") or "")
        if ids:
            drive_id, item_id = ids
        else:
            start = ((ev.get("start") or {}).get("dateTime"))
            drive_id, item_id = await graph.find_recording_item(ev.get("subject") or "Recording", start)
        url, scope = await graph.create_share_link(drive_id, item_id)
    except graph.GraphError as ex:
        if ex.status == 403:
            raise HTTPException(status_code=403, detail=(
                "Microsoft blocked creating a share link. The admin must grant 'Files.ReadWrite.All' "
                "consent (and enable link sharing in SharePoint) to produce a link family members can open."))
        raise HTTPException(status_code=400, detail=f"Microsoft Graph error creating link: {ex.text[:300]}")
    if not url:
        raise HTTPException(status_code=400, detail="Microsoft did not return a shareable link for the recording.")
    return {"url": url, "scope": scope, "createdDateTime": rec.get("createdDateTime")}


@api_router.post("/teams/meetings/{event_id}/cancel")
async def cancel_teams_meeting(event_id: str, user: dict = Depends(require_admin)):
    if not graph.graph_configured():
        raise HTTPException(status_code=400, detail="Microsoft Teams integration is not configured.")
    ev_path = graph.org_path(f"/events/{quote(event_id, safe='')}")
    try:
        await graph.graph_request("POST", ev_path + "/cancel", json={"comment": "This family meeting has been cancelled."})
        return {"ok": True}
    except graph.GraphError as ex:
        if ex.status in (404, 410):
            return {"ok": True, "already_gone": True}
        # events without attendees cannot be "cancelled" -> fall back to delete
        try:
            await graph.graph_request("DELETE", ev_path)
            return {"ok": True, "deleted": True}
        except graph.GraphError as ex2:
            if ex2.status in (404, 410):
                return {"ok": True, "already_gone": True}
            raise HTTPException(status_code=400, detail=f"Microsoft Graph error cancelling meeting: {ex2.text[:400]}")
