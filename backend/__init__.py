# Copyright (c) 2026 capricorncd
# SPDX-License-Identifier: Apache-2.0
# See ../LICENSE for the full license text.

import asyncio
import base64
import filecmp
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from urllib.parse import quote

from aiohttp import web
import folder_paths
from .local_filters import catalog as local_filter_catalog, import_filters as import_local_filters

from .cap_reveal_file import reveal_file
from .cap_training_dataset import CAP_TrainingDataset, register_training_dataset_routes
from .cap_reference_project import register_reference_project_routes
from .cap_launcher_project import register_launcher_project_routes, save_project_directory
from .cap_h3_draft_files import register_h3_draft_file_routes
from .cap_image_crop import crop_image_file
from .cap_i18n import resolve_lang, t
from .cap_video_metadata import read_video_generation
from .cap_te_notify import pending_videos
from .cap_local_audio import register_local_audio_routes, prepare_clip_mix
from .cap_timeline_project_io import save_project_export, parse_storyboard_document, read_storyboard_from_zip
from .cap_load_image_metadata import (
    NODE_CLASS_MAPPINGS as _CLM_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CLM_NAMES,
    read_asset_metadata,
    register_metadata_routes,
)
from .prompt_input_rich import CAP_RichPromptInput
from .cap_bernini_s2v import CAP_BerniniS2VConditioning
from .cap_data_json_parser import (
    NODE_CLASS_MAPPINGS as _CDP_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CDP_NAMES,
)
from .cap_seq_to_video import (
    NODE_CLASS_MAPPINGS as _STV_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _STV_NAMES,
    link_bernini_clip_json,
)
from .cap_compose_clip_videos import (
    trim_video_file,
    NODE_CLASS_MAPPINGS as _CCV_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CCV_NAMES,
)
from .cap_timeline_editor import (
    NODE_CLASS_MAPPINGS as _CTE_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CTE_NAMES,
)
from .cap_save_images import (
    NODE_CLASS_MAPPINGS as _CSI_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CSI_NAMES,
    register_save_image_routes,
)
from .cap_image_batch import (
    NODE_CLASS_MAPPINGS as _CIB_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CIB_NAMES,
)
from .cap_load_images_from_dir import (
    NODE_CLASS_MAPPINGS as _CLD_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CLD_NAMES,
)
from .cap_clear_directory import (
    NODE_CLASS_MAPPINGS as _CCD_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CCD_NAMES,
    _win_send_to_recycle_bin,
)
from .cap_windows_shutdown import (
    NODE_CLASS_MAPPINGS as _CWS_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CWS_NAMES,
)
from .cap_size_settings import (
    NODE_CLASS_MAPPINGS as _CSS_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CSS_NAMES,
)
from .cap_format_json import (
    NODE_CLASS_MAPPINGS as _CFJ_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CFJ_NAMES,
)
from .cap_show_anything import CAP_ShowAnything
from .cap_prompt_group import (
    NODE_CLASS_MAPPINGS as _CPG_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CPG_NAMES,
)
from .cap_minimax_h3 import (
    NODE_CLASS_MAPPINGS as _CMH_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CMH_NAMES,
)
from .cap_timeline_preview import (
    NODE_CLASS_MAPPINGS as _CTP_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CTP_NAMES,
)
from .cap_model_preview import (
    NODE_CLASS_MAPPINGS as _MPO_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _MPO_NAMES,
)
from .cap_h3_timeline_sequence import (
    NODE_CLASS_MAPPINGS as _HTS_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _HTS_NAMES,
)
from .cap_h3_fast_audio_refine import (
    NODE_CLASS_MAPPINGS as _H3FAR_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _H3FAR_NAMES,
)
from .h3_reference_windows import CAP_H3OverlapWindowConfig
from .cap_h3_video_generator import (
    NODE_CLASS_MAPPINGS as _H3VG_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _H3VG_NAMES,
)
from .cap_h3_interpolation import (
    NODE_CLASS_MAPPINGS as _H3FI_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _H3FI_NAMES,
)
from .h3_sampling import NODE_CLASS_MAPPINGS as _H3S_CLASS, NODE_DISPLAY_NAME_MAPPINGS as _H3S_NAMES
from .cap_h3_audio_refine import (
    NODE_CLASS_MAPPINGS as _H3AR_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _H3AR_NAMES,
)
from .cap_h3_face_refine import (
    NODE_CLASS_MAPPINGS as _H3FR_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _H3FR_NAMES,
)
from .cap_clip_prompt_vl import (
    NODE_CLASS_MAPPINGS as _CVP_CLASS,
    NODE_DISPLAY_NAME_MAPPINGS as _CVP_NAMES,
    clear_clip_prompt_vl,
)
from .cap_join_strings import CAP_JoinStrings
from .cap_h3_prompt_generator import NODE_CLASS_MAPPINGS as _H3PG_CLASS, NODE_DISPLAY_NAME_MAPPINGS as _H3PG_NAMES
from .timecode import (
    AUDIO_EXTENSIONS,
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    list_audio_files_ordered,
    list_keyframe_files_ordered,
    list_timeline_uploaded_files,
    list_video_files_ordered,
    resolve_assets_dir,
)


NODE_CLASS_MAPPINGS = {
    "CAP_TrainingDataset": CAP_TrainingDataset,
    **_CLM_CLASS,
    "CAP_RichPromptInput": CAP_RichPromptInput,
    "CAP_BerniniS2VConditioning": CAP_BerniniS2VConditioning,
    **_CDP_CLASS,
    **_STV_CLASS,
    **_CCV_CLASS,
    **_CTE_CLASS,
    **_CSI_CLASS,
    **_CIB_CLASS,
    **_CLD_CLASS,
    **_CCD_CLASS,
    **_CWS_CLASS,
    **_CSS_CLASS,
    **_CFJ_CLASS,
    "CAP_ShowAnything": CAP_ShowAnything,
    **_CPG_CLASS,
    **_CMH_CLASS,
    **_CTP_CLASS,
    **_MPO_CLASS,
    **_HTS_CLASS,
    **_H3FAR_CLASS,
    **_H3VG_CLASS,
    "CAP_H3OverlapWindowConfig": CAP_H3OverlapWindowConfig,
    **_H3FR_CLASS,
    **_H3AR_CLASS,
    **_H3FI_CLASS,
    **_H3S_CLASS,
    **_CVP_CLASS,
    **_H3PG_CLASS,
    "CAP_JoinStrings": CAP_JoinStrings,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "CAP_TrainingDataset": "Training Dataset Timeline",
    **_CLM_NAMES,
    "CAP_RichPromptInput": "Rich Prompt Input",
    "CAP_BerniniS2VConditioning": "Cap Bernini S2V Conditioning",
    **_CDP_NAMES,
    **_STV_NAMES,
    **_CCV_NAMES,
    **_CTE_NAMES,
    **_CSI_NAMES,
    **_CIB_NAMES,
    **_CLD_NAMES,
    **_CCD_NAMES,
    **_CWS_NAMES,
    **_CSS_NAMES,
    **_CFJ_NAMES,
    "CAP_ShowAnything": "Show Anything",
    **_CPG_NAMES,
    **_CMH_NAMES,
    **_CTP_NAMES,
    **_MPO_NAMES,
    **_HTS_NAMES,
    **_H3FAR_NAMES,
    **_H3VG_NAMES,
    "CAP_H3OverlapWindowConfig": "H3 Overlap Window Config",
    **_H3FR_NAMES,
    **_H3AR_NAMES,
    **_H3FI_NAMES,
    **_H3S_NAMES,
    **_CVP_NAMES,
    **_H3PG_NAMES,
    "CAP_JoinStrings": "Join Strings",
}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]


def _soft_patch_h3_motion_context_load_latent():
    """Make stock H3 Motion Context Load Latent soft-fail when files are missing.

    Existing graphs keep MiniMaxH3MotionContextLoadLatent wired; without a prior
    Save Latent the node raises FileNotFoundError and aborts the run. Cap
    MiniMaxH3 already treats an empty context_latent as 'no pin' / video fallback,
    so returning {samples: None} is safe and removes the need for If false-branches.
    """
    try:
        from nodes import NODE_CLASS_MAPPINGS as _ncm
    except Exception:
        return
    cls = _ncm.get("MiniMaxH3MotionContextLoadLatent")
    if cls is None or getattr(cls, "_cap_soft_load_patched", False):
        return
    _orig = cls.load

    def load(self, latent_path, clip_index=0):
        try:
            return _orig(self, latent_path, clip_index)
        except (FileNotFoundError, OSError, ValueError) as exc:
            logging.info(
                "[CapricorncdTools] H3 Motion Context Load Latent soft-skip: %s",
                exc,
            )
            return ({"samples": None},)

    cls.load = load
    cls._cap_soft_load_patched = True
    logging.info(
        "[CapricorncdTools] Patched MiniMaxH3MotionContextLoadLatent for soft-skip "
        "when latent files are missing."
    )


def _safe_join(base: str, rel: str) -> str | None:
    """Resolve `rel` under `base`, allowing subfolders but rejecting anything
    (via `..`, an absolute path, or a symlink) that would escape `base`."""
    rel = (rel or "").strip().replace("\\", "/")
    if not rel or rel.startswith("/") or ".." in rel.split("/"):
        return None
    base_real = os.path.realpath(base)
    candidate_real = os.path.realpath(os.path.join(base_real, rel))
    if candidate_real != base_real and not candidate_real.startswith(base_real + os.sep):
        return None
    return candidate_real


def _workflow_file(user_manager, request, workflow_path):
    """Restrict workflow actions to the requesting user's saved workflows."""
    relative = str(workflow_path or "").replace("\\", "/").removeprefix("workflows/")
    if not relative.lower().endswith(".json") or ":" in relative or "\x00" in relative:
        return None
    root = user_manager.get_request_user_filepath(request, "workflows", create_dir=False)
    return _safe_join(root, relative) if root else None


def _register_routes():
    try:
        from server import PromptServer
        server = getattr(PromptServer, "instance", None)
        routes = server.routes
    except Exception:
        logging.warning("[CapricorncdTools] PromptServer not available; API routes skipped.")
        return

    _soft_patch_h3_motion_context_load_latent()

    register_metadata_routes(routes)
    register_save_image_routes(routes)
    register_training_dataset_routes(routes, folder_paths.get_input_directory(), folder_paths.get_output_directory())
    register_local_audio_routes(routes)
    register_reference_project_routes(routes)
    bind_launcher_project = register_launcher_project_routes(routes)
    register_h3_draft_file_routes(routes)

    # Keep immutable recent steps; a video's range requests must read the same bytes.
    # At most 8 previews, each capped at 8 MiB and 3 steps, expiring after 120 seconds.
    preview_images = {}

    @routes.post("/audio_keyframe_timeline/preview_image/{prompt_id}")
    async def api_put_preview_image(request: web.Request) -> web.Response:
        try:
            prompt_id = str(uuid.UUID(request.match_info["prompt_id"]))
        except ValueError:
            raise web.HTTPBadRequest(text="Invalid preview id.")
        if request.content_type not in ("image/jpeg", "image/webp", "video/mp4"):
            raise web.HTTPUnsupportedMediaType()
        try:
            sequence = int(request.query.get("frame", "0"))
        except ValueError:
            raise web.HTTPBadRequest(text="Invalid frame number.")
        data = bytearray()
        async for chunk in request.content.iter_chunked(65536):
            data.extend(chunk)
            if len(data) > 8 * 1024 * 1024:
                raise web.HTTPRequestEntityTooLarge(max_size=8 * 1024 * 1024, actual_size=len(data))
        if not data:
            raise web.HTTPBadRequest(text="Empty preview image.")
        now = time.monotonic()
        for key, (_, expires) in list(preview_images.items()):
            if expires <= now:
                del preview_images[key]
        if prompt_id not in preview_images and len(preview_images) >= 8:
            del preview_images[next(iter(preview_images))]
        frames, _ = preview_images.get(prompt_id, ({}, 0))
        if sequence not in frames:
            frames[sequence] = (bytes(data), request.content_type)
        while len(frames) > 3 or sum(len(item[0]) for item in frames.values()) > 8 * 1024 * 1024:
            del frames[min(frames)]
        preview_images[prompt_id] = (frames, now + 120)
        return web.Response(status=204)

    @routes.get("/audio_keyframe_timeline/preview_image/{prompt_id}")
    async def api_get_preview_image(request: web.Request) -> web.Response:
        key = request.match_info["prompt_id"]
        frame = preview_images.get(key)
        if frame is None:
            raise web.HTTPNotFound()
        frames, expires = frame
        if expires <= time.monotonic():
            del preview_images[key]
            raise web.HTTPNotFound()
        try:
            sequence = int(request.query.get("frame", str(max(frames))))
        except ValueError:
            raise web.HTTPBadRequest(text="Invalid frame number.")
        if sequence not in frames:
            raise web.HTTPNotFound(text="Preview step expired.")
        data, mime = frames[sequence]
        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Accept-Ranges": "bytes"}
        if "Range" not in request.headers:
            return web.Response(body=data, content_type=mime, headers=headers)
        size = len(data)
        try:
            byte_range = request.http_range
        except ValueError:
            return web.Response(status=416, headers={"Content-Range": f"bytes */{size}"})
        start = byte_range.start or 0
        if start < 0:
            start = max(0, size + start)
        stop = min(byte_range.stop if byte_range.stop is not None else size, size)
        if start >= stop:
            return web.Response(status=416, headers={"Content-Range": f"bytes */{size}"})
        headers["Content-Range"] = f"bytes {start}-{stop - 1}/{size}"
        return web.Response(body=data[start:stop], status=206, content_type=mime, headers=headers)

    @routes.delete("/audio_keyframe_timeline/preview_image/{prompt_id}")
    async def api_delete_preview_image(request: web.Request) -> web.Response:
        preview_images.pop(request.match_info["prompt_id"], None)
        return web.Response(status=204)

    @routes.get("/audio_keyframe_timeline/preview_video/{prompt_id}")
    async def api_preview_video(request: web.Request) -> web.Response:
        prompt_id = request.match_info["prompt_id"]
        # The executed event precedes the queue's history update.
        for attempt in range(5):
            history = server.prompt_queue.get_history(prompt_id=prompt_id)
            if prompt_id in history or attempt == 4:
                break
            await asyncio.sleep(0.25)
        clip_id = request.query.get("clip_id", "")
        for output in history.get(prompt_id, {}).get("outputs", {}).values():
            for preview in output.get("cap_timeline_preview", []):
                if preview.get("mime") != "video/mp4" or str(preview.get("clip_id", "")) != clip_id:
                    continue
                data = base64.b64decode(preview["video"])
                size = len(data)
                headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-store"}
                if "Range" not in request.headers:
                    return web.Response(body=data, content_type="video/mp4", headers=headers)
                try:
                    byte_range = request.http_range
                except ValueError:
                    return web.Response(status=416, headers={"Content-Range": f"bytes */{size}"})
                start = byte_range.start or 0
                if start < 0:
                    start = max(0, size + start)
                stop = min(byte_range.stop if byte_range.stop is not None else size, size)
                if start >= stop:
                    return web.Response(status=416, headers={"Content-Range": f"bytes */{size}"})
                headers["Content-Range"] = f"bytes {start}-{stop - 1}/{size}"
                return web.Response(body=data[start:stop], status=206, content_type="video/mp4", headers=headers)
        raise web.HTTPNotFound(text="Timeline preview is no longer in execution history. Generate it again.")

    @routes.get("/audio_keyframe_timeline/uploaded")
    async def api_list_uploaded(request: web.Request) -> web.Response:
        kind = request.rel_url.query.get("kind", "image")
        files = list_timeline_uploaded_files(kind)
        return web.json_response({"files": files, "count": len(files)})

    @routes.get("/audio_keyframe_timeline/keyframes")
    async def api_list_keyframes(request: web.Request) -> web.Response:
        directory = request.rel_url.query.get("dir", "")
        resolved = resolve_assets_dir(directory)
        files = list_keyframe_files_ordered(directory)
        return web.json_response({"files": files, "resolved_dir": resolved, "count": len(files)})

    @routes.get("/audio_keyframe_timeline/keyframe_image")
    async def api_keyframe_image(request: web.Request) -> web.Response:
        lang = resolve_lang(request)
        directory = request.rel_url.query.get("dir", "")
        name = request.rel_url.query.get("name", "")
        resolved = resolve_assets_dir(directory)
        if not resolved or not name:
            return web.Response(status=400, text=t("missing_dir_or_name", lang))
        path = _safe_join(resolved, name)
        if not path:
            return web.Response(status=400, text=t("invalid_filename", lang))
        _, ext = os.path.splitext(path)
        if ext.lower() not in IMAGE_EXTENSIONS:
            return web.Response(status=400, text=t("unsupported_file_type", lang))
        if not os.path.isfile(path):
            return web.Response(status=404, text=t("not_found", lang))
        return web.FileResponse(path)

    @routes.post("/audio_keyframe_timeline/pending_videos")
    async def api_pending_videos(request: web.Request) -> web.Response:
        data = await request.json()
        project = data.get("project_id")
        ids = data.get("acknowledged", [])
        if not isinstance(project, str) or not project or not isinstance(ids, list) or not all(type(i) is int for i in ids):
            raise web.HTTPBadRequest()
        rows = await asyncio.to_thread(pending_videos, folder_paths.get_user_directory(), project, acknowledged=ids)
        root = folder_paths.get_output_directory()
        return web.json_response([row for row in rows if os.path.isfile(_safe_join(root, row["file"]) or "")])

    @routes.get("/audio_keyframe_timeline/videos")
    async def api_list_videos(request: web.Request) -> web.Response:
        directory = request.rel_url.query.get("dir", "")
        resolved = resolve_assets_dir(directory)
        files = list_video_files_ordered(directory)
        return web.json_response({"files": files, "resolved_dir": resolved, "count": len(files)})

    @routes.get("/audio_keyframe_timeline/keyframe_video")
    async def api_keyframe_video(request: web.Request) -> web.Response:
        lang = resolve_lang(request)
        directory = request.rel_url.query.get("dir", "")
        name = request.rel_url.query.get("name", "")
        resolved = resolve_assets_dir(directory)
        if not resolved or not name:
            return web.Response(status=400, text=t("missing_dir_or_name", lang))
        path = _safe_join(resolved, name)
        if not path:
            return web.Response(status=400, text=t("invalid_filename", lang))
        _, ext = os.path.splitext(path)
        if ext.lower() not in VIDEO_EXTENSIONS:
            return web.Response(status=400, text=t("unsupported_file_type", lang))
        if not os.path.isfile(path):
            return web.Response(status=404, text=t("not_found", lang))
        return web.FileResponse(path)

    @routes.get("/audio_keyframe_timeline/audios")
    async def api_list_audios(request: web.Request) -> web.Response:
        directory = request.rel_url.query.get("dir", "")
        resolved = resolve_assets_dir(directory)
        files = list_audio_files_ordered(directory)
        return web.json_response({"files": files, "resolved_dir": resolved, "count": len(files)})

    @routes.get("/audio_keyframe_timeline/keyframe_audio")
    async def api_keyframe_audio(request: web.Request) -> web.Response:
        lang = resolve_lang(request)
        directory = request.rel_url.query.get("dir", "")
        name = request.rel_url.query.get("name", "")
        resolved = resolve_assets_dir(directory)
        if not resolved or not name:
            return web.Response(status=400, text=t("missing_dir_or_name", lang))
        path = _safe_join(resolved, name)
        if not path:
            return web.Response(status=400, text=t("invalid_filename", lang))
        _, ext = os.path.splitext(path)
        if ext.lower() not in AUDIO_EXTENSIONS:
            return web.Response(status=400, text=t("unsupported_file_type", lang))
        if not os.path.isfile(path):
            return web.Response(status=404, text=t("not_found", lang))
        return web.FileResponse(path)

    def _asset_kind(kind: str):
        table = {
            "image": ("images", IMAGE_EXTENSIONS),
            "video": ("videos", VIDEO_EXTENSIONS),
            "audio": ("audios", AUDIO_EXTENSIONS),
        }
        return table.get(kind)

    def _unique_destination(directory: str, filename: str) -> str:
        os.makedirs(directory, exist_ok=True)
        filename = os.path.basename(filename)
        destination = os.path.join(directory, filename)
        base, ext = os.path.splitext(filename)
        counter = 1
        while os.path.exists(destination):
            destination = os.path.join(directory, f"{base}_{counter}{ext}")
            counter += 1
        return destination

    @routes.post("/audio_keyframe_timeline/project_identity")
    async def api_project_identity(request: web.Request) -> web.Response:
        from .cap_timeline_project_io import ensure_project_identity
        body = await request.json()
        project = body.get("project")
        if not isinstance(project, dict):
            return web.json_response({"error": "Invalid project"}, status=400)
        source = _workflow_file(server.user_manager, request, body.get("workflow_path"))
        ensure_project_identity(project, source)
        return web.json_response({key: project[key] for key in ("id", "created_at", "created_at_source") if key in project})

    @routes.post("/audio_keyframe_timeline/workflow_file")
    async def api_workflow_file(request: web.Request) -> web.Response:
        origin = request.headers.get("Origin")
        if request.content_type != "application/json" or (origin and origin != f"{request.scheme}://{request.host}"):
            return web.json_response({"error": "Same-origin JSON requests only"}, status=403)
        try:
            body = await request.json()
        except ValueError:
            return web.json_response({"error": "Invalid JSON"}, status=400)
        if not isinstance(body, dict):
            return web.json_response({"error": "Invalid payload"}, status=400)
        path = _workflow_file(server.user_manager, request, body.get("workflow_path"))
        if not path or not path.lower().endswith(".json") or not os.path.isfile(path):
            return web.json_response({"error": t("file_not_found", resolve_lang(request))}, status=404)
        if body.get("reveal") is True:
            try:
                await asyncio.to_thread(reveal_file, path)
            except (OSError, subprocess.SubprocessError) as exc:
                return web.json_response({"error": str(exc)}, status=500)
        return web.json_response({"path": path})

    @routes.get("/audio_keyframe_timeline/asset_status")
    async def api_asset_status(request: web.Request) -> web.Response:
        import folder_paths as _fp
        lang = resolve_lang(request)
        directory = request.rel_url.query.get("dir", "")
        name = request.rel_url.query.get("name", "")
        kind = request.rel_url.query.get("kind", "")
        spec = _asset_kind(kind)
        if not name or not spec or os.path.splitext(name)[1].lower() not in spec[1]:
            return web.json_response({"error": t("invalid_asset", lang)}, status=400)
        assets_path = _safe_join(resolve_assets_dir(directory), name) if directory else None
        input_path = _safe_join(_fp.get_input_directory(), name)
        return web.json_response({
            "assets_exists": bool(assets_path and os.path.isfile(assets_path)),
            "input_exists": bool(input_path and os.path.isfile(input_path)),
        })

    @routes.get("/audio_keyframe_timeline/asset_file")
    async def api_asset_file(request: web.Request) -> web.Response:
        import folder_paths as _fp
        lang = resolve_lang(request)
        directory = request.rel_url.query.get("dir", "")
        name = request.rel_url.query.get("name", "")
        kind = request.rel_url.query.get("kind", "")
        location = request.rel_url.query.get("location", "assets")
        spec = _asset_kind(kind)
        if not name or not spec or os.path.splitext(name)[1].lower() not in spec[1]:
            return web.Response(status=400, text=t("invalid_asset", lang))
        base = _fp.get_input_directory() if location == "input" else resolve_assets_dir(directory)
        path = _safe_join(base, name) if base else None
        if not path or not os.path.isfile(path):
            return web.Response(status=404, text=t("not_found", lang))
        return web.FileResponse(path)

    @routes.post("/audio_keyframe_timeline/import_asset")
    async def api_import_asset(request: web.Request) -> web.Response:
        import folder_paths as _fp
        lang = resolve_lang(request)
        try:
            reader = await request.multipart()
            values = {}
            upload = None
            while field := await reader.next():
                if field.name == "file":
                    upload = field
                    break
                values[field.name] = await field.text()
            kind = values.get("kind", "")
            spec = _asset_kind(kind)
            filename = os.path.basename(upload.filename or "") if upload else ""
            if not upload or not spec or os.path.splitext(filename)[1].lower() not in spec[1]:
                return web.json_response({"error": t("unsupported_or_missing_file", lang)}, status=400)
            to_assets = values.get("to_assets") == "true"
            if to_assets:
                root = resolve_assets_dir(values.get("dir", ""))
                if not root:
                    return web.json_response({"error": t("assets_dir_not_configured", lang)}, status=400)
                subdir = spec[0]
                destination = _unique_destination(os.path.join(root, subdir), filename)
                location = "assets"
                result_name = os.path.relpath(destination, root).replace(os.sep, "/")
            else:
                root = _fp.get_input_directory()
                subdir = f"capricorncd-timeline/{spec[0]}"
                destination = _unique_destination(os.path.join(root, subdir), filename)
                location = "input"
                result_name = os.path.relpath(destination, root).replace(os.sep, "/")
            with open(destination, "wb") as stream:
                while chunk := await upload.read_chunk(65536):
                    stream.write(chunk)
            metadata = read_asset_metadata(destination, kind) if kind == "image" else {}
            return web.json_response({
                "file": result_name,
                "kind": kind,
                "location": location,
                "generation_prompt": metadata.get("prompt", ""),
                "setting_description": metadata.get("description", ""),
                **({"reconstructed_prompt": metadata["reconstructed_prompt"]} if "reconstructed_prompt" in metadata else {}),
            })
        except Exception as exc:
            logging.exception("[CapricorncdTools] import_asset error")
            return web.json_response({"error": str(exc)}, status=500)

    @routes.post("/audio_keyframe_timeline/delete_asset")
    async def api_delete_asset(request: web.Request) -> web.Response:
        import folder_paths as _fp
        lang = resolve_lang(request)
        try:
            data = await request.json()
            name = str(data.get("name", "")).strip().replace("\\", "/")
            kind = str(data.get("kind", ""))
            spec = _asset_kind(kind)
            if not name or not spec or os.path.splitext(name)[1].lower() not in spec[1]:
                return web.json_response({"error": t("invalid_asset", lang)}, status=400)
            if data.get("location") != "output":
                return web.json_response({"error": "Only generated output files can be recycled."}, status=400)
            path = _safe_join(_fp.get_output_directory(), name)
            if not path:
                return web.json_response({"error": t("invalid_asset", lang)}, status=400)
            if not os.path.isfile(path):
                return web.json_response({"ok": True, "deleted": False, "missing": True})
            if sys.platform != "win32":
                return web.json_response({"error": "Recycling files requires Windows."}, status=400)
            await asyncio.to_thread(_win_send_to_recycle_bin, path)
            return web.json_response({"ok": True, "deleted": True, "recycled": True})
        except Exception as exc:
            logging.exception("[CapricorncdTools] delete_asset error")
            return web.json_response({"error": str(exc)}, status=500)

    @routes.post("/audio_keyframe_timeline/move_asset")
    async def api_move_asset(request: web.Request) -> web.Response:
        import folder_paths as _fp
        lang = resolve_lang(request)
        try:
            data = await request.json()
            name, kind = str(data.get("name", "")), str(data.get("kind", ""))
            spec = _asset_kind(kind)
            root = resolve_assets_dir(str(data.get("dir", "")))
            source = _safe_join(_fp.get_input_directory(), name)
            if not spec or not root or not source or not os.path.isfile(source):
                return web.json_response({"error": t("input_asset_not_found", lang)}, status=404)
            destination = _unique_destination(os.path.join(root, spec[0]), os.path.basename(name))
            shutil.move(source, destination)
            result_name = os.path.relpath(destination, root).replace(os.sep, "/")
            return web.json_response({"file": result_name, "kind": kind, "location": "assets"})
        except Exception as exc:
            logging.exception("[CapricorncdTools] move_asset error")
            return web.json_response({"error": str(exc)}, status=500)

    export_destinations = {}

    @routes.post("/audio_keyframe_timeline/export_directory_check")
    async def api_export_directory_check(request: web.Request) -> web.Response:
        origin = request.headers.get("Origin")
        if request.content_type != "application/json" or (origin and origin != f"{request.scheme}://{request.host}"):
            return web.json_response({"error": "Same-origin JSON requests only"}, status=403)
        try:
            payload = await request.json()
        except ValueError:
            return web.json_response({"error": "Invalid JSON"}, status=400)
        if not isinstance(payload, dict):
            return web.json_response({"error": "Invalid payload"}, status=400)
        directory = str(payload.get("directory") or "").strip().replace("\\", "/")
        if os.path.isabs(directory):
            if request.remote not in {"127.0.0.1", "::1", "::ffff:127.0.0.1"} or directory.startswith("//"):
                return web.json_response({"error": "Local directory requests only"}, status=403)
            path = directory
        else:
            relative = directory[len("output/"):] if directory.startswith("output/") else directory
            path = _safe_join(folder_paths.get_output_directory(), "." if relative in {"", "output"} else relative)
        return web.json_response({"exists": bool(path and os.path.isdir(path))})

    @routes.post("/audio_keyframe_timeline/export_save")
    async def api_export_save(request: web.Request) -> web.Response:
        if request.remote not in {"127.0.0.1", "::1", "::ffff:127.0.0.1"} or request.content_type != "application/json":
            return web.json_response({"error": "Local JSON requests only"}, status=403)
        try:
            payload = await request.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("project"), dict):
                raise ValueError("Invalid project")
            workflow = payload.get("workflow")
            if workflow is not None and not isinstance(workflow, dict):
                raise ValueError("Invalid workflow")
            directory = str(payload.get("directory") or "").strip()
            reuse_directory = payload.get("launcher") is True and payload.get("format", "directory") == "directory" and os.path.isabs(directory)
            if not directory or not os.path.isabs(directory):
                relative = directory.replace("\\", "/") or "output/cap_timeline_projects"
                if relative == "output" or relative == "output/":
                    relative = "."
                elif relative.startswith("output/"):
                    relative = relative[len("output/"):]
                directory = _safe_join(folder_paths.get_output_directory(), relative)
                if directory is None:
                    raise ValueError("Invalid project output directory")
                os.makedirs(directory, exist_ok=True)
            if reuse_directory:
                if directory.startswith(("\\\\", "//")):
                    raise ValueError("Select a local project directory")
                path = os.path.realpath(directory)
                if path.startswith(("\\\\", "//")):
                    raise ValueError("Select a local project directory")
                missing = await asyncio.to_thread(
                    save_project_directory, path, payload["project"], payload.get("storyboard"), False, {}, workflow,
                    include_generated=payload.get("include_generated", True) is not False,
                )
            else:
                path, missing = await asyncio.to_thread(
                    save_project_export, payload["project"], directory, payload.get("format", "directory"), workflow,
                    include_generated=payload.get("include_generated", True) is not False,
                    storyboard=payload.get("storyboard"),
                )
            token = uuid.uuid4().hex
            export_destinations[token] = os.path.join(path, "project.json") if os.path.isdir(path) else path
            while len(export_destinations) > 32:
                del export_destinations[next(iter(export_destinations))]
            result = {"path": path, "reveal_token": token, "missing": missing}
            if payload.get("launcher") is True and os.path.isdir(path):
                result["project_token"] = bind_launcher_project(path)
            return web.json_response(result)
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception as exc:
            logging.exception("[CapricorncdTools] export_save error")
            return web.json_response({"error": str(exc)}, status=500)

    @routes.post("/audio_keyframe_timeline/reveal_export")
    async def api_reveal_export(request: web.Request) -> web.Response:
        if request.remote not in {"127.0.0.1", "::1", "::ffff:127.0.0.1"} or request.content_type != "application/json":
            return web.json_response({"error": "Local JSON requests only"}, status=403)
        try:
            data = await request.json()
            token = data.get("reveal_token") if isinstance(data, dict) else None
            path = export_destinations.get(token) if isinstance(token, str) else None
            if not path or not os.path.isfile(path):
                return web.json_response({"error": "Export folder unavailable; export again after restarting ComfyUI"}, status=404)
            await asyncio.to_thread(reveal_file, path)
            return web.json_response({"ok": True})
        except Exception as exc:
            logging.exception("[CapricorncdTools] reveal_export error")
            return web.json_response({"error": str(exc)}, status=500)

    @routes.post("/audio_keyframe_timeline/export_prepare")
    async def api_export_prepare(request: web.Request) -> web.Response:
        from .cap_timeline_project_io import build_export_entries
        lang = resolve_lang(request)
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                return web.json_response({"error": t("invalid_project", lang)}, status=400)
            project = payload.get("project", payload)
            include_generated = payload.get("include_generated", True) is not False
            if not isinstance(project, dict):
                return web.json_response({"error": t("invalid_project", lang)}, status=400)
            exported, entries, missing = build_export_entries(project, include_generated=include_generated)
            return web.json_response({
                "project": exported,
                "storyboard": parse_storyboard_document(payload.get("storyboard"), project.get("storyboards")),
                "prompt_history": project.get("prompt_history", {"schema_version": 1, "items": []}),
                "files": [
                    {
                        "kind": e["kind"],
                        "file": e["file"],
                        "arcname": e["arcname"],
                        "location": e.get("location") or "input",
                    }
                    for e in entries
                ],
                "missing": missing,
            })
        except Exception as exc:
            logging.exception("[CapricorncdTools] export_prepare error")
            return web.json_response({"error": str(exc)}, status=500)

    @routes.post("/audio_keyframe_timeline/export_zip")
    async def api_export_zip(request: web.Request) -> web.Response:
        from .cap_timeline_project_io import build_export_zip_bytes
        lang = resolve_lang(request)
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                return web.json_response({"error": t("invalid_project", lang)}, status=400)
            project = payload.get("project", payload)
            workflow = payload.get("workflow") if "project" in payload else None
            if not isinstance(project, dict):
                return web.json_response({"error": t("invalid_project", lang)}, status=400)
            if workflow is not None and not isinstance(workflow, dict):
                return web.json_response({"error": "Invalid workflow"}, status=400)
            data, filename, missing = build_export_zip_bytes(project, workflow=workflow, include_generated=payload.get("include_generated", True) is not False, storyboard=payload.get("storyboard"))
            headers = {
                "Content-Disposition": f"attachment; filename=\"timeline-project.zip\"; filename*=UTF-8''{quote(filename, safe='')}",
                "X-Export-Missing": ",".join(missing) if missing else "",
                "X-Export-Filename": "timeline-project.zip",
                "X-Export-Filename-UTF8": quote(filename, safe=""),
            }
            return web.Response(body=data, headers=headers, content_type="application/zip")
        except Exception as exc:
            logging.exception("[CapricorncdTools] export_zip error")
            return web.json_response({"error": str(exc)}, status=500)

    @routes.post("/audio_keyframe_timeline/compose_video")
    async def api_compose_timeline_video(request: web.Request) -> web.Response:
        from .cap_compose_timeline_export import (
            DEFAULT_COMPOSE_PREFIX,
            compose_to_output,
        )
        lang = resolve_lang(request)
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                return web.json_response({"error": t("invalid_payload", lang)}, status=400)
            project = payload.get("project")
            if not isinstance(project, dict):
                return web.json_response({"error": t("invalid_project", lang)}, status=400)
            filename_prefix = str(payload.get("filename_prefix") or DEFAULT_COMPOSE_PREFIX).strip()
            filename = str(payload.get("filename") or "").strip()
            if not filename and not project.get("name"):
                project["name"] = t("untitled_project", lang)
            output_resolution = str(payload.get("output_resolution") or "project")
            watermark = payload.get("watermark")
            output_directory = str(payload.get("output_directory") or "").strip() or None
            if output_directory:
                origin = request.headers.get("Origin")
                if request.remote not in {"127.0.0.1", "::1", "::ffff:127.0.0.1"} or request.content_type != "application/json" or (origin and origin != f"{request.scheme}://{request.host}"):
                    return web.json_response({"error": "Local same-origin JSON requests only"}, status=403)
            meta = compose_to_output(
                project,
                filename_prefix=filename_prefix,
                filename=filename,
                watermark=watermark if isinstance(watermark, dict) else None,
                output_resolution=output_resolution,
                output_fps=payload.get("output_fps"),
                subtitle_overlays=payload.get("subtitle_overlays"),
                export_quality=str(payload.get("export_quality") or "maximum"),
                export_range=payload.get("export_range"),
                export_video=payload.get("export_video", True),
                export_audio=payload.get("export_audio", False),
                audio_format=str(payload.get("audio_format") or "wav"),
                output_directory=output_directory,
            )
            reveal_token = None
            if output_directory:
                reveal_token = uuid.uuid4().hex
                export_destinations[reveal_token] = meta["output_path"]
                while len(export_destinations) > 32:
                    del export_destinations[next(iter(export_destinations))]
            return web.json_response({
                "ok": True,
                "filename": meta["filename"],
                "subfolder": meta.get("subfolder") or "",
                "duration_sec": meta.get("duration_sec"),
                "video_count": meta.get("video_count"),
                "audio_count": meta.get("audio_count"),
                "width": meta.get("width"),
                "height": meta.get("height"),
                "fps": meta.get("fps"),
                "encoding_mode": meta.get("encoding_mode"),
                "fallback_reason": meta.get("fallback_reason"),
                "reveal_token": reveal_token,
                "outputs": [{"filename": item["filename"], "subfolder": item["subfolder"],
                             **({"path": item["output_path"]} if output_directory else {})}
                            for item in meta["outputs"]],
            })
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except RuntimeError as exc:
            return web.json_response({"error": str(exc)}, status=500)
        except Exception as exc:
            logging.exception("[CapricorncdTools] compose_video error")
            return web.json_response({"error": str(exc)}, status=500)

    @routes.post("/audio_keyframe_timeline/crop_image")
    async def api_crop_image(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("Invalid crop request.")
            location = payload.get("location", "input")
            if location not in ("input", "assets"):
                raise ValueError("Invalid image location.")
            base = folder_paths.get_input_directory() if location == "input" else resolve_assets_dir(payload.get("dir", ""))
            src = _safe_join(base, str(payload.get("file") or "")) if base else None
            if not src or not os.path.isfile(src):
                raise ValueError("Original image not found.")
            dest = _unique_destination(os.path.join(folder_paths.get_input_directory(), "capricorncd-timeline", "images"),
                                       os.path.splitext(os.path.basename(src))[0] + f"_crop_{uuid.uuid4().hex[:8]}.png")
            size = await asyncio.to_thread(crop_image_file, src, dest, payload.get("rect"))
            return web.json_response({"file": os.path.relpath(dest, folder_paths.get_input_directory()).replace(os.sep, "/"), **size})
        except (ValueError, TypeError, KeyError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except OSError as exc:
            return web.json_response({"error": str(exc)}, status=500)

    @routes.post("/audio_keyframe_timeline/detect_video_scenes")
    async def api_detect_video_scenes(request: web.Request) -> web.Response:
        from .scene_detection import detect_video_scenes
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("Invalid scene detection request.")
            location = payload.get("location", "input")
            if location not in ("input", "output"):
                raise ValueError("Invalid media location.")
            base = folder_paths.get_input_directory() if location == "input" else folder_paths.get_output_directory()
            src = _safe_join(base, str(payload.get("file") or ""))
            if not src or not os.path.isfile(src):
                raise ValueError("Video file not found.")
            points = await asyncio.to_thread(detect_video_scenes, src, payload.get("start", 0), payload.get("duration"))
            return web.json_response({"times": points})
        except (ValueError, TypeError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except (RuntimeError, OSError) as exc:
            return web.json_response({"error": str(exc)}, status=500)

    @routes.post("/audio_keyframe_timeline/trim_video")
    async def api_trim_video(request: web.Request) -> web.Response:
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("Invalid video trim request.")
            location = payload.get("location", "input")
            if location not in ("input", "output"):
                raise ValueError("Invalid media location.")
            base = folder_paths.get_input_directory() if location == "input" else folder_paths.get_output_directory()
            src = _safe_join(base, str(payload.get("file") or ""))
            if not src or not os.path.isfile(src):
                raise ValueError("Video file not found.")
            dest = _unique_destination(os.path.join(folder_paths.get_input_directory(), "capricorncd-timeline", "videos"),
                                       os.path.splitext(os.path.basename(src))[0] + f"_trim_{uuid.uuid4().hex[:8]}.mp4")
            await asyncio.to_thread(trim_video_file, src, dest, start=payload.get("start", 0),
                                    duration=payload.get("duration"), rate=payload.get("rate", 1))
            return web.json_response({"file": os.path.relpath(dest, folder_paths.get_input_directory()).replace(os.sep, "/")})
        except (ValueError, TypeError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except (RuntimeError, OSError) as exc:
            return web.json_response({"error": str(exc)}, status=500)

    @routes.post("/audio_keyframe_timeline/extract_audio")
    async def api_extract_audio(request: web.Request) -> web.Response:
        import folder_paths as _fp
        from .cap_compose_clip_videos import extract_audio_file
        lang = resolve_lang(request)
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                return web.json_response({"error": t("invalid_payload", lang)}, status=400)
            if 'mix' in payload:
                mix = payload['mix']
                if not isinstance(mix, list) or not mix or any(not isinstance(row, dict) for row in mix):
                    raise ValueError('Invalid clip audio mix.')
                dest_dir = os.path.join(_fp.get_input_directory(), "capricorncd-timeline", "audios")
                dest = _unique_destination(dest_dir, "director_mix_audio.wav")
                await asyncio.to_thread(prepare_clip_mix, dest, payload, channels=2)
                return web.json_response({
                    "ok": True, "file": os.path.relpath(dest, _fp.get_input_directory()).replace(os.sep, "/"),
                    "kind": "audio", "location": "input",
                })
            rel = str(payload.get("file") or "").strip().replace("\\", "/").lstrip("/")
            if not rel:
                return web.json_response({"error": t("missing_filename", lang)}, status=400)
            location = str(payload.get("location") or "output").strip().lower()
            if location not in ("output", "input"):
                location = "output"
            base = _fp.get_output_directory() if location == "output" else _fp.get_input_directory()
            src = _safe_join(base, rel)
            if not src or not os.path.isfile(src):
                return web.json_response({"error": t("file_not_found", lang)}, status=404)

            trim_in = float(payload.get("trim_in_sec") or 0.0)
            duration = payload.get("duration_sec")
            duration_sec = None
            if duration is not None and str(duration).strip() != "":
                try:
                    duration_sec = float(duration)
                except (TypeError, ValueError):
                    duration_sec = None

            stem = os.path.splitext(os.path.basename(rel))[0] or "extracted"
            out_name = f"{stem}_audio.wav"
            dest_dir = os.path.join(_fp.get_input_directory(), "capricorncd-timeline", "audios")
            dest = _unique_destination(dest_dir, out_name)
            extract_audio_file(
                src,
                dest,
                trim_in_sec=trim_in,
                duration_sec=duration_sec,
            )
            result_name = os.path.relpath(dest, _fp.get_input_directory()).replace(os.sep, "/")
            return web.json_response({
                "ok": True,
                "file": result_name,
                "kind": "audio",
                "location": "input",
            })
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except RuntimeError as exc:
            return web.json_response({"error": str(exc)}, status=500)
        except Exception as exc:
            logging.exception("[CapricorncdTools] extract_audio error")
            return web.json_response({"error": str(exc)}, status=500)

    @routes.post("/audio_keyframe_timeline/reveal_asset")
    async def api_reveal_asset(request: web.Request) -> web.Response:
        lang = resolve_lang(request)
        try:
            data = await request.json()
            location = data.get("location")
            if location not in ("input", "output"):
                return web.json_response({"error": t("invalid_asset", lang)}, status=400)
            name = str(data.get("filename", "")).strip()
            spec = _asset_kind(data.get("kind"))
            if not spec or os.path.splitext(name)[1].lower() not in spec[1]:
                return web.json_response({"error": t("invalid_asset", lang)}, status=400)
            base = folder_paths.get_input_directory() if location == "input" else folder_paths.get_output_directory()
            path = _safe_join(base, name)
            if not path or not os.path.isfile(path):
                return web.json_response({"error": t("file_not_found", lang)}, status=404)
            await asyncio.to_thread(reveal_file, path)
            return web.json_response({"ok": True})
        except Exception as exc:
            logging.exception("[CapricorncdTools] reveal_asset error")
            return web.json_response({"error": str(exc)}, status=500)

    @routes.post("/audio_keyframe_timeline/reveal_output")
    async def api_reveal_output(request: web.Request) -> web.Response:
        import folder_paths as _fp
        lang = resolve_lang(request)
        try:
            data = await request.json()
            filename = str(data.get("filename", "")).strip()
            subfolder = str(data.get("subfolder", "")).strip().strip("/")
            if not filename:
                return web.json_response({"error": t("missing_filename", lang)}, status=400)
            rel = f"{subfolder}/{filename}" if subfolder else filename
            path = _safe_join(_fp.get_output_directory(), rel)
            if not path or not os.path.isfile(path):
                return web.json_response({"error": t("file_not_found", lang)}, status=404)
            # Local desktop use only: reveals the file on the machine running
            # this ComfyUI backend, which is the same machine as the browser
            # for the standard local install this extension targets.
            await asyncio.to_thread(reveal_file, path)
            return web.json_response({"ok": True})
        except Exception as exc:
            logging.exception("[CapricorncdTools] reveal_output error")
            return web.json_response({"error": str(exc)}, status=500)

    @routes.post("/audio_keyframe_timeline/import_project_zip")
    async def api_import_project_zip(request: web.Request) -> web.Response:
        from .cap_timeline_project_io import import_project_from_zip_bytes
        lang = resolve_lang(request)
        try:
            reader = await request.multipart()
            upload = None
            while field := await reader.next():
                if field.name == "file":
                    upload = field
                    break
            if not upload:
                return web.json_response({"error": t("missing_file", lang)}, status=400)
            data = await upload.read()
            if not data:
                return web.json_response({"error": t("empty_zip", lang)}, status=400)
            storyboard = read_storyboard_from_zip(data)
            project, warnings = import_project_from_zip_bytes(data)
            project.pop("storyboards", None)
            return web.json_response({"project": project, "storyboard": storyboard, "warnings": warnings})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception as exc:
            logging.exception("[CapricorncdTools] import_project_zip error")
            return web.json_response({"error": str(exc)}, status=500)

    def _list_output_media(extensions: set[str]) -> list[dict]:
        import folder_paths as _fp
        root = os.path.abspath(_fp.get_output_directory())
        rows = []
        try:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in {".git", "__pycache__", "temp"}]
                for name in filenames:
                    if os.path.splitext(name)[1].lower() not in extensions:
                        continue
                    full = os.path.join(dirpath, name)
                    try:
                        mtime = os.path.getmtime(full)
                    except OSError:
                        continue
                    rel = os.path.relpath(full, root).replace("\\", "/")
                    if not rel or rel.startswith(".."):
                        continue
                    rows.append((mtime, rel))
        except OSError:
            rows = []
        rows.sort(key=lambda item: item[0], reverse=True)
        return [{"file": rel, "mtime": mtime} for mtime, rel in rows]

    def _store_output_video(temporary: str, filename: str) -> dict:
        root = folder_paths.get_output_directory()
        for row in _list_output_media(VIDEO_EXTENSIONS):
            if os.path.basename(row["file"]).casefold() != filename.casefold():
                continue
            candidate = _safe_join(root, row["file"])
            if candidate and filecmp.cmp(temporary, candidate, shallow=False):
                return row
        destination = _unique_destination(os.path.join(root, "CapTimelineEditor", "imports"), filename)
        os.replace(temporary, destination)
        return {"file": os.path.relpath(destination, root).replace("\\", "/"), "mtime": os.path.getmtime(destination)}

    @routes.post("/audio_keyframe_timeline/import_output_video")
    async def api_import_output_video(request: web.Request) -> web.Response:
        lang = resolve_lang(request)
        reader = await request.multipart()
        upload = await reader.next()
        filename = os.path.basename((upload.filename or "").replace("\\", "/")) if upload is not None else ""
        if upload is None or upload.name != "file" or os.path.splitext(filename)[1].lower() not in VIDEO_EXTENSIONS:
            return web.json_response({"error": t("unsupported_or_missing_file", lang)}, status=400)
        root = folder_paths.get_output_directory()
        os.makedirs(root, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=root, suffix=".upload", delete=False) as stream:
                temporary = stream.name
                while chunk := await upload.read_chunk(65536):
                    stream.write(chunk)
            if not os.path.getsize(temporary):
                return web.json_response({"error": t("unsupported_or_missing_file", lang)}, status=400)
            result = await asyncio.to_thread(_store_output_video, temporary, filename)
            return web.json_response(result)
        finally:
            if temporary and os.path.exists(temporary):
                os.remove(temporary)

    @routes.get("/audio_keyframe_timeline/output_videos")
    async def api_list_output_videos(_request: web.Request) -> web.Response:
        files = _list_output_media(VIDEO_EXTENSIONS)
        return web.json_response({"files": files, "count": len(files)})

    @routes.get("/audio_keyframe_timeline/video_generation")
    async def api_video_generation(request: web.Request) -> web.Response:
        import folder_paths
        path = _safe_join(folder_paths.get_output_directory(), request.query.get("file", ""))
        if not path or not os.path.isfile(path) or os.path.splitext(path)[1].lower() not in VIDEO_EXTENSIONS:
            return web.json_response({"error": "Video not found"}, status=404)
        try:
            record = await asyncio.to_thread(read_video_generation, path)
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            logging.warning("Video generation metadata read failed: %s", exc)
            return web.json_response({"error": "Cannot read video generation metadata"}, status=500)
        return web.json_response({"generation": record})

    @routes.get("/audio_keyframe_timeline/output_audios")
    async def api_list_output_audios(_request: web.Request) -> web.Response:
        files = _list_output_media(AUDIO_EXTENSIONS)
        return web.json_response({"files": files, "count": len(files)})

    @routes.get("/audio_keyframe_timeline/vl_models")
    async def api_vl_models(request: web.Request) -> web.Response:
        from .cap_clip_prompt_vl import SKILL_URL, list_vl_models, scan_vl_models, public_agent_configs
        models = scan_vl_models() if request.query.get("refresh") == "1" else list_vl_models()
        return web.json_response({
            "models": models,
            "agents": public_agent_configs(enabled_only=True),
            "skill_url": SKILL_URL,
        })

    speech_lock = asyncio.Lock()

    @routes.get("/audio_keyframe_timeline/speech_settings")
    async def api_speech_settings(_request):
        from .cap_subtitle_speech import public_config
        return web.json_response({"config": public_config()})

    @routes.post("/audio_keyframe_timeline/speech_settings")
    async def api_save_speech_settings(request):
        from .cap_subtitle_speech import save_config
        try:
            return web.json_response({"config": save_config(await request.json())})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    @routes.post("/audio_keyframe_timeline/subtitle_speech")
    async def api_subtitle_speech(request):
        from .cap_subtitle_speech import generate
        from aiohttp import ClientError
        running, pending = server.prompt_queue.get_current_queue()
        if speech_lock.locked() or running or pending:
            return web.json_response({"error": "Service busy. Wait for current tasks to finish."}, status=409)
        async with speech_lock:
            try:
                return web.json_response(await generate(await request.json()))
            except ValueError as exc:
                return web.json_response({"error": str(exc)}, status=400)
            except (asyncio.TimeoutError, subprocess.TimeoutExpired):
                return web.json_response({"error": "Timed out. The external service may still be running; check it before retrying."}, status=504)
            except (ClientError, OSError):
                return web.json_response({"error": "Speech service connection or local audio storage failed."}, status=502)

    @routes.get("/audio_keyframe_timeline/voice_settings")
    async def api_voice_settings(_request: web.Request) -> web.Response:
        from .cap_voice_settings import public_voice_settings
        return web.json_response({"config": public_voice_settings()})

    @routes.post("/audio_keyframe_timeline/voice_settings")
    async def api_save_voice_settings(request: web.Request) -> web.Response:
        from .cap_voice_settings import save_voice_settings
        try:
            return web.json_response({"config": save_voice_settings(await request.json())})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    @routes.get("/audio_keyframe_timeline/bgm_settings")
    async def api_bgm_settings(_request: web.Request) -> web.Response:
        from .cap_bgm_settings import public_bgm_settings
        return web.json_response({"config": public_bgm_settings()})

    @routes.post("/audio_keyframe_timeline/bgm_settings")
    async def api_save_bgm_settings(request: web.Request) -> web.Response:
        from .cap_bgm_settings import save_bgm_settings
        try:
            return web.json_response({"config": save_bgm_settings(await request.json())})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    @routes.get("/audio_keyframe_timeline/agents")
    async def api_timeline_agents(_request: web.Request) -> web.Response:
        from .cap_clip_prompt_vl import public_agent_configs
        return web.json_response({"agents": public_agent_configs()})

    @routes.post("/audio_keyframe_timeline/agents")
    async def api_save_timeline_agent(request: web.Request) -> web.Response:
        from .cap_clip_prompt_vl import save_agent_config
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                return web.json_response({"error": t("invalid_payload", resolve_lang(request))}, status=400)
            return web.json_response({"agent": save_agent_config(payload)})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)

    @routes.post("/audio_keyframe_timeline/agent_service_models")
    async def api_timeline_agent_service_models(request: web.Request) -> web.Response:
        from .cap_clip_prompt_vl import list_agent_service_models
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                return web.json_response({"error": t("invalid_payload", resolve_lang(request))}, status=400)
            models = await asyncio.to_thread(list_agent_service_models, payload)
            return web.json_response({"models": models})
        except ValueError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except RuntimeError as exc:
            return web.json_response({"error": str(exc)}, status=502)

    @routes.delete("/audio_keyframe_timeline/agents/{agent_id}")
    async def api_delete_timeline_agent(request: web.Request) -> web.Response:
        from .cap_clip_prompt_vl import delete_agent_config
        if not delete_agent_config(request.match_info.get("agent_id", "")):
            return web.json_response({"error": t("agent_not_found", resolve_lang(request))}, status=404)
        return web.json_response({"ok": True})

    @routes.get("/audio_keyframe_timeline/clip_prompt_agent")
    async def api_clip_prompt_agent(request: web.Request) -> web.Response:
        from .cap_clip_prompt_vl import SKILL_URL, agent_system_prompt
        agent = request.rel_url.query.get("agent", "MiniMaxH3")
        clip_role = request.rel_url.query.get("clip_role", "multi_ref")
        return web.json_response({
            "system_prompt": agent_system_prompt(agent, clip_role),
            "skill_url": SKILL_URL,
        })

    @routes.post("/audio_keyframe_timeline/optimize_clip_prompt")
    async def api_optimize_clip_prompt(request: web.Request) -> web.Response:
        import asyncio
        from .cap_clip_prompt_vl import (
            ClipPromptCancelled,
            begin_clip_prompt_job,
            generate_from_payload,
            request_cancel_clip_prompt_vl,
        )
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                return web.json_response({"error": t("invalid_payload", resolve_lang(request))}, status=400)

            job = begin_clip_prompt_job()

            async def watch_disconnect():
                try:
                    await asyncio.sleep(1.0)
                    while True:
                        transport = request.transport
                        if transport is not None and transport.is_closing():
                            request_cancel_clip_prompt_vl(job)
                            return
                        await asyncio.sleep(0.25)
                except asyncio.CancelledError:
                    return

            watcher = asyncio.create_task(watch_disconnect())
            try:
                text = await asyncio.to_thread(generate_from_payload, payload)
                return web.json_response({"prompt": text})
            except ClipPromptCancelled:
                return web.json_response({"cancelled": True}, status=499)
            except asyncio.CancelledError:
                request_cancel_clip_prompt_vl(job)
                raise
            finally:
                watcher.cancel()
        except ClipPromptCancelled:
            return web.json_response({"cancelled": True}, status=499)
        except Exception as exc:
            logging.exception("[CapricorncdTools] optimize_clip_prompt error")
            return web.json_response({"error": str(exc)}, status=500)

    @routes.get("/audio_keyframe_timeline/agent_prompts")
    async def api_agent_prompts(request: web.Request) -> web.Response:
        from .agent_prompts import prompt_directory, list_prompts, read_prompt
        try:
            if "name" in request.query:
                return web.json_response({"text": read_prompt(request.query["name"])})
            return web.json_response({"directory": str(prompt_directory()), "files": list_prompts()})
        except (ValueError, OSError) as exc:
            return web.json_response({"error": str(exc)}, status=400)

    @routes.get("/audio_keyframe_timeline/agent_prompt_settings")
    async def api_agent_prompt_settings(_request: web.Request) -> web.Response:
        from .agent_prompts import prompt_settings
        return web.json_response(prompt_settings())

    @routes.post("/audio_keyframe_timeline/agent_prompt_settings")
    async def api_save_agent_prompt_settings(request: web.Request) -> web.Response:
        from .agent_prompts import save_prompt_settings
        try:
            return web.json_response(save_prompt_settings(await request.json()))
        except (ValueError, OSError) as exc:
            return web.json_response({"error": str(exc)}, status=400)

    @routes.post("/audio_keyframe_timeline/h3_skill_custom")
    async def api_h3_skill_custom(request: web.Request) -> web.Response:
        from .cap_h3_skills import save_custom_skill
        origin = request.headers.get("Origin")
        if request.headers.get("Sec-Fetch-Site") == "cross-site" or (origin and origin.rstrip("/") != f"{request.scheme}://{request.host}"):
            return web.json_response({"error": "Same-origin requests only"}, status=403)
        try:
            data = await request.post()
            preview = data.get("preview")
            content = preview.file.read() if isinstance(preview, web.FileField) else b""
            suffix = os.path.splitext(preview.filename)[1].lower() if isinstance(preview, web.FileField) else ""
            skill_id = save_custom_skill(str(data.get("name", "")), str(data.get("text", "")), content, suffix)
            return web.json_response({"id": skill_id})
        except (ValueError, OSError) as exc:
            return web.json_response({"error": str(exc)}, status=400)

    @routes.get("/audio_keyframe_timeline/h3_skills")
    async def api_h3_skills(_request: web.Request) -> web.Response:
        from .cap_h3_skills import SKILL_REPOS, list_h3_skills, skill_repo_root
        skills = list_h3_skills()
        return web.json_response({
            "skills": skills,
            "repo_url": SKILL_REPOS["official"]["url"],
            "repo_urls": {key: value["url"] for key, value in SKILL_REPOS.items()},
            "available": any(skill_repo_root(source).is_dir() for source in SKILL_REPOS) and bool(skills),
        })

    @routes.get("/audio_keyframe_timeline/h3_skill")
    async def api_h3_skill(request: web.Request) -> web.Response:
        from .cap_h3_skills import load_skill_text
        lang = resolve_lang(request)
        skill_id = request.rel_url.query.get("id", "")
        try:
            text = load_skill_text(skill_id)
        except ValueError:
            return web.json_response({"error": t("invalid_skill", lang)}, status=400)
        except FileNotFoundError:
            return web.json_response({"error": t("skill_not_found", lang)}, status=404)
        return web.json_response({"id": skill_id, "text": text})

    @routes.get("/audio_keyframe_timeline/h3_skill_preview")
    async def api_h3_skill_preview(request: web.Request) -> web.Response:
        from .cap_h3_skills import resolve_skill_preview
        lang = resolve_lang(request)
        skill_id = request.rel_url.query.get("id", "")
        try:
            path = resolve_skill_preview(skill_id)
        except ValueError:
            return web.Response(status=400, text=t("invalid_skill", lang))
        if not path:
            return web.Response(status=404, text=t("not_found", lang))
        return web.FileResponse(path)

    @routes.post("/audio_keyframe_timeline/h3_skills_sync")
    async def api_h3_skills_sync(_request: web.Request) -> web.Response:
        import asyncio
        from .cap_h3_skills import sync_skill_repo
        resolve_lang(_request)  # keeps get_last_known_lang() fresh for errors raised inside sync_skill_repo()
        try:
            data = await asyncio.to_thread(sync_skill_repo)
            return web.json_response(data)
        except Exception as exc:
            logging.exception("[CapricorncdTools] h3_skills_sync error")
            return web.json_response({"error": str(exc)}, status=500)

    @routes.get("/audio_keyframe_timeline/local_filters")
    async def api_local_filters(_request):
        return web.json_response(await asyncio.to_thread(local_filter_catalog))

    @routes.post("/audio_keyframe_timeline/local_filters")
    async def api_import_local_filters(_request):
        try:
            return web.json_response(await asyncio.to_thread(import_local_filters))
        except FileNotFoundError:
            return web.json_response({"error": "cache_missing"}, status=404)

    @routes.get("/audio_keyframe_timeline/system_fonts")
    async def api_system_fonts(_request: web.Request) -> web.Response:
        import asyncio
        from .cap_watermark import list_system_fonts
        try:
            fonts = await asyncio.to_thread(list_system_fonts)
            return web.json_response({"fonts": list(fonts)})
        except Exception as exc:
            logging.exception("[CapricorncdTools] system_fonts error")
            return web.json_response({"error": str(exc)}, status=500)

    @routes.get("/cap/ffmpeg_status")
    async def api_ffmpeg_status(_request: web.Request) -> web.Response:
        path = shutil.which("ffmpeg")
        if not path:
            return web.json_response({"available": False, "version": None, "path": None})
        try:
            kwargs: dict = {"capture_output": True, "text": True, "timeout": 5}
            if sys.platform == "win32":
                kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
            r = subprocess.run(["ffmpeg", "-version"], **kwargs)
            version = r.stdout.splitlines()[0] if r.returncode == 0 else None
        except Exception:
            version = None
        return web.json_response({"available": True, "version": version, "path": path})

    @routes.post("/cap/upload_keyframe")
    async def api_upload_keyframe(request: web.Request) -> web.Response:
        import folder_paths as _fp
        try:
            reader = await request.multipart()
            field = await reader.next()
            if field is None or field.name != "image":
                return web.json_response({"error": t("missing_image_field", resolve_lang(request))}, status=400)
            filename = os.path.basename(field.filename or "upload.png")
            input_dir = _fp.get_input_directory()
            dest = os.path.join(input_dir, filename)
            # Avoid overwriting: append counter suffix if needed
            if os.path.exists(dest):
                base, ext = os.path.splitext(filename)
                counter = 1
                while os.path.exists(dest):
                    dest = os.path.join(input_dir, f"{base}_{counter}{ext}")
                    counter += 1
            with open(dest, "wb") as f:
                while True:
                    chunk = await field.read_chunk(65536)
                    if not chunk:
                        break
                    f.write(chunk)
            return web.json_response({"path": dest})
        except Exception as exc:
            logging.exception("[CapricorncdTools] upload_keyframe error")
            return web.json_response({"error": str(exc)}, status=500)

    def _prepare_timeline_prompt(json_data):
        clear_clip_prompt_vl()
        link_bernini_clip_json(json_data.get("prompt", {}))
        return json_data

    server.add_on_prompt_handler(_prepare_timeline_prompt)
    logging.info("[CapricorncdTools] Registered API routes.")


try:
    _register_routes()
except Exception:
    logging.exception("[CapricorncdTools] API route registration failed")

# Nodes finish registering after package import; patch again so it sticks even if
# PromptServer was not ready during the first attempt.
try:
    _soft_patch_h3_motion_context_load_latent()
except Exception:
    logging.exception("[CapricorncdTools] H3 Load Latent soft-patch failed")
