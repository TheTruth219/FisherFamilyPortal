import { useCallback, useEffect, useState } from "react";
import { Film, Search, Upload } from "lucide-react";
import { SectionCard } from "@/components/Layout";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { useAuth } from "@/context/AuthContext";
import { api, formatApiErrorDetail } from "@/lib/api";

const CATEGORIES = ["Reunion", "Family History", "Family Business", "Other"];
const FIELD = "block w-full rounded-lg border border-slate-300 bg-white p-2";
const errorText = (error) => formatApiErrorDetail(error.response?.data?.detail || error.message);
const videoUrl = (id, action) => api.getUri({ url: `/videos/${id}/${action}` });

function VideoForm({ video, limits, onSaved, onCancel, onBusy }) {
  const [title, setTitle] = useState(video?.title || "");
  const [category, setCategory] = useState(video?.category || CATEGORIES[0]);
  const [file, setFile] = useState(null);
  const [uploadId, setUploadId] = useState(null);
  const [progress, setProgress] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function save(event) {
    event.preventDefault();
    setError("");
    if (!title.trim()) {
      setError("Enter a video title.");
      return;
    }
    if (!video && (!file || !/\.mp4$/i.test(file.name) || file.size <= 12 || file.size > limits.max_size)) {
      setError("Choose an MP4 file within the size limit.");
      return;
    }
    setBusy(true);
    onBusy(true);
    try {
      if (video) {
        await api.patch(`/videos/${video.id}`, { title, category });
      } else {
        const id = uploadId || crypto.randomUUID();
        setUploadId(id);
        setProgress(0);
        let { data: status } = await api.post("/videos/uploads", { id, title, category, size: file.size });
        while (!status.complete) {
          const start = status.offset;
          const end = Math.min(start + limits.chunk_size, file.size);
          if (!Number.isInteger(start) || start < 0 || end <= start) throw new Error("Invalid upload progress.");
          setProgress(Math.floor(100 * start / file.size));
          const { data } = await api.put(`/videos/uploads/${id}`, file.slice(start, end), {
            headers: { "Content-Type": "application/octet-stream", "Content-Range": `bytes ${start}-${end - 1}/${file.size}` },
            onUploadProgress: ({ loaded }) => setProgress(Math.min(99, Math.floor(100 * (start + loaded) / file.size))),
          });
          if (!data.complete && data.offset !== end) throw new Error("The upload was interrupted. Try again to resume.");
          status = data;
        }
      }
      onSaved();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
      onBusy(false);
    }
  }

  return (
    <form onSubmit={save} className="space-y-4">
      {!video && (
        <label className="block font-medium">Video file
          <input className={FIELD} type="file" required accept=".mp4,video/mp4" disabled={busy}
            onChange={(event) => {
              const selected = event.target.files[0];
              setFile(selected);
              setUploadId(null);
              setProgress(null);
              setError("");
              if (!title && selected) setTitle(selected.name.replace(/\.mp4$/i, "").slice(0, 120));
            }} />
        </label>
      )}
      <label className="block font-medium">Title
        <input className={FIELD} required maxLength={120} disabled={busy} value={title} onChange={(event) => setTitle(event.target.value)} />
      </label>
      <label className="block font-medium">Category
        <select className={FIELD} disabled={busy} value={category} onChange={(event) => setCategory(event.target.value)}>
          {CATEGORIES.map((item) => <option key={item}>{item}</option>)}
        </select>
      </label>
      {progress !== null && <progress className="w-full" aria-label="Upload progress" max={100} value={progress} />}
      {error && <p role="alert" className="text-red-700">{error}</p>}
      <div className="flex justify-end gap-2">
        <Button variant="outline" type="button" disabled={busy} onClick={onCancel}>Cancel</Button>
        <Button className="bg-blue-900" disabled={busy} type="submit">
          {busy ? (video ? "Saving…" : "Uploading…") : video ? "Save changes" : uploadId ? "Retry upload" : "Upload video"}
        </Button>
      </div>
    </form>
  );
}

function Thumbnail({ video }) {
  const [failed, setFailed] = useState(false);
  return (
    <div className="aspect-video overflow-hidden rounded-lg bg-slate-100 grid place-items-center">
      {failed ? <Film className="text-blue-900" size={36} aria-hidden="true" /> : (
        <img src={videoUrl(video.id, "thumbnail")} crossOrigin="use-credentials" loading="lazy" alt=""
          className="h-full w-full object-cover" onError={() => setFailed(true)} />
      )}
    </div>
  );
}

export default function VideoLibrary() {
  const { auth } = useAuth();
  const [catalog, setCatalog] = useState(null);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("All");
  const [dialog, setDialog] = useState(null);
  const [busy, setBusy] = useState(false);
  const [playbackError, setPlaybackError] = useState(false);
  const isAdmin = auth?.role === "admin";

  const load = useCallback(async (signal) => {
    setError("");
    try {
      const { data } = await api.get("/videos", { signal });
      setCatalog(data);
    } catch (err) {
      if (!signal?.aborted) setError(errorText(err));
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const videos = (catalog?.videos || []).filter((video) =>
    (category === "All" || category === video.category) &&
    `${video.title} ${video.category}`.toLowerCase().includes(search.trim().toLowerCase())
  );

  function open(mode, video) {
    setActionError("");
    setPlaybackError(false);
    setDialog({ mode, video });
  }

  function saved() {
    setDialog(null);
    load();
  }

  async function remove() {
    setBusy(true);
    setActionError("");
    try {
      await api.delete(`/videos/${dialog.video.id}`);
      saved();
    } catch (err) {
      setActionError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const selected = dialog?.video;
  return (
    <>
      <div className="documents-toolbar">
        <span className="documents-total" aria-live="polite">
          {catalog ? `${videos.length} video${videos.length === 1 ? "" : "s"} in your library` : "Family videos"}
        </span>
        <label className="document-search"><Search size={17} />
          <input type="search" aria-label="Search videos" placeholder="Find a video…" value={search} onChange={(e) => setSearch(e.target.value)} />
        </label>
        {catalog?.uploads_enabled && <Button className="min-h-[44px] bg-blue-900 gap-2" onClick={() => open("upload")}><Upload size={16} /> Upload video</Button>}
      </div>
      {catalog && !catalog.uploads_enabled && <p className="mb-4 text-slate-600">Video uploads are currently unavailable.</p>}
      <div className="document-filters">
        {["All", ...CATEGORIES].map((item) => (
          <button key={item} aria-pressed={category === item} onClick={() => setCategory(item)}
            className={`px-4 py-2 min-h-[44px] rounded-lg font-semibold border-2 ${category === item
              ? "bg-blue-900 text-white border-blue-900"
              : "bg-white text-blue-900 border-blue-200 hover:border-blue-900"}`}>
            {item}
          </button>
        ))}
      </div>
      <SectionCard>
        {error && <div role="alert" className="mb-4"><p>{error}</p><Button variant="outline" onClick={() => load()}>Try again</Button></div>}
        {!catalog && !error && <p role="status">Loading videos…</p>}
        {catalog && videos.length === 0 && (
          <p className="document-empty">
            {catalog.videos.length ? "No videos match your search or category." : "No videos have been shared yet."}
          </p>
        )}
        <div className="grid gap-5 md:grid-cols-2">
          {videos.map((video) => (
            <article key={video.id} className="border-2 border-slate-200 rounded-xl p-5 flex flex-col gap-3">
              <button type="button" className="rounded-lg" aria-label={`Watch ${video.title}`} onClick={() => open("play", video)}>
                <Thumbnail video={video} />
              </button>
              <div className="grow">
                <h2 className="text-xl font-bold text-slate-900 break-words">{video.title}</h2>
                <p className="text-slate-600">{video.category} · {new Date(video.created_at).toLocaleDateString()}</p>
              </div>
              <div className="flex gap-2 flex-wrap">
                <Button className="bg-blue-900" onClick={() => open("play", video)}>Watch video</Button>
                {isAdmin && <>
                  <Button variant="outline" onClick={() => open("edit", video)}>Edit</Button>
                  <Button variant="outline" onClick={() => open("delete", video)}>Remove</Button>
                </>}
              </div>
            </article>
          ))}
        </div>
      </SectionCard>

      <Dialog open={Boolean(dialog)} onOpenChange={(isOpen) => { if (!isOpen && !busy) setDialog(null); }}>
        {dialog && (
          <DialogContent className={`max-h-[95dvh] overflow-y-auto ${dialog.mode === "play" ? "max-w-4xl" : ""}`}>
            <DialogHeader>
              <DialogTitle>{dialog.mode === "upload" ? "Upload video" : dialog.mode === "play" ? selected.title : dialog.mode === "edit" ? "Edit video" : "Remove video?"}</DialogTitle>
              <DialogDescription>
                {dialog.mode === "upload" && `Family members can watch your video. Choose an MP4 up to ${catalog.max_size / 1024 ** 2} MiB. H.264 video with AAC audio works across most devices.`}
                {dialog.mode === "play" && selected.category}
                {dialog.mode === "edit" && "Update the title or category."}
                {dialog.mode === "delete" && `“${selected.title}” will be removed from the family video library.`}
              </DialogDescription>
            </DialogHeader>
            {dialog.mode === "play" && (
              <>
                <video className="w-full max-h-[70vh] rounded-lg bg-black" crossOrigin="use-credentials"
                  controls playsInline preload="metadata" src={videoUrl(selected.id, "play")} onError={() => setPlaybackError(true)} />
                {playbackError && <p role="alert">This video could not be played. Try reopening it or using another device.</p>}
              </>
            )}
            {(dialog.mode === "upload" || dialog.mode === "edit") &&
              <VideoForm video={selected} limits={catalog} onSaved={saved} onCancel={() => setDialog(null)} onBusy={setBusy} />}
            {dialog.mode === "delete" && (
              <>
                {actionError && <p role="alert" className="text-red-700">{actionError}</p>}
                <div className="flex justify-end gap-2">
                  <Button variant="outline" disabled={busy} onClick={() => setDialog(null)}>Cancel</Button>
                  <Button variant="destructive" disabled={busy} onClick={remove}>{busy ? "Removing…" : "Remove video"}</Button>
                </div>
              </>
            )}
          </DialogContent>
        )}
      </Dialog>
    </>
  );
}
