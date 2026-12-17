"""WebSocket notify helpers for Cap Timeline Editor run progress."""
from __future__ import annotations

import logging
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from .h3_timing import H3_SUFFIX

log = logging.getLogger(__name__)

EVENT_CLIP_RUNNING = "cat_te_clip_running"
EVENT_VIDEO_SAVED = "cat_te_video_saved"


def pending_videos(user_dir, project_id, *, save=None, acknowledged=()):
    path = Path(user_dir) / "cap-timeline-pending.sqlite3"
    if not save and not path.exists():
        return []
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS pending (
            id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT, clip TEXT, file TEXT,
            UNIQUE(project, clip, file))""")
        if save:
            return db.execute("INSERT OR REPLACE INTO pending(project, clip, file) VALUES (?, ?, ?)",
                              (project_id, *save)).lastrowid
        if acknowledged:
            db.executemany("DELETE FROM pending WHERE project = ? AND id = ?",
                           ((project_id, key) for key in acknowledged))
            return []
        return [dict(pending_id=key, project_id=project_id, clip_id=clip, file=file)
                for key, clip, file in db.execute("SELECT id, clip, file FROM pending WHERE project = ? ORDER BY id", (project_id,))]

# CapTimelineEditor/{project}/{YYYYMMDD-HHMMSS}_{clipId}.mp4
_SPECIFIED_VIDEO_RE = re.compile(
    r"(?:^|/)CapTimelineEditor/[^/]+/(\d{8}-\d{6})_(.+)\.mp4$",
    re.IGNORECASE,
)


def clip_id_from_output_video(path: str) -> str:
    """Extract timeline clip id from a CapTimelineEditor-specified output path."""
    s = str(path or "").strip().replace("\\", "/")
    if not s:
        return ""
    m = _SPECIFIED_VIDEO_RE.search(H3_SUFFIX.sub("", s))
    return re.sub(r"(?:__kf\d+_\d+|_kf\d+(?:_part\d+)?)$", "", str(m.group(2)).strip()) if m else ""


def notify_timeline(event: str, **data) -> None:
    """Send a custom WS event to the active ComfyUI client (best-effort)."""
    try:
        from server import PromptServer
        from comfy_execution.utils import get_executing_context

        payload = {k: v for k, v in data.items() if v is not None}
        ctx = get_executing_context()
        if ctx is not None:
            payload.setdefault("prompt_id", ctx.prompt_id)
            payload.setdefault("node_id", ctx.node_id)
        server = getattr(PromptServer, "instance", None)
        if server is None:
            return
        sid = getattr(server, "client_id", None)
        server.send_sync(event, payload, sid)
    except Exception as exc:
        log.debug("[cap_te_notify] %s failed: %s", event, exc)
