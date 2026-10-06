import secrets
import uuid
from datetime import datetime, timedelta, timezone
from fastapi import BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from core import (
    MAGIC_LINK_TTL_MIN,
    MemberCreate,
    MemberUpdate,
    ROLES,
    _hash_token,
    api_router,
    db,
    public_member,
    require_admin,
    send_magic_link_email,
)

@api_router.get("/members")
async def list_members(user: dict = Depends(require_admin)):
    docs = await db.members.find().sort("created_at", 1).to_list(1000)
    return [public_member(m) for m in docs]


@api_router.post("/members")
async def create_member(body: MemberCreate, background_tasks: BackgroundTasks, user: dict = Depends(require_admin)):
    email = body.email.lower().strip()
    if body.role not in ROLES:
        raise HTTPException(status_code=422, detail="Invalid role")
    if await db.members.find_one({"email": email}):
        raise HTTPException(status_code=409, detail="A member with that email already exists.")
    now = datetime.now(timezone.utc).isoformat()
    member = {
        "id": str(uuid.uuid4()), "email": email,
        "first_name": body.first_name.strip(), "last_name": body.last_name.strip(),
        "role": body.role, "is_active": True, "token_version": 0,
        "created_at": now, "updated_at": now,
    }
    await db.members.insert_one(member)
    raw = secrets.token_urlsafe(32)
    await db.magic_link_tokens.insert_one({
        "token_hash": _hash_token(raw), "user_id": member["id"], "email": email,
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=MAGIC_LINK_TTL_MIN), "used": False,
    })
    background_tasks.add_task(send_magic_link_email, email, member["first_name"], raw, True)
    return public_member(member)


class MemberImportRow(BaseModel):
    first_name: str = ""
    last_name: str = ""
    email: str = ""
    role: str = "member"


class MemberImportIn(BaseModel):
    members: list[MemberImportRow] = []
    send_invites: bool = False


@api_router.post("/members/bulk-import")
async def bulk_import_members(body: MemberImportIn, background_tasks: BackgroundTasks, user: dict = Depends(require_admin)):
    created: list[str] = []
    skipped_existing: list[str] = []
    invalid: list[str] = []
    seen: set[str] = set()
    now = datetime.now(timezone.utc).isoformat()
    for row in body.members:
        email = (row.email or "").lower().strip()
        if "@" not in email or "." not in email.split("@")[-1]:
            invalid.append(row.email or "(blank)")
            continue
        if email in seen:
            skipped_existing.append(email)
            continue
        seen.add(email)
        if await db.members.find_one({"email": email}):
            skipped_existing.append(email)
            continue
        role = row.role if row.role in ROLES else "member"
        member = {
            "id": str(uuid.uuid4()), "email": email,
            "first_name": (row.first_name or "").strip(), "last_name": (row.last_name or "").strip(),
            "role": role, "is_active": True, "token_version": 0,
            "created_at": now, "updated_at": now,
        }
        await db.members.insert_one(member)
        created.append(email)
        if body.send_invites:
            raw = secrets.token_urlsafe(32)
            await db.magic_link_tokens.insert_one({
                "token_hash": _hash_token(raw), "user_id": member["id"], "email": email,
                "expires_at": datetime.now(timezone.utc) + timedelta(minutes=MAGIC_LINK_TTL_MIN), "used": False,
            })
            background_tasks.add_task(send_magic_link_email, email, member["first_name"], raw, True)
    return {
        "created_count": len(created), "skipped_existing_count": len(skipped_existing),
        "invalid_count": len(invalid), "invites_sent": len(created) if body.send_invites else 0,
        "created": created, "skipped_existing": skipped_existing, "invalid": invalid,
    }


@api_router.patch("/members/{member_id}")
async def update_member(member_id: str, body: MemberUpdate, user: dict = Depends(require_admin)):
    member = await db.members.find_one({"id": member_id})
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    updates = {}
    if body.role is not None:
        if body.role not in ROLES:
            raise HTTPException(status_code=422, detail="Invalid role")
        if member["id"] == user["id"] and body.role != "admin":
            raise HTTPException(status_code=400, detail="You cannot remove your own administrator role.")
        updates["role"] = body.role
    if body.first_name is not None:
        updates["first_name"] = body.first_name.strip()
    if body.last_name is not None:
        updates["last_name"] = body.last_name.strip()
    if body.email is not None:
        new_email = body.email.lower().strip()
        if new_email != member["email"]:
            clash = await db.members.find_one({"email": new_email})
            if clash and clash["id"] != member_id:
                raise HTTPException(status_code=409, detail="Another member already uses that email.")
            updates["email"] = new_email
    if body.is_active is not None:
        updates["is_active"] = body.is_active
        if body.is_active is False and member["id"] == user["id"]:
            raise HTTPException(status_code=400, detail="You cannot deactivate your own account.")
        # revoke existing sessions when deactivating
        if body.is_active is False:
            updates["token_version"] = member.get("token_version", 0) + 1
    if updates:
        updates["updated_at"] = datetime.now(timezone.utc).isoformat()
        await db.members.update_one({"id": member_id}, {"$set": updates})
    fresh = await db.members.find_one({"id": member_id})
    return public_member(fresh)


@api_router.post("/members/{member_id}/resend-invite")
async def resend_invite(member_id: str, background_tasks: BackgroundTasks, user: dict = Depends(require_admin)):
    member = await db.members.find_one({"id": member_id})
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    if not member.get("is_active", True):
        raise HTTPException(status_code=400, detail="Reactivate the member before sending a sign-in link.")
    raw = secrets.token_urlsafe(32)
    await db.magic_link_tokens.insert_one({
        "token_hash": _hash_token(raw), "user_id": member["id"], "email": member["email"],
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=MAGIC_LINK_TTL_MIN), "used": False,
    })
    background_tasks.add_task(send_magic_link_email, member["email"], member.get("first_name", ""), raw, True)
    return {"ok": True}
