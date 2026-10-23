import secrets
from datetime import datetime, timezone
from fastapi import BackgroundTasks, HTTPException, Request
from core import (
    WEBHOOK_CRON_SECRET,
    api_router,
    db,
    process_meeting_followups,
    archive_finished_meetings,
    process_meeting_reminders,
)
from routes_teams import sweep_missing_recordings


async def _meeting_wrapup():
    await archive_finished_meetings()
    await sweep_missing_recordings()
    await process_meeting_followups()


@api_router.post("/cron/meeting-reminders")
async def cron_meeting_reminders(request: Request, background_tasks: BackgroundTasks):
    # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else ""
    if not WEBHOOK_CRON_SECRET or not secrets.compare_digest(token, WEBHOOK_CRON_SECRET):
        raise HTTPException(status_code=401, detail="Unauthorized")
    run_id = request.headers.get("X-Webhook-Id") or ""
    if run_id:
        existing = await db.cron_runs.find_one({"_id": run_id})
        if existing:
            return {"ok": True, "duplicate": True}
        await db.cron_runs.insert_one({"_id": run_id, "created_at": datetime.now(timezone.utc)})
    background_tasks.add_task(process_meeting_reminders)
    background_tasks.add_task(_meeting_wrapup)
    return {"ok": True}
