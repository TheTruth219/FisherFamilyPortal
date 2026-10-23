import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { CalendarClock, Video, FileText, HelpCircle, ListChecks, Send, Upload, Loader2, Trash2, Paperclip, Clock, Plus, AlignLeft, GripVertical, ChevronUp, ChevronDown, PlayCircle, BellRing } from "lucide-react";
import { toast } from "sonner";
import Layout, { SectionCard } from "@/components/Layout";
import { useContent, newId } from "@/context/ContentContext";
import { EText, EArea, AddItemButton, DeleteItemButton, LinkButton } from "@/components/Editable";
import { EDatePicker } from "@/components/DatePicker";
import { api, formatApiErrorDetail } from "@/lib/api";

const TIMEZONES = [
  ["America/New_York", "Eastern (New York)"],
  ["America/Chicago", "Central (Chicago)"],
  ["America/Denver", "Mountain (Denver)"],
  ["America/Phoenix", "Arizona (no DST)"],
  ["America/Los_Angeles", "Pacific (Los Angeles)"],
  ["America/Anchorage", "Alaska (Anchorage)"],
  ["Pacific/Honolulu", "Hawaii (Honolulu)"],
  ["Europe/London", "UK (London)"],
  ["UTC", "UTC"],
];

const timeLabel = (t) => {
  if (!t) return "";
  const [h, m] = t.split(":").map(Number);
  const ap = h < 12 ? "AM" : "PM";
  const hh = h % 12 === 0 ? 12 : h % 12;
  return `${hh}:${String(m).padStart(2, "0")} ${ap}`;
};

function MeetingAttachments({ mi, scope = "upcoming" }) {
  const { content, editMode, update } = useContent();
  const meeting = content.meetings[scope][mi];
  const attachments = meeting.attachments || [];
  const [uploading, setUploading] = useState(false);
  const inputRef = useRef(null);
  const basePath = `meetings.${scope}.${mi}.attachments`;
  const tid = `${scope}-meeting-${mi}`;

  const onFile = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const { data } = await api.post("/files/upload", fd, { headers: { "Content-Type": "multipart/form-data" } });
      const id = newId();
      const today = new Date().toISOString().slice(0, 10);
      update(basePath, [...attachments, { id, title: data.filename, link: data.url }]);
      update("documents", [
        ...(content.documents || []),
        { id, title: data.filename, description: `Attached to meeting: ${meeting.name || "Meeting"}`, date: today, updated: today, access: "All Members", link: data.url, category: "Meetings" },
      ]);
      toast.success("File attached & added to Documents. Remember to Save.");
    } catch (err) {
      toast.error(formatApiErrorDetail(err.response?.data?.detail) || "Upload failed");
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  const removeAttachment = (id) => {
    update(basePath, attachments.filter((a) => a.id !== id));
    update("documents", (content.documents || []).filter((d) => d.id !== id));
  };

  const renameAttachment = (id, title) => {
    update(basePath, attachments.map((a) => (a.id === id ? { ...a, title } : a)));
    update("documents", (content.documents || []).map((d) => (d.id === id ? { ...d, title } : d)));
  };

  if (attachments.length === 0 && !editMode) return null;

  return (
    <div className="mt-4">
      <div className="text-sm font-semibold uppercase tracking-wide text-slate-500 mb-2 flex items-center gap-2"><Paperclip className="w-4 h-4" /> Meeting Documents</div>
      <div className="space-y-2">
        {attachments.map((a) => (
          <div key={a.id} className="flex items-center justify-between gap-3 border border-slate-200 rounded-lg px-3 py-2" data-testid={`${tid}-attachment-${a.id}`}>
            {editMode ? (
              <div className="flex items-center gap-2 min-w-0 flex-1">
                <FileText className="w-4 h-4 flex-shrink-0 text-blue-900" />
                <input value={a.title} onChange={(e) => renameAttachment(a.id, e.target.value)} data-testid={`${tid}-attachment-name-${a.id}`} aria-label="Attachment display name" placeholder="Display name" className="editable-input flex-1 min-w-0" />
                <a href={a.link} target="_blank" rel="noreferrer" className="text-sm font-semibold text-blue-900 hover:underline flex-shrink-0">Open</a>
              </div>
            ) : (
              <a href={a.link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 text-blue-900 font-semibold hover:underline min-w-0">
                <FileText className="w-4 h-4 flex-shrink-0" /> <span className="truncate">{a.title}</span>
              </a>
            )}
            {editMode && (
              <button type="button" aria-label="Remove attachment" data-testid={`remove-${tid}-attachment-${a.id}`} onClick={() => removeAttachment(a.id)} className="text-red-700 hover:bg-red-50 rounded p-1 flex-shrink-0">
                <Trash2 className="w-4 h-4" />
              </button>
            )}
          </div>
        ))}
        {attachments.length === 0 && <p className="text-sm text-slate-500">No documents attached yet.</p>}
      </div>
      {editMode && (
        <>
          <input ref={inputRef} type="file" className="hidden" data-testid={`${tid}-attachment-input`} onChange={onFile} />
          <button type="button" data-testid={`${tid}-attachment-upload`} onClick={() => inputRef.current?.click()} disabled={uploading}
            className="mt-2 inline-flex items-center gap-2 text-blue-900 font-semibold border-2 border-dashed border-blue-400 rounded-lg px-4 py-2 min-h-[44px] hover:bg-blue-50 transition-colors disabled:opacity-60">
            {uploading ? <Loader2 className="w-5 h-5 animate-spin" /> : <Upload className="w-5 h-5" />}
            {uploading ? "Uploading…" : "Attach document"}
          </button>
        </>
      )}
    </div>
  );
}

function PastMeetingDocs({ i }) {
  const { content, editMode } = useContent();
  const pm = content.meetings.past[i] || {};
  const isReal = (v) => v && !/^#?$/.test(String(v).trim());
  const items = [];
  if (isReal(pm.minutes)) items.push({ id: "minutes", title: "Meeting minutes", link: pm.minutes });
  if (isReal(pm.documents)) items.push({ id: "documents", title: "Supporting documents", link: pm.documents });
  (pm.attachments || []).forEach((a) => items.push(a));

  return (
    <div className="mt-4">
      {items.length > 0 ? (
        <>
          <div className="flex items-center gap-2 text-sm font-bold text-slate-700 mb-2" data-testid={`past-docs-count-${i}`}>
            <Paperclip className="w-4 h-4 text-blue-900" /> {items.length} attachment{items.length > 1 ? "s" : ""}
          </div>
          <div className="flex flex-col gap-2">
            {items.map((it) => (
              <a key={it.id} href={it.link} target="_blank" rel="noreferrer" data-testid={`past-doc-${i}-${it.id}`}
                className="inline-flex items-center gap-2 text-blue-900 font-semibold hover:underline">
                <FileText className="w-4 h-4 flex-shrink-0" /> {it.title}
              </a>
            ))}
          </div>
        </>
      ) : (
        <p className="text-sm text-slate-400 flex items-center gap-2" data-testid={`past-docs-empty-${i}`}>
          <Paperclip className="w-4 h-4" /> No minutes or documents posted yet
        </p>
      )}
      {editMode && (
        <div className="mt-3 space-y-3 border-t border-slate-200 pt-3">
          <div>
            <div className="text-sm font-semibold text-slate-700 mb-1">Meeting minutes (paste a link or upload a file)</div>
            <LinkButton path={`meetings.past.${i}.minutes`} label="View Minutes" icon={ListChecks} variant="secondary" testId={`past-minutes-${i}`} />
          </div>
          {isReal(pm.documents) && (
            <div>
              <div className="text-sm font-semibold text-slate-700 mb-1">Supporting document (legacy link)</div>
              <LinkButton path={`meetings.past.${i}.documents`} label="Supporting Documents" icon={FileText} variant="secondary" testId={`past-docs-legacy-${i}`} />
            </div>
          )}
          <MeetingAttachments scope="past" mi={i} />
        </div>
      )}
    </div>
  );
}

const ROLE_OPTIONS = [["member", "Member"], ["business_member", "Business"], ["committee_member", "Committee"], ["admin", "Admin"]];

function RecordingAutoFetch() {
  const { editMode } = useContent();
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (editMode) api.get("/teams/notifications/status").then((r) => setStatus(r.data)).catch(() => {});
  }, [editMode]);
  if (!editMode) return null;
  const enable = async () => {
    setBusy(true);
    try {
      const { data } = await api.post("/teams/notifications/subscribe");
      setStatus({ active: true, expiration: data.expiration });
      toast.success("Automatic recording recaps enabled.");
    } catch (err) {
      toast.error(formatApiErrorDetail(err.response?.data?.detail) || "Could not enable automatic recaps");
    } finally { setBusy(false); }
  };
  const active = status?.active;
  const expNice = status?.expiration ? new Date(status.expiration).toLocaleString() : "";
  return (
    <div className="mb-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-indigo-50 border border-indigo-200 rounded-lg p-4" data-testid="recording-autofetch-card">
      <div className="flex items-start gap-3 min-w-0">
        <BellRing className={`w-5 h-5 mt-0.5 flex-shrink-0 ${active ? "text-indigo-700" : "text-slate-400"}`} />
        <div className="min-w-0">
          <div className="font-semibold text-slate-900">Automatic recording recaps {active && <span className="text-sm font-normal text-green-700">· On</span>}</div>
          <div className="text-sm text-slate-600">
            {active
              ? `When Teams publishes a meeting's recording, the portal adds the Watch recording link automatically.${expNice ? " Renews " + expNice + "." : ""}`
              : "Turn on to let the portal fill in recording links automatically — no need to press Fetch."}
          </div>
          {status?.last_error && <div className="text-xs text-red-600 mt-1 break-all">Last error: {status.last_error}</div>}
        </div>
      </div>
      <button type="button" data-testid="enable-recording-autofetch" onClick={enable} disabled={busy}
        className="inline-flex items-center justify-center gap-2 min-h-[44px] px-4 font-bold rounded-lg bg-indigo-700 text-white hover:bg-indigo-800 transition-colors disabled:opacity-60 flex-shrink-0">
        {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <BellRing className="w-4 h-4" />} {active ? "Renew now" : "Enable auto recaps"}
      </button>
    </div>
  );
}

const SECTION_TEMPLATES = [
  { type: "description", label: "Description", icon: AlignLeft, kind: "text" },
  { type: "recording", label: "Recording", icon: Video, kind: "link" },
  { type: "decisions", label: "Decisions Made", icon: ListChecks, kind: "text" },
];

function MeetingSections({ scope, mi }) {
  const { content, editMode, update } = useContent();
  const meeting = content.meetings[scope][mi];
  const sections = meeting.sections || [];
  const basePath = `meetings.${scope}.${mi}.sections`;
  const isReal = (v) => v && !/^#?$/.test(String(v).trim());

  const addSection = (type) => update(basePath, [...sections, { id: newId(), type, value: "" }]);
  const removeSection = (id) => update(basePath, sections.filter((s) => s.id !== id));
  const [dragId, setDragId] = useState(null);
  const moveSection = (id, dir) => {
    const i = sections.findIndex((x) => x.id === id);
    const j = i + dir;
    if (i < 0 || j < 0 || j >= sections.length) return;
    const next = [...sections];
    [next[i], next[j]] = [next[j], next[i]];
    update(basePath, next);
  };
  const reorder = (fromId, toId) => {
    if (!fromId || fromId === toId) return;
    const from = sections.findIndex((x) => x.id === fromId);
    const to = sections.findIndex((x) => x.id === toId);
    if (from < 0 || to < 0) return;
    const next = [...sections];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    update(basePath, next);
  };

  const visible = editMode ? sections : sections.filter((s) => isReal(s.value));
  if (visible.length === 0 && !editMode) return null;

  return (
    <div className="mt-3 space-y-3">
      {visible.map((s) => {
        const tmpl = SECTION_TEMPLATES.find((t) => t.type === s.type) || { label: s.type, icon: FileText, kind: "text" };
        const idx = sections.findIndex((x) => x.id === s.id);
        const valuePath = `${basePath}.${idx}.value`;
        const Icon = tmpl.icon;
        return (
          <div key={s.id} data-testid={`meeting-section-${scope}-${mi}-${s.id}`}
            onDragOver={(e) => { if (editMode && dragId) e.preventDefault(); }}
            onDrop={(e) => { e.preventDefault(); reorder(dragId, s.id); setDragId(null); }}
            className={editMode ? `rounded-lg border p-2 transition-colors ${dragId === s.id ? "opacity-60 border-blue-400 bg-blue-50" : "border-slate-200"}` : ""}>
            <div className="flex items-center justify-between gap-2 mb-1">
              <div className="text-sm font-semibold uppercase tracking-wide text-slate-500 flex items-center gap-1 min-w-0">
                {editMode && (
                  <button type="button" aria-label={`Drag to reorder ${tmpl.label}`} data-testid={`drag-section-${scope}-${mi}-${s.id}`}
                    draggable onDragStart={() => setDragId(s.id)} onDragEnd={() => setDragId(null)}
                    className="cursor-grab active:cursor-grabbing text-slate-400 hover:text-slate-600 flex-shrink-0">
                    <GripVertical className="w-4 h-4" />
                  </button>
                )}
                <Icon className="w-3.5 h-3.5 flex-shrink-0" /> <span className="truncate">{tmpl.label}</span>
              </div>
              {editMode && (
                <div className="flex items-center gap-0.5 flex-shrink-0">
                  <button type="button" aria-label={`Move ${tmpl.label} up`} data-testid={`move-up-section-${scope}-${mi}-${s.id}`}
                    onClick={() => moveSection(s.id, -1)} disabled={idx === 0}
                    className="text-slate-500 hover:bg-slate-100 rounded p-1 disabled:opacity-30 disabled:cursor-not-allowed">
                    <ChevronUp className="w-4 h-4" />
                  </button>
                  <button type="button" aria-label={`Move ${tmpl.label} down`} data-testid={`move-down-section-${scope}-${mi}-${s.id}`}
                    onClick={() => moveSection(s.id, 1)} disabled={idx === sections.length - 1}
                    className="text-slate-500 hover:bg-slate-100 rounded p-1 disabled:opacity-30 disabled:cursor-not-allowed">
                    <ChevronDown className="w-4 h-4" />
                  </button>
                  <button type="button" aria-label={`Remove ${tmpl.label} section`} data-testid={`remove-section-${scope}-${mi}-${s.id}`} onClick={() => removeSection(s.id)}
                    className="text-red-700 hover:bg-red-50 rounded p-1">
                    <Trash2 className="w-4 h-4" />
                  </button>
                </div>
              )}
            </div>
            {tmpl.kind === "link" ? (
              editMode ? (
                <input data-testid={`edit-${valuePath}`} className="editable-input" placeholder="https://… paste a Teams/Zoom/YouTube recording link"
                  value={s.value || ""} onChange={(e) => update(valuePath, e.target.value)} />
              ) : (
                <a href={s.value} target="_blank" rel="noreferrer" data-testid={`section-link-${scope}-${mi}-${s.id}`}
                  className="inline-flex items-center gap-2 text-blue-900 font-semibold hover:underline min-h-[44px]">
                  <Icon className="w-4 h-4 flex-shrink-0" /> View {tmpl.label.toLowerCase()}
                </a>
              )
            ) : (
              <EArea path={valuePath} rows={2} />
            )}
          </div>
        );
      })}
      {editMode && (
        <div className="border-t border-slate-200 pt-3">
          <div className="text-sm font-semibold text-slate-700 mb-2 flex items-center gap-1"><Plus className="w-4 h-4" /> Add section from template</div>
          <div className="flex flex-wrap gap-2">
            {SECTION_TEMPLATES.map((t) => {
              const Icon = t.icon;
              return (
                <button key={t.type} type="button" data-testid={`add-section-${scope}-${mi}-${t.type}`} onClick={() => addSection(t.type)}
                  className="inline-flex items-center gap-2 text-blue-900 font-semibold border-2 border-dashed border-blue-400 rounded-lg px-3 py-2 min-h-[44px] hover:bg-blue-50 transition-colors">
                  <Icon className="w-4 h-4" /> {t.label}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}

function TeamsScheduler({ mi }) {
  const { content, editMode, update, reload } = useContent();
  const u = content.meetings.upcoming[mi];
  const [sending, setSending] = useState(false);
  const [working, setWorking] = useState("");
  const [postChannel, setPostChannel] = useState(true);
  const [members, setMembers] = useState([]);
  useEffect(() => {
    if (editMode) api.get("/members").then((r) => setMembers(r.data || [])).catch(() => {});
  }, [editMode]);
  const path = (k) => `meetings.upcoming.${mi}.${k}`;
  const toggleRole = (val) => {
    const cur = u.inviteRoles || [];
    update(path("inviteRoles"), cur.includes(val) ? cur.filter((x) => x !== val) : [...cur, val]);
  };
  const toggleMember = (id) => {
    const cur = u.inviteMemberIds || [];
    update(path("inviteMemberIds"), cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]);
  };
  const hasEvent = !!u.graphEventId;

  const meetingBody = () => ({
    name: u.name || "Family Meeting",
    meetingDate: u.meetingDate || "",
    startTime: u.startTime || "",
    endTime: u.endTime || "",
    timezone: u.timezone || "America/Chicago",
    purpose: u.purpose || "",
    agenda: u.agenda || "",
    attachments: (u.attachments || []).map((a) => ({ title: a.title || "", link: a.link || "" })),
    inviteScope: u.inviteScope || "all",
    inviteRoles: u.inviteRoles || [],
    inviteMemberIds: u.inviteMemberIds || [],
    includeListEmail: u.includeListEmail !== false,
  });

  // Persist current in-memory content (incl. admin's unsaved date/time edits) plus the graph fields, then refresh.
  const persist = async (fields) => {
    const next = {
      ...content,
      meetings: {
        ...content.meetings,
        upcoming: content.meetings.upcoming.map((mm, idx) => (idx === mi ? { ...mm, ...fields } : mm)),
      },
    };
    await api.put("/content", { content: next });
    await reload();
  };

  const createMeeting = async () => {
    if (!u.meetingDate || !u.startTime || !u.endTime) { toast.error("Set the date, start time and end time first."); return; }
    setWorking("create");
    try {
      const { data } = await api.post("/teams/meetings", { ...meetingBody(), postToChannel: postChannel });
      await persist({ graphEventId: data.graphEventId, teamsLink: data.joinUrl || u.teamsLink || "", graphWebLink: data.webLink || "" });
      if (data.channel_posted) {
        toast.success(`Created & posted to ${data.channel_name || "General"} — invited ${data.attendeeCount} attendee(s).`);
      } else if (postChannel) {
        toast.success(`Teams meeting created — invited ${data.attendeeCount} attendee(s).`);
        toast.message("Not posted to the General channel yet", { description: "Install the Fisher Family Portal Teams app to enable channel posting." });
      } else {
        toast.success(`Teams meeting created — invited ${data.attendeeCount} attendee(s).`);
      }
    } catch (err) {
      toast.error(formatApiErrorDetail(err.response?.data?.detail) || "Could not create Teams meeting");
    } finally { setWorking(""); }
  };

  const updateMeeting = async () => {
    if (!u.meetingDate || !u.startTime || !u.endTime) { toast.error("Set the date, start time and end time first."); return; }
    setWorking("update");
    try {
      const { data } = await api.patch(`/teams/meetings/${encodeURIComponent(u.graphEventId)}`, meetingBody());
      await persist({ teamsLink: data.joinUrl || u.teamsLink || "", graphWebLink: data.webLink || u.graphWebLink || "" });
      toast.success(`Teams meeting updated — ${data.attendeeCount} attendee(s) notified.`);
    } catch (err) {
      toast.error(formatApiErrorDetail(err.response?.data?.detail) || "Could not update Teams meeting");
    } finally { setWorking(""); }
  };

  const cancelMeeting = async () => {
    setWorking("cancel");
    try {
      await api.post(`/teams/meetings/${encodeURIComponent(u.graphEventId)}/cancel`);
      await persist({ graphEventId: "", teamsLink: "", graphWebLink: "" });
      toast.success("Teams meeting cancelled — attendees notified.");
    } catch (err) {
      toast.error(formatApiErrorDetail(err.response?.data?.detail) || "Could not cancel Teams meeting");
    } finally { setWorking(""); }
  };

  const fetchRecording = async () => {
    setWorking("recording");
    try {
      const { data } = await api.post(`/teams/meetings/${encodeURIComponent(u.graphEventId)}/recording`);
      await persist({ recordingUrl: data.url || "", recordingScope: data.scope || "" });
      if (data.scope === "organization") {
        toast.success("Recording link added.");
        toast.message("Note: this link only opens for people signed in to your Microsoft organization.", { description: "Enable anonymous link sharing in SharePoint for a fully public link." });
      } else {
        toast.success("Recording link added — anyone with the link can watch.");
      }
    } catch (err) {
      const status = err.response?.status;
      const msg = formatApiErrorDetail(err.response?.data?.detail);
      if (status === 409) toast.message("Recording not ready yet", { description: msg });
      else toast.error(msg || "Could not fetch the recording");
    } finally { setWorking(""); }
  };

  const sendInvite = async () => {
    if (!u.teamsLink || !/^https?:\/\//i.test(u.teamsLink.trim())) { toast.error("Add a valid Microsoft Teams join link first."); return; }
    if (!u.meetingDate || !u.startTime || !u.endTime) { toast.error("Set the date, start time and end time first."); return; }
    setSending(true);
    try {
      const { data } = await api.post("/meetings/invite", {
        name: u.name || "Family Meeting", meetingDate: u.meetingDate, startTime: u.startTime, endTime: u.endTime,
        timezone: u.timezone || "America/Chicago", teamsLink: u.teamsLink.trim(), purpose: u.purpose || "", agenda: u.agenda || "",
      });
      toast.success(`Calendar invite sent to ${data.sent_to}`);
    } catch (err) {
      toast.error(formatApiErrorDetail(err.response?.data?.detail) || "Could not send invite");
    } finally {
      setSending(false);
    }
  };

  if (!editMode) return null;
  const busy = !!working;
  return (
    <div className="mt-4 bg-indigo-50 border border-indigo-200 rounded-lg p-4" data-testid={`teams-scheduler-${mi}`}>
      <div className="text-sm font-semibold uppercase tracking-wide text-indigo-900 mb-3 flex items-center gap-2"><Video className="w-4 h-4" /> Microsoft Teams meeting</div>

      <div className="grid sm:grid-cols-2 gap-4">
        <div>
          <label className="block text-sm font-semibold text-slate-700 mb-1">Date</label>
          <EDatePicker path={`meetings.upcoming.${mi}.meetingDate`} testId={`meeting-date-${mi}`} />
        </div>
        <div>
          <label className="block text-sm font-semibold text-slate-700 mb-1">Time zone</label>
          <select data-testid={`meeting-timezone-${mi}`} className="editable-input" value={u.timezone || "America/Chicago"} onChange={(e) => update(`meetings.upcoming.${mi}.timezone`, e.target.value)}>
            {TIMEZONES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </div>
        <div>
          <label className="block text-sm font-semibold text-slate-700 mb-1">Start time</label>
          <input type="time" data-testid={`meeting-start-${mi}`} className="editable-input" value={u.startTime || ""} onChange={(e) => update(`meetings.upcoming.${mi}.startTime`, e.target.value)} />
        </div>
        <div>
          <label className="block text-sm font-semibold text-slate-700 mb-1">End time</label>
          <input type="time" data-testid={`meeting-end-${mi}`} className="editable-input" value={u.endTime || ""} onChange={(e) => update(`meetings.upcoming.${mi}.endTime`, e.target.value)} />
        </div>
      </div>

      <div className="mt-4 border-t border-indigo-200 pt-3">
        <div className="text-sm font-semibold text-slate-700 mb-2">Who gets invited</div>
        <select data-testid={`invite-scope-${mi}`} className="editable-input" value={u.inviteScope || "all"} onChange={(e) => update(path("inviteScope"), e.target.value)}>
          <option value="all">All active members</option>
          <option value="roles">By role</option>
          <option value="members">Specific people</option>
        </select>
        {u.inviteScope === "roles" && (
          <div className="flex flex-wrap gap-3 mt-2">
            {ROLE_OPTIONS.map(([val, label]) => (
              <label key={val} data-testid={`invite-role-${val}-${mi}`} className="flex items-center gap-1 text-sm text-slate-700">
                <input type="checkbox" className="w-4 h-4 accent-indigo-700" checked={(u.inviteRoles || []).includes(val)} onChange={() => toggleRole(val)} /> {label}
              </label>
            ))}
          </div>
        )}
        {u.inviteScope === "members" && (
          <div className="mt-2 max-h-44 overflow-auto border border-slate-200 rounded-lg p-2 space-y-1 bg-white">
            {members.length === 0 ? <p className="text-sm text-slate-500">Loading members…</p> : members.map((m) => (
              <label key={m.id} data-testid={`invite-member-${m.id}-${mi}`} className="flex items-center gap-2 text-sm text-slate-700">
                <input type="checkbox" className="w-4 h-4 accent-indigo-700" checked={(u.inviteMemberIds || []).includes(m.id)} onChange={() => toggleMember(m.id)} />
                {(m.first_name || "") + " " + (m.last_name || "")} <span className="text-slate-400">({m.email})</span>
              </label>
            ))}
          </div>
        )}
        <label data-testid={`invite-list-email-${mi}`} className="flex items-center gap-2 mt-2 text-sm text-slate-700">
          <input type="checkbox" className="w-4 h-4 accent-indigo-700" checked={u.includeListEmail !== false} onChange={(e) => update(path("includeListEmail"), e.target.checked)} /> Include the family distribution-list email
        </label>
      </div>

      {hasEvent ? (
        <div className="mt-4 bg-white border border-green-300 rounded-lg p-3" data-testid={`teams-created-${mi}`}>
          <div className="flex items-center gap-2 text-green-800 font-semibold text-sm mb-1"><Video className="w-4 h-4" /> Teams meeting is live on the family calendar</div>
          {u.teamsLink ? (
            <a href={u.teamsLink} target="_blank" rel="noreferrer" data-testid={`teams-join-link-${mi}`} className="text-blue-900 font-semibold underline break-all text-sm">{u.teamsLink}</a>
          ) : null}
          <div className="flex flex-wrap gap-2 mt-3">
            <button type="button" data-testid={`update-teams-meeting-${mi}`} onClick={updateMeeting} disabled={busy}
              className="inline-flex items-center justify-center gap-2 min-h-[44px] px-4 font-bold rounded-lg bg-indigo-700 text-white hover:bg-indigo-800 transition-colors disabled:opacity-60">
              {working === "update" ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />} Update Teams meeting
            </button>
            <button type="button" data-testid={`fetch-recording-${mi}`} onClick={fetchRecording} disabled={busy}
              className="inline-flex items-center justify-center gap-2 min-h-[44px] px-4 font-bold rounded-lg bg-white border-2 border-indigo-300 text-indigo-800 hover:bg-indigo-100 transition-colors disabled:opacity-60">
              {working === "recording" ? <Loader2 className="w-4 h-4 animate-spin" /> : <Video className="w-4 h-4" />} {u.recordingUrl ? "Refresh recording link" : "Fetch recording link"}
            </button>
            <button type="button" data-testid={`cancel-teams-meeting-${mi}`} onClick={cancelMeeting} disabled={busy}
              className="inline-flex items-center justify-center gap-2 min-h-[44px] px-4 font-bold rounded-lg bg-red-700 text-white hover:bg-red-800 transition-colors disabled:opacity-60">
              {working === "cancel" ? <Loader2 className="w-4 h-4 animate-spin" /> : <Trash2 className="w-4 h-4" />} Cancel Teams meeting
            </button>
          </div>
          {u.recordingUrl && (
            <div className="mt-3 flex items-center gap-2 text-sm">
              <PlayCircle className="w-4 h-4 text-indigo-700 flex-shrink-0" />
              <a href={u.recordingUrl} target="_blank" rel="noreferrer" data-testid={`recording-link-edit-${mi}`} className="text-blue-900 font-semibold underline break-all">Recording recap link {u.recordingScope === "organization" ? "(organization sign-in required)" : "(public)"}</a>
            </div>
          )}
        </div>
      ) : (
        <div className="mt-4">
          <label className="flex items-center gap-2 mb-3 text-sm text-slate-700" data-testid={`post-channel-toggle-${mi}`}>
            <input type="checkbox" checked={postChannel} onChange={(e) => setPostChannel(e.target.checked)} className="w-4 h-4 accent-indigo-700" />
            Also post to the <b>General</b> channel in Fisher Family Organization
          </label>
          <button type="button" data-testid={`create-teams-meeting-${mi}`} onClick={createMeeting} disabled={busy}
            className="inline-flex items-center justify-center gap-2 min-h-[52px] px-6 font-bold rounded-lg bg-indigo-700 text-white hover:bg-indigo-800 transition-colors disabled:opacity-60">
            {working === "create" ? <Loader2 className="w-5 h-5 animate-spin" /> : <Video className="w-5 h-5" />} {working === "create" ? "Creating…" : "Create Teams meeting"}
          </button>
        </div>
      )}
      <p className="text-sm text-slate-600 mt-2">Creates the real Teams meeting on the family calendar and invites the distribution list plus all active members. Editing here updates the invite; cancelling notifies attendees.</p>

      <div className="mt-4 border-t border-indigo-200 pt-3">
        <label className="block text-sm font-semibold text-slate-700 mb-1">Teams join link (manual override)</label>
        <input data-testid={`meeting-teams-link-${mi}`} className="editable-input" placeholder="https://teams.microsoft.com/l/meetup-join/…"
          value={u.teamsLink || ""} onChange={(e) => update(`meetings.upcoming.${mi}.teamsLink`, e.target.value)} />
        <button type="button" data-testid={`send-teams-invite-${mi}`} onClick={sendInvite} disabled={sending}
          className="mt-3 inline-flex items-center justify-center gap-2 min-h-[44px] px-4 font-semibold rounded-lg bg-white border-2 border-indigo-300 text-indigo-800 hover:bg-indigo-100 transition-colors disabled:opacity-60">
          {sending ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />} {sending ? "Sending…" : "Email .ics invite"}
        </button>
        <p className="text-sm text-slate-600 mt-2">Optional: emails a calendar (.ics) invite with a Join button using the link above.</p>
      </div>
    </div>
  );
}

export default function Meetings() {
  const { content, editMode, addItem, removeItem } = useContent();
  if (!content) return null;
  const m = content.meetings || { upcoming: [], past: [] };

  return (
    <Layout title="Meetings" subtitle="Upcoming and past family meetings, agendas, and minutes." testId="meetings-page">
      <SectionCard title="Upcoming Meetings" testId="upcoming-meetings-section">
        <RecordingAutoFetch />
        <div className="space-y-4">
          {(m.upcoming || []).map((u, i) => {
            const joinLink = u.teamsLink || (u.location && u.location !== "#" ? u.location : "");
            const timeDisplay = u.startTime ? `${timeLabel(u.startTime)}${u.endTime ? `–${timeLabel(u.endTime)}` : ""}${u.timezone ? ` (${u.timezone.split("/").pop().replace("_", " ")})` : ""}` : (u.time || "—");
            return (
              <div key={u.id} className="border-2 border-slate-200 rounded-xl p-5" data-testid={`upcoming-meeting-${i}`}>
                <div className="flex items-start justify-between gap-3 mb-3">
                  <EText path={`meetings.upcoming.${i}.name`} className="text-xl font-bold text-slate-900" />
                  <DeleteItemButton testId={`delete-upcoming-${i}`} onClick={() => removeItem("meetings.upcoming", i)} />
                </div>
                <div className="grid sm:grid-cols-2 gap-4">
                  <div><div className="text-sm font-semibold uppercase tracking-wide text-slate-500 mb-1">Date</div><EDatePicker path={`meetings.upcoming.${i}.meetingDate`} testId={`meeting-date-view-${i}`} /></div>
                  <div><div className="text-sm font-semibold uppercase tracking-wide text-slate-500 mb-1 flex items-center gap-1"><Clock className="w-3.5 h-3.5" /> Time &amp; Zone</div><span className="text-lg text-slate-900" data-testid={`meeting-time-${i}`}>{timeDisplay}</span></div>
                  <div><div className="text-sm font-semibold uppercase tracking-wide text-slate-500 mb-1">Who Should Attend</div><EText path={`meetings.upcoming.${i}.attendees`} /></div>
                  <div><div className="text-sm font-semibold uppercase tracking-wide text-slate-500 mb-1">RSVP Deadline</div><EText path={`meetings.upcoming.${i}.rsvpDeadline`} /></div>
                </div>

                <TeamsScheduler mi={i} />

                <div className="mt-3">
                  <div className="text-sm font-semibold uppercase tracking-wide text-slate-500 mb-1">Purpose</div>
                  <EText path={`meetings.upcoming.${i}.purpose`} />
                </div>
                <div className="mt-3">
                  <div className="text-sm font-semibold uppercase tracking-wide text-slate-500 mb-1">Agenda</div>
                  <EArea path={`meetings.upcoming.${i}.agenda`} rows={2} />
                </div>

                <MeetingSections scope="upcoming" mi={i} />

                <MeetingAttachments mi={i} scope="upcoming" />

                <div className="mt-4 flex flex-col sm:flex-row gap-3 flex-wrap">
                  {joinLink && (
                    <a href={joinLink} target="_blank" rel="noreferrer" data-testid={`join-meeting-${i}`}
                      className="w-full sm:w-auto min-h-[56px] px-6 text-lg font-bold rounded-lg inline-flex items-center justify-center gap-2 bg-indigo-700 text-white hover:bg-indigo-800 transition-colors">
                      <Video className="w-5 h-5" /> Join Microsoft Teams meeting
                    </a>
                  )}
                  {u.recordingUrl && (
                    <a href={u.recordingUrl} target="_blank" rel="noreferrer" data-testid={`watch-recording-${i}`}
                      className="w-full sm:w-auto min-h-[56px] px-6 text-lg font-bold rounded-lg inline-flex items-center justify-center gap-2 bg-white text-indigo-800 border-2 border-indigo-700 hover:bg-indigo-50 transition-colors">
                      <PlayCircle className="w-5 h-5" /> Watch recording
                    </a>
                  )}
                  <Link to="/contact" data-testid={`upcoming-question-${i}`} className="w-full sm:w-auto min-h-[56px] px-6 text-lg font-bold rounded-lg inline-flex items-center justify-center gap-2 bg-white text-blue-900 border-2 border-blue-900 hover:bg-slate-50 transition-colors">
                    <HelpCircle className="w-5 h-5" /> Submit a Question
                  </Link>
                </div>
              </div>
            );
          })}
        </div>
        <div className="mt-4">
          <AddItemButton
            testId="add-upcoming-btn"
            label="Add Upcoming Meeting"
            onClick={() => addItem("meetings.upcoming", { id: newId(), name: "New Meeting", meetingDate: "", startTime: "", endTime: "", timezone: "America/Chicago", teamsLink: "", attendees: "", purpose: "", agenda: "", attachments: [], sections: [], rsvpDeadline: "" })}
          />
        </div>
      </SectionCard>

      <SectionCard title="Past Meetings" testId="past-meetings-section">
        <div className="space-y-4">
          {(m.past || []).map((pm, i) => (
            <div key={pm.id} className="border border-slate-200 rounded-xl p-5" data-testid={`past-meeting-${i}`}>
              <div className="flex items-start justify-between gap-3 mb-3">
                <div>
                  <EText path={`meetings.past.${i}.name`} className="text-xl font-bold text-slate-900" />
                  <div className="text-base text-slate-600"><EText path={`meetings.past.${i}.date`} className="text-base text-slate-600" /></div>
                </div>
                <DeleteItemButton testId={`delete-past-${i}`} onClick={() => removeItem("meetings.past", i)} />
              </div>
              {pm.recordingUrl && (
                <a href={pm.recordingUrl} target="_blank" rel="noreferrer" data-testid={`past-watch-recording-${i}`}
                  className="mb-4 min-h-[48px] px-5 text-base font-bold rounded-lg inline-flex items-center gap-2 bg-indigo-700 text-white hover:bg-indigo-800 transition-colors">
                  <PlayCircle className="w-5 h-5" /> Watch recording
                </a>
              )}
              <div className="grid sm:grid-cols-2 gap-4">
                <div><div className="text-sm font-semibold uppercase tracking-wide text-slate-500 mb-1">Decisions Made</div><EArea path={`meetings.past.${i}.decisions`} rows={2} /></div>
                <div><div className="text-sm font-semibold uppercase tracking-wide text-slate-500 mb-1">Action Items</div><EArea path={`meetings.past.${i}.actionItems`} rows={2} /></div>
              </div>
              <MeetingSections scope="past" mi={i} />
              <PastMeetingDocs i={i} />
            </div>
          ))}
        </div>
        <div className="mt-4">
          <AddItemButton
            testId="add-past-btn"
            label="Add Past Meeting"
            onClick={() => addItem("meetings.past", { id: newId(), date: "To be added", name: "Previous Meeting", minutes: "", decisions: "", actionItems: "", documents: "", attachments: [], sections: [] })}
          />
        </div>
      </SectionCard>

      <div className="flex flex-col sm:flex-row gap-3">
        <Link to="/contact" data-testid="meetings-question-btn" className="w-full sm:w-auto min-h-[56px] px-6 text-lg font-bold rounded-lg inline-flex items-center justify-center gap-2 bg-white text-blue-900 border-2 border-blue-900 hover:bg-slate-50 transition-colors">
          <CalendarClock className="w-5 h-5" /> Submit a Question
        </Link>
      </div>
    </Layout>
  );
}
