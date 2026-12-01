# Here are your Instructions

## Family video library

**Documents → Videos** allows signed-in members to share and watch MP4s up to
250 MiB. Admins can edit titles and categories or remove videos. Uploads retry
from the last accepted chunk while the upload dialog remains open. Use H.264
with AAC for broad browser support.

1. Create a private SharePoint document library for the portal's videos and
   set `VIDEO_SHAREPOINT_DRIVE_ID` to its Microsoft Graph drive ID. The portal
   stores videos at the root of this library. Keep the library's sharing
   policy private.
2. Configure the backend's existing `GRAPH_TENANT_ID`, `GRAPH_CLIENT_ID`,
   and `GRAPH_CLIENT_SECRET`. Grant the Graph application access to read and
   write files in the library. Prefer a dedicated SharePoint site and a
   site-scoped `Sites.Selected` application grant with the `write` role.
3. Set `FRONTEND_URL` to the portal's public origin. With separate frontend
   and API origins, include the frontend origin in `CORS_ORIGINS` and keep
   the backend URL set in `REACT_APP_BACKEND_URL`.
4. Verify with a portal member who has no Microsoft account. Upload an MP4,
   find it by title and category, play and seek on desktop and mobile, and
   confirm the playback URL denies a signed-out request.

MongoDB holds the catalog. Video files and thumbnails are served through
authenticated portal endpoints. SharePoint upload and download URLs stay on
the server. If the library is moved, migrate its catalog references along
with the files.
