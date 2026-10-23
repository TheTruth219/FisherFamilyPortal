import os
import re
import secrets
from datetime import datetime, timezone
from urllib.parse import quote

from fastapi import BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from core import CONTENT_ID, WEBHOOK_CRON_SECRET, api_router, db, logger, require_admin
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


def _event_body_html(m: TeamsMeetingIn, join_url: str = "") -> str:
    parts = []
    if (join_url or "").strip():
        parts.append(f'<p><a href="{join_url}">Join the Microsoft Teams meeting</a></p>')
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


def _event_payload(m: TeamsMeetingIn, attendees: list[str], with_online: bool = True, join_url: str = "") -> dict:
    tz = m.timezone or "America/Chicago"
    payload = {
        "subject": m.name or "Family Meeting",
        "body": {"contentType": "HTML", "content": _event_body_html(m, join_url)},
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
    # Read the existing join URL so we can re-inject the Teams "Join" link into the event body.
    # A PATCH to body.content overwrites Graph's auto-generated join block, which would otherwise
    # leave newly-added attendees with an invite that has no Teams link.
    join_url = ""
    try:
        cur = await graph.graph_request(
            "GET", graph.org_path(f"/events/{quote(event_id, safe='')}"), params={"$select": "onlineMeeting"})
        join_url = ((cur or {}).get("onlineMeeting") or {}).get("joinUrl") or ""
    except graph.GraphError:
        pass
    try:
        e = await graph.graph_request(
            "PATCH", graph.org_path(f"/events/{quote(event_id, safe='')}"),
            json=_event_payload(body, attendees, with_online=False, join_url=join_url))
    except graph.GraphError as ex:
        if ex.status in (404, 410):
            raise HTTPException(status_code=404, detail="This Teams meeting no longer exists. Create it again.")
        raise HTTPException(status_code=400, detail=f"Microsoft Graph error updating meeting: {ex.text[:400]}")
    om = (e or {}).get("onlineMeeting") or {}
    return {"graphEventId": event_id, "joinUrl": om.get("joinUrl") or join_url, "webLink": (e or {}).get("webLink"),
            "attendeeCount": len(attendees)}


@api_router.post("/teams/past/{meeting_id}/recording")
async def fetch_past_meeting_recording(meeting_id: str, user: dict = Depends(require_admin)):
    if not graph.graph_configured():
        raise HTTPException(status_code=400, detail="Microsoft Teams integration is not configured.")
    doc = await db.settings.find_one({"_id": CONTENT_ID}) or {}
    past = ((doc.get("content") or {}).get("meetings") or {}).get("past") or []
    mtg = next((m for m in past if m.get("id") == meeting_id), None)
    if mtg is None:
        raise HTTPException(status_code=404, detail="Past meeting not found.")
    join = (mtg.get("teamsLink") or "").strip()
    subject = mtg.get("name") or ""
    if not join and mtg.get("graphEventId"):
        try:
            ev = await graph.graph_request(
                "GET", graph.org_path(f"/events/{quote(mtg['graphEventId'], safe='')}"),
                params={"$select": "id,subject,onlineMeeting"})
            join = ((ev or {}).get("onlineMeeting") or {}).get("joinUrl") or ""
            subject = ev.get("subject") or subject
        except graph.GraphError:
            join = ""
    if not join:
        raise HTTPException(status_code=400, detail="This meeting has no Teams meeting link, so there's no recording to fetch. Paste the recording link instead.")
    data = await _recording_link_for_join(join, subject)
    await db.settings.update_one(
        {"_id": CONTENT_ID},
        {"$set": {"content.meetings.past.$[m].recordingUrl": data["url"],
                  "content.meetings.past.$[m].recordingScope": data["scope"],
                  "updated_at": datetime.now(timezone.utc).isoformat()}},
        array_filters=[{"m.id": meeting_id}])
    return data


async def _recording_link_for_join(join: str, subject: str) -> dict:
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
        url, scope = await _share_link_for_recording(rec, subject)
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


# ---- Shared: build a shareable link from a recording object ----

async def _share_link_for_recording(rec: dict, subject: str = ""):
    ids = graph.drive_item_from_content_url(rec.get("recordingContentUrl") or "")
    if ids:
        drive_id, item_id = ids
    else:
        drive_id, item_id = await graph.find_recording_item(subject, rec.get("createdDateTime"))
    return await graph.create_share_link(drive_id, item_id)


# ---- Auto recaps: Graph change-notification subscription + webhook ----

SUB_KEY = "recordings"


def _notif_base() -> str:
    return (os.environ.get("FRONTEND_URL") or "").rstrip("/")


def _client_state() -> str:
    return (os.environ.get("GRAPH_WEBHOOK_STATE") or "").strip()


def _recording_resource() -> str:
    return f"users/{graph.organizer_id()}/onlineMeetings/getAllRecordings"


def _norm_join(u: str) -> str:
    return (u or "").split("?")[0].strip().rstrip("/").lower()


async def _delete_recording_subscriptions():
    try:
        subs = await graph.list_subscriptions()
    except graph.GraphError:
        return
    oid = graph.organizer_id().lower()
    for s in subs:
        res = (s.get("resource") or "").lower()
        if "getallrecordings" in res and (not oid or oid in res):
            try:
                await graph.delete_subscription(s.get("id"))
            except graph.GraphError:
                pass


async def _ensure_subscription(force_create: bool = False):
    if not graph.graph_configured() or not _client_state():
        return None
    base = _notif_base()
    if not base.startswith("https://"):
        return None
    notif_url = f"{base}/api/teams/notifications"
    life_url = f"{base}/api/teams/notifications/lifecycle"
    now = datetime.now(timezone.utc).isoformat()
    doc = await db.graph_subscriptions.find_one({"_id": SUB_KEY})
    sid = (doc or {}).get("subscription_id")
    if sid and not force_create:
        try:
            r = await graph.renew_subscription(sid)
            await db.graph_subscriptions.update_one(
                {"_id": SUB_KEY}, {"$set": {"expiration": r.get("expirationDateTime"), "last_error": None, "updated_at": now}}, upsert=True)
            return r
        except graph.GraphError as e:
            if e.status not in (404, 410):
                await db.graph_subscriptions.update_one({"_id": SUB_KEY}, {"$set": {"last_error": e.text[:300], "updated_at": now}}, upsert=True)
                # fall through to recreate
    # Graph allows only ONE getAllRecordings subscription per app+user+tenant. Delete any that
    # already exist for this resource (including leftovers from another environment, e.g. preview)
    # so creating a fresh one for THIS environment's callback URL never hits the limit.
    await _delete_recording_subscriptions()
    r = await graph.create_subscription(_recording_resource(), notif_url, life_url, _client_state())
    await db.graph_subscriptions.update_one(
        {"_id": SUB_KEY},
        {"$set": {"subscription_id": r.get("id"), "expiration": r.get("expirationDateTime"),
                  "resource": r.get("resource"), "last_error": None, "updated_at": now}}, upsert=True)
    return r


async def _apply_recording_to_meeting(join_web_url: str, subject: str, rec: dict) -> bool:
    doc = await db.settings.find_one({"_id": CONTENT_ID})
    if not doc:
        return False
    content = doc.get("content") or {}
    meetings = content.get("meetings") or {}
    njoin = _norm_join(join_web_url)
    target = None
    for scope in ("upcoming", "past"):
        for mtg in meetings.get(scope) or []:
            if njoin and _norm_join(mtg.get("teamsLink")) == njoin:
                target = mtg
                break
        if target:
            break
    if target is None:
        return False
    if target.get("recordingUrl"):
        return True
    try:
        url, scope_kind = await _share_link_for_recording(rec, subject or target.get("name") or "")
    except graph.GraphError:
        return False
    target["recordingUrl"] = url
    target["recordingScope"] = scope_kind
    await db.settings.update_one(
        {"_id": CONTENT_ID}, {"$set": {"content": content, "updated_at": datetime.now(timezone.utc).isoformat()}})
    return True


async def sweep_missing_recordings() -> int:
    """Fill recordingUrl for meetings that ended in the last 7 days but have no link yet."""
    if not graph.graph_configured():
        return 0
    doc = await db.settings.find_one({"_id": CONTENT_ID}) or {}
    now = datetime.now(timezone.utc)
    found = 0
    for mtg in ((doc.get("content") or {}).get("meetings") or {}).get("past") or []:
        join = (mtg.get("teamsLink") or "").strip()
        if not join or mtg.get("recordingUrl") or not mtg.get("endedAt"):
            continue
        try:
            if (now - datetime.fromisoformat(mtg["endedAt"])).days > 7:
                continue
            om = await graph.resolve_online_meeting(join)
            recs = await graph.list_recordings(om["id"])
        except (graph.GraphError, ValueError, KeyError) as ex:
            logger.info(f"Recording sweep {mtg.get('id')}: {str(ex)[:200]}")
            continue
        if recs:
            rec = max(recs, key=lambda x: x.get("createdDateTime", ""))
            if await _apply_recording_to_meeting(join, mtg.get("name") or "", rec):
                found += 1
    logger.info(f"Recording sweep: {found} link(s) added")
    return found



async def _process_recording_notification(n: dict):
    res = n.get("resource") or ((n.get("resourceData") or {}).get("@odata.id"))
    if not res:
        return
    try:
        rec = await graph.graph_request("GET", "/" + res.lstrip("/"))
    except graph.GraphError:
        return
    rid = rec.get("id")
    if rid and await db.graph_recording_events.find_one({"_id": rid}):
        return
    mid = rec.get("meetingId")
    if not mid:
        return
    join, subject = "", ""
    try:
        om = await graph.get_online_meeting(mid)
        join = om.get("joinWebUrl") or ""
        subject = om.get("subject") or ""
    except graph.GraphError:
        pass
    applied = await _apply_recording_to_meeting(join, subject, rec)
    now = datetime.now(timezone.utc)
    await db.graph_subscriptions.update_one({"_id": SUB_KEY}, {"$set": {"last_notification_at": now.isoformat()}}, upsert=True)
    if rid and applied:
        await db.graph_recording_events.insert_one({"_id": rid, "created_at": now})


@api_router.post("/teams/notifications")
async def teams_notifications(request: Request, background_tasks: BackgroundTasks):
    token = request.query_params.get("validationToken")
    if token is not None:
        return Response(content=token, media_type="text/plain")
    body = await request.json()
    for n in body.get("value", []):
        if not secrets.compare_digest(str(n.get("clientState", "")), _client_state()):
            continue
        if n.get("changeType") == "created":
            background_tasks.add_task(_process_recording_notification, n)
    return Response(status_code=202)


@api_router.post("/teams/notifications/lifecycle")
async def teams_notifications_lifecycle(request: Request, background_tasks: BackgroundTasks):
    token = request.query_params.get("validationToken")
    if token is not None:
        return Response(content=token, media_type="text/plain")
    body = await request.json()
    for n in body.get("value", []):
        if not secrets.compare_digest(str(n.get("clientState", "")), _client_state()):
            continue
        ev = n.get("lifecycleEvent")
        if ev == "reauthorizationRequired":
            background_tasks.add_task(_ensure_subscription, False)
        elif ev == "subscriptionRemoved":
            background_tasks.add_task(_ensure_subscription, True)
    return Response(status_code=202)


@api_router.post("/teams/notifications/subscribe")
async def subscribe_recordings(user: dict = Depends(require_admin)):
    if not graph.graph_configured():
        raise HTTPException(status_code=400, detail="Microsoft Teams integration is not configured.")
    if not _client_state():
        raise HTTPException(status_code=400, detail="Server is missing GRAPH_WEBHOOK_STATE; cannot enable automatic recaps.")
    if not _notif_base().startswith("https://"):
        raise HTTPException(status_code=400, detail="Server FRONTEND_URL is not an https origin; cannot register the webhook.")
    try:
        r = await _ensure_subscription(force_create=True)
    except graph.GraphError as e:
        raise HTTPException(status_code=400, detail=f"Microsoft Graph could not create the subscription: {e.text[:300]}")
    return {"ok": True, "subscriptionId": (r or {}).get("id"), "expiration": (r or {}).get("expirationDateTime")}


@api_router.get("/teams/notifications/status")
async def recordings_subscription_status(user: dict = Depends(require_admin)):
    doc = await db.graph_subscriptions.find_one({"_id": SUB_KEY}) or {}
    return {"active": bool(doc.get("subscription_id")), "expiration": doc.get("expiration"),
            "last_error": doc.get("last_error"), "last_notification_at": doc.get("last_notification_at")}


@api_router.post("/cron/teams-recording-subscription")
async def cron_renew_recording_subscription(request: Request, background_tasks: BackgroundTasks):
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else ""
    if not WEBHOOK_CRON_SECRET or not secrets.compare_digest(token, WEBHOOK_CRON_SECRET):
        raise HTTPException(status_code=401, detail="Unauthorized")
    run_id = request.headers.get("X-Webhook-Id") or ""
    if run_id:
        if await db.cron_runs.find_one({"_id": run_id}):
            return {"ok": True, "duplicate": True}
        await db.cron_runs.insert_one({"_id": run_id, "created_at": datetime.now(timezone.utc)})
    background_tasks.add_task(_ensure_subscription, False)
    return {"ok": True}
