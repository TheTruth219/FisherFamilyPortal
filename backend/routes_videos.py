"""Private SharePoint video catalog, resumable uploads, and byte-range playback."""

import os
import re
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx
from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from anyio import CancelScope
from starlette.responses import StreamingResponse

from core import api_router, db, get_current_user, require_admin
from graph import GraphError, graph_request

CHUNK_SIZE = 10 * 320 * 1024
MAX_SIZE = 250 * 1024 * 1024
GRAPH_SETTINGS = ("GRAPH_TENANT_ID", "GRAPH_CLIENT_ID", "GRAPH_CLIENT_SECRET", "VIDEO_SHAREPOINT_DRIVE_ID")
CATALOG_FIELDS = {"_id": 0, "id": 1, "title": 1, "category": 1, "created_at": 1}
PRIVATE_HEADERS = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}


class VideoDetails(BaseModel):
    title: str = Field(min_length=1, max_length=120, pattern=r"\S")
    category: Literal["Reunion", "Family History", "Family Business", "Other"]


class VideoUpload(VideoDetails):
    id: UUID
    size: int = Field(gt=12, le=MAX_SIZE)


async def require_portal_origin(request: Request):
    """Keep video requests private even when the shared CORS policy is permissive."""
    frontend = urlsplit(os.environ.get("FRONTEND_URL", ""))
    portal_origin = f"{frontend.scheme}://{frontend.netloc}" if frontend.netloc else None
    origin = request.headers.get("Origin")
    if origin is not None:
        request_origin = f"{request.url.scheme}://{request.url.netloc}"
        if origin not in (portal_origin, request_origin):
            raise HTTPException(403, "Open videos from the family portal.")
    elif request.headers.get("Sec-Fetch-Site") == "cross-site":
        raise HTTPException(403, "Open videos from the family portal.")


VIDEO_ACCESS = [Depends(require_portal_origin)]


def storage_configured():
    return all(os.environ.get(key, "").strip() for key in GRAPH_SETTINGS)


def drive_path(drive_id):
    return f"/drives/{quote(drive_id, safe='')}"


def item_path(video):
    return f"{drive_path(video['drive_id'])}/items/{quote(video['item_id'], safe='')}"


async def sharepoint(method, path, **kwargs):
    try:
        return await graph_request(method, path, **kwargs)
    except GraphError as exc:
        if exc.status == 404:
            raise HTTPException(404, "The SharePoint item was not found.") from exc
        raise HTTPException(502, "SharePoint is currently unavailable. Please try again.") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "SharePoint is currently unavailable. Please try again.") from exc


async def published_video(video_id):
    video = await db.videos.find_one({"_id": str(video_id), "item_id": {"$exists": True}})
    if video is None:
        raise HTTPException(404, "Video not found.")
    return video


async def publish(video, item):
    if item.get("size") != video["size"] or not item.get("id"):
        raise HTTPException(502, "SharePoint did not confirm the complete video.")
    await db.videos.update_one(
        {"_id": video["_id"], "item_id": {"$exists": False}},
        {"$set": {"item_id": item["id"], "created_at": datetime.now(timezone.utc).isoformat()},
         "$unset": {"session_url": ""}},
    )
    return {"complete": True, "offset": video["size"]}


async def upload_status(video):
    if video.get("item_id"):
        return {"complete": True, "offset": video["size"]}
    if video.get("session_url"):
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                reply = await client.get(video["session_url"])
        except httpx.HTTPError as exc:
            raise HTTPException(502, "Could not check upload progress. Try again.") from exc
        if reply.status_code == 200:
            return {"complete": False, "offset": int(reply.json()["nextExpectedRanges"][0].split("-")[0])}
        if reply.status_code not in (404, 410):
            raise HTTPException(502, "Could not check upload progress. Try again.")

    # A completed upload may have lost its response before the catalog update.
    target = f"{drive_path(video['drive_id'])}/root:/{video['_id']}.mp4:"
    try:
        item = await sharepoint("GET", target)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
    else:
        return await publish(video, item)

    session = await sharepoint(
        "POST", f"{target}/createUploadSession",
        json={"item": {"@microsoft.graph.conflictBehavior": "fail"}},
    )
    claim = await db.videos.update_one(
        {"_id": video["_id"], "item_id": {"$exists": False}, "session_url": video.get("session_url")},
        {"$set": {"session_url": session["uploadUrl"]}},
    )
    if not claim.matched_count:
        current = await db.videos.find_one({"_id": video["_id"]})
        if current is None:
            raise HTTPException(404, "Upload not found.")
        return await upload_status(current)
    return {"complete": False, "offset": 0}


@api_router.get("/videos", dependencies=VIDEO_ACCESS)
async def list_videos(response: Response, user: dict = Depends(get_current_user)):
    response.headers.update(PRIVATE_HEADERS)
    cursor = db.videos.find({"item_id": {"$exists": True}}, CATALOG_FIELDS).sort("created_at", -1)
    return {"videos": [video async for video in cursor], "uploads_enabled": storage_configured(),
            "max_size": MAX_SIZE, "chunk_size": CHUNK_SIZE}


@api_router.post("/videos/uploads", dependencies=VIDEO_ACCESS)
async def start_upload(body: VideoUpload, user: dict = Depends(get_current_user)):
    if not storage_configured():
        raise HTTPException(503, "Video uploads are not configured.")
    video_id = str(body.id)
    await db.videos.update_one(
        {"_id": video_id},
        {"$setOnInsert": {
            "id": video_id, "owner_id": user["id"], "drive_id": os.environ["VIDEO_SHAREPOINT_DRIVE_ID"].strip(),
            "title": body.title.strip(), "category": body.category, "size": body.size,
        }},
        upsert=True,
    )
    video = await db.videos.find_one({"_id": video_id})
    if video["owner_id"] != user["id"]:
        raise HTTPException(404, "Upload not found.")
    if video["size"] != body.size:
        raise HTTPException(409, "The selected file does not match the original upload.")
    if not video.get("item_id"):
        await db.videos.update_one(
            {"_id": video_id, "item_id": {"$exists": False}},
            {"$set": {"title": body.title.strip(), "category": body.category}},
        )
    return await upload_status(video)


@api_router.put("/videos/uploads/{video_id}", dependencies=VIDEO_ACCESS)
async def upload_chunk(video_id: UUID, request: Request, user: dict = Depends(get_current_user)):
    video = await db.videos.find_one({"_id": str(video_id), "owner_id": user["id"]})
    if video is None:
        raise HTTPException(404, "Upload not found.")
    if video.get("item_id"):
        return {"complete": True, "offset": video["size"]}
    match = re.fullmatch(r"bytes (\d{1,10})-(\d{1,10})/(\d{1,10})", request.headers.get("Content-Range", ""))
    if not match or not video.get("session_url"):
        raise HTTPException(400, "Missing upload session or invalid byte range.")
    start, end, total = map(int, match.groups())
    length = end - start + 1
    if total != video["size"] or start % CHUNK_SIZE or not 0 <= start <= end < total or length != min(CHUNK_SIZE, total - start):
        raise HTTPException(400, "Invalid video chunk size or offset.")

    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > length:
            raise HTTPException(413, "Video chunk is larger than expected.")
        data.extend(part)
    if len(data) != length or (start == 0 and data[4:8] != b"ftyp"):
        raise HTTPException(400, "Select a valid MP4 video.")
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            reply = await client.put(
                video["session_url"], content=bytes(data),
                headers={"Content-Range": match[0], "Content-Type": "application/octet-stream"},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(502, "The upload was interrupted. Try again to resume.") from exc
    if reply.status_code in (200, 201):
        return await publish(video, reply.json())
    if reply.status_code == 202:
        return {"complete": False, "offset": int(reply.json()["nextExpectedRanges"][0].split("-")[0])}
    if reply.status_code in (404, 409, 410, 416):
        return await upload_status(video)
    raise HTTPException(502, "SharePoint could not accept the video. Try again to resume.")


@api_router.patch("/videos/{video_id}", dependencies=VIDEO_ACCESS)
async def edit_video(video_id: UUID, body: VideoDetails, user: dict = Depends(require_admin)):
    video = await published_video(video_id)
    result = await db.videos.update_one(
        {"_id": video["_id"], "item_id": video["item_id"]},
        {"$set": {"title": body.title.strip(), "category": body.category}},
    )
    if not result.matched_count:
        raise HTTPException(404, "Video not found.")
    return {"ok": True}


@api_router.delete("/videos/{video_id}", status_code=204, dependencies=VIDEO_ACCESS)
async def delete_video(video_id: UUID, user: dict = Depends(require_admin)):
    video = await published_video(video_id)
    try:
        await sharepoint("DELETE", item_path(video))
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
    await db.videos.delete_one({"_id": video["_id"], "item_id": video["item_id"]})


async def stream_private_file(url, media_type, range_header=None, image=False):
    client = httpx.AsyncClient(timeout=30, follow_redirects=True)
    try:
        upstream = await client.send(
            client.build_request("GET", url, headers={"Accept-Encoding": "identity", **({"Range": range_header} if range_header else {})}),
            stream=True,
        )
    except httpx.HTTPError as exc:
        await client.aclose()
        raise HTTPException(502, "Video storage is currently unavailable.") from exc
    if upstream.status_code == 416 and range_header:
        headers = dict(PRIVATE_HEADERS)
        if "content-range" in upstream.headers:
            headers["Content-Range"] = upstream.headers["content-range"]
        await client.aclose()
        return Response(status_code=416, headers=headers)
    if upstream.status_code not in (200, 206):
        await client.aclose()
        raise HTTPException(502, "Video storage is currently unavailable.")

    headers = dict(PRIVATE_HEADERS)
    for name in ("content-range", "content-length", "accept-ranges"):
        if name in upstream.headers:
            headers[name] = upstream.headers[name]
    if image:
        media_type = upstream.headers.get("content-type", "").split(";")[0]
        if media_type not in {"image/jpeg", "image/png", "image/webp"}:
            await client.aclose()
            raise HTTPException(404, "Thumbnail unavailable.")
    async def body():
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            with CancelScope(shield=True):
                await client.aclose()

    return StreamingResponse(
        body(), status_code=upstream.status_code, headers=headers, media_type=media_type,
    )


@api_router.get("/videos/{video_id}/play", dependencies=VIDEO_ACCESS)
async def play_video(video_id: UUID, request: Request, user: dict = Depends(get_current_user)):
    video = await published_video(video_id)
    item = await sharepoint("GET", item_path(video))
    url = item.get("@microsoft.graph.downloadUrl")
    if not url:
        raise HTTPException(502, "SharePoint did not provide the video.")
    range_header = request.headers.get("Range")
    if range_header and not re.fullmatch(r"bytes=(?:\d{1,16}-\d{0,16}|-\d{1,16})", range_header):
        return Response(status_code=416, headers={**PRIVATE_HEADERS, "Content-Range": f"bytes */{video['size']}"})
    return await stream_private_file(url, "video/mp4", range_header)


@api_router.get("/videos/{video_id}/thumbnail", dependencies=VIDEO_ACCESS)
async def video_thumbnail(video_id: UUID, user: dict = Depends(get_current_user)):
    video = await published_video(video_id)
    thumbnails = await sharepoint("GET", f"{item_path(video)}/thumbnails")
    url = next((entry.get("medium", {}).get("url") for entry in thumbnails.get("value", [])
                if entry.get("medium", {}).get("url")), None)
    if not url:
        raise HTTPException(404, "Thumbnail unavailable.")
    return await stream_private_file(url, None, image=True)
