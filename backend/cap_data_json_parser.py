from __future__ import annotations
import copy
import json
import os

import numpy as np
import torch
from PIL import Image
from .audio_envelope import apply_volume_points
from .media_speed import playback_rate

from .cap_te_notify import EVENT_CLIP_RUNNING, notify_timeline
from .cap_load_image_metadata import read_asset_metadata
from .h3_prompt_mentions import (append_subject_descriptions, compile_bernini_mentions, resolve_frame_mentions,
                                 strip_frame_markers, strip_video_markers)
from .prompt_text import strip_comment_lines
from .timecode import AUDIO_EXTENSIONS, VIDEO_EXTENSIONS, resolve_media_path


_PROMPT_PART_KEYS = ("global", "style", "clip", "detailed_description", "media", "non_diegetic_music", "negative")
_PROMPT_PART_KEY_SET = set(_PROMPT_PART_KEYS)
_DEFAULT_PROMPT_CONCAT_ORDER = list(_PROMPT_PART_KEYS)
_DEFAULT_PROMPT_INCLUDES = ["global", "clip", "detailed_description"]


def _normalize_prompt_concat_order(raw) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    if isinstance(raw, list):
        for value in raw:
            key = str(value or "").strip()
            if key not in _PROMPT_PART_KEY_SET or key in seen:
                continue
            seen.add(key)
            out.append(key)
    for key in _DEFAULT_PROMPT_CONCAT_ORDER:
        if key not in seen:
            out.append(key)
    return out


def _clip_prompt_includes(clip: dict) -> list[str]:
    """Normalize clip.prompt_includes; migrate legacy use_global_prompt / use_ai_prompt."""
    if not isinstance(clip, dict):
        return list(_DEFAULT_PROMPT_INCLUDES)
    raw = clip.get("prompt_includes")
    migrate = ("use_ai_prompt" in clip) or ("use_global_prompt" in clip)
    if isinstance(raw, list):
        seen: set[str] = set()
        for value in raw:
            key = str(value or "").strip()
            if key == "ai":
                key = "detailed_description"
            if key not in _PROMPT_PART_KEY_SET or key in seen:
                continue
            seen.add(key)
        if migrate:
            has_new = ("clip" in seen) or ("detailed_description" in seen)
            if not has_new:
                seen.add("clip")
                if clip.get("use_ai_prompt", True) is not False:
                    seen.add("detailed_description")
            else:
                if "use_ai_prompt" in clip:
                    if clip.get("use_ai_prompt") is False:
                        seen.discard("detailed_description")
                    else:
                        seen.add("detailed_description")
            if "use_global_prompt" in clip:
                if clip.get("use_global_prompt"):
                    seen.add("global")
                else:
                    seen.discard("global")
        return [k for k in _PROMPT_PART_KEYS if k in seen]
    out: list[str] = []
    if clip.get("use_global_prompt", True) is not False:
        out.append("global")
    out.append("clip")
    if clip.get("use_ai_prompt", True) is not False:
        out.append("detailed_description")
    return out


class CAP_DataJsonClipParser:
    """Parse Timeline Editor data_json and extract a clip by index."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "data_json": ("STRING", {"default": "", "multiline": True}),
                "index": ("INT", {"default": 0, "min": 0, "max": 9999, "step": 1}),
                "trim_offset": ("INT", {"default": 1, "min": 0, "max": 60, "step": 1,
                                        "tooltip": "Audio trim offset (seconds); end time = clip_end_ms + trim_offset x 1000"}),
                "seq_name_mode": (
                    ["from_start", "index"],
                    {
                        "default": "from_start",
                        "tooltip": "Frame-sequence video filename suffix: from_start = FROM_... label, index = 4-digit index",
                    },
                ),
            },
        }

    RETURN_TYPES = ("AUDIO", "INT", "IMAGE", "IMAGE", "STRING", "STRING", "IMAGE", "STRING", "STRING", "STRING", "BOOLEAN", "STRING", "BOOLEAN", "BOOLEAN", "INT")
    RETURN_NAMES = (
        "audio",
        "frame_count",
        "first_frame",
        "last_frame",
        "prompt",
        "seq_filename_prefix",
        "images",
        "clip_role",
        "model_type",
        "clip_json",
        "second_sample",
        "output_video",
        "save_latent",
        "load_context",
        "seed",
    )
    FUNCTION = "execute"
    CATEGORY = "Capricorncd/Timeline"
    DESCRIPTION = (
        "Parse data_json from Timeline Editor and extract a clip by index. "
        "Outputs the clip audio segment, frame count, first/last keyframe images, prompt, "
        "seq_filename_prefix "
        "(run_timestamp/from_start or run_timestamp/index) for Seq To Video, "
        "images (all clip images in editor order as one IMAGE batch), "
        "clip_role, model_type (STRING), clip_json (self-contained clip with resolved "
        "image/video file paths and embedded materials), second_sample, output_video "
        "(CapTimelineEditor-specified save path when enabled), save_latent "
        "(whether to run H3 Motion Context Save Latent for this clip), and "
        "load_context (true when clip h3_motion_context_length > 0), and the Clip seed."
    )

    @classmethod
    def IS_CHANGED(cls, data_json, index, trim_offset, seq_name_mode="from_start"):
        return (data_json, index, trim_offset, seq_name_mode)

    def _load_waveform(self, audio_path: str):
        audio_path = os.path.normpath(str(audio_path or ""))
        from comfy_extras.nodes_audio import load
        try:
            return load(audio_path)
        except Exception:
            import torchaudio
            return torchaudio.load(audio_path)

    def _pack(self, waveform, sample_rate):
        if waveform.dim() == 2:
            waveform = waveform.unsqueeze(0)
        elif waveform.dim() == 3 and waveform.shape[0] != 1:
            waveform = waveform[:1]
        return {"waveform": waveform, "sample_rate": int(sample_rate)}

    def _trim(self, waveform, sample_rate, start_ms: int, end_ms: int):
        n = waveform.shape[-1]
        s = max(0, min(int(round(start_ms / 1000 * sample_rate)), max(0, n - 1)))
        e = max(s + 1, min(int(round(end_ms / 1000 * sample_rate)), n))
        result = waveform[..., s:e]
        if result.shape[-1] == 0:
            shape = list(waveform.shape[:-1]) + [1]
            result = torch.zeros(shape, dtype=waveform.dtype, device=waveform.device)
        return self._pack(result, sample_rate)

    def _resample_waveform(self, waveform, sample_rate, target_sample_rate):
        if sample_rate == target_sample_rate:
            return waveform
        try:
            import torchaudio.functional as AF
            if waveform.dim() == 3:
                return AF.resample(waveform.squeeze(0), sample_rate, target_sample_rate).unsqueeze(0)
            return AF.resample(waveform, sample_rate, target_sample_rate)
        except Exception:
            return waveform

    def _ensure_stereo_batch(self, waveform):
        if waveform.dim() == 2:
            waveform = waveform.unsqueeze(0)
        if waveform.shape[1] == 1:
            return waveform.repeat(1, 2, 1)
        if waveform.shape[1] > 2:
            return waveform[:, :2]
        return waveform

    def _silent_audio(self, sample_rate: int = 44100, duration_ms: int = 1000):
        n = max(1, int(round(duration_ms / 1000 * sample_rate)))
        return self._pack(torch.zeros(1, 2, n), sample_rate)

    def _load_image(self, path: str) -> torch.Tensor | None:
        if not path or not os.path.isfile(path):
            return None
        try:
            img = Image.open(path).convert("RGB")
        except Exception:
            return None
        arr = np.array(img).astype(np.float32) / 255.0
        return torch.from_numpy(arr).unsqueeze(0)

    def _load_reference_image(self, ref, materials):
        image = self._load_image(self._ref_file(ref, materials))
        row = materials.get(self._ref_id(ref), {})
        flip = ref.get("flip_horizontal", row.get("flip_horizontal")) if isinstance(ref, dict) else row.get("flip_horizontal")
        return image.flip([2]) if image is not None and flip is True else image

    def _match_image_size(self, image: torch.Tensor, height: int, width: int) -> torch.Tensor:
        if image.shape[1] == height and image.shape[2] == width:
            return image
        nchw = image.permute(0, 3, 1, 2)
        nchw = torch.nn.functional.interpolate(
            nchw, size=(height, width), mode="bilinear", align_corners=False,
        )
        return nchw.permute(0, 2, 3, 1)

    def _load_images_batch(self, refs, materials: dict, blank: torch.Tensor) -> torch.Tensor:
        frames = []
        for ref in refs:
            img = self._load_reference_image(ref, materials)
            if img is not None:
                frames.append(img)
        if not frames:
            return blank
        height, width = int(frames[0].shape[1]), int(frames[0].shape[2])
        aligned = [self._match_image_size(frame, height, width) for frame in frames]
        return torch.cat(aligned, dim=0)

    def _clip_prompt_includes(self, clip: dict) -> list[str]:
        return _clip_prompt_includes(clip)

    def _strip_comment_lines(self, text: str) -> str:
        return strip_comment_lines(text)

    def _normalize_prompt_concat_order(self, raw) -> list[str]:
        return _normalize_prompt_concat_order(raw)

    def _timeline_prompt_includes(self, clip: dict) -> list[str]:
        raw = clip.get("prompt_includes")
        values = raw if isinstance(raw, list) else ["clip"]
        out = []
        for value in values:
            key = "clip" if str(value) in {"ai", "detailed_description"} else (
                "resource" if str(value) == "media" else str(value)
            )
            if key in {"clip", "resource"} and key not in out:
                out.append(key)
        return out

    def _compose_prompt(self, clip: dict, global_prompt: str, materials: dict | None = None,
                        *, style_prompt: str = "", non_diegetic_music: str = "",
                        negative_prompt: str = "", prompt_concat_order=None,
                        prepend_prompt: str | None = None, append_prompt: str | None = None) -> str:
        timeline = prepend_prompt is not None or append_prompt is not None
        generated = clip.get("auto_prompt") and clip.get("h3_generated_prompt")
        if generated:
            prompt = strip_comment_lines(generated).strip()
        elif timeline:
            includes = self._timeline_prompt_includes(clip)
            parts = [
                prepend_prompt if clip.get("use_prepend_prompt", True) is not False else "",
                clip.get("prompt") if "clip" in includes else "",
                append_prompt if clip.get("use_append_prompt", True) is not False else "",
            ]
            clean = (self._strip_comment_lines(part or "").strip() for part in parts)
            prompt = "\n\n".join(part for part in clean if part)
        else:
            prompt = self._compose_legacy_prompt(clip, global_prompt, materials, style_prompt,
                                                 non_diegetic_music, negative_prompt, prompt_concat_order)
        if clip.get("clip_role") == "first_last":
            prompt = strip_frame_markers(prompt)
        if clip.get("agent") == "Bernini":
            prompt = strip_video_markers(prompt)
        if "@" not in prompt or materials is None:
            return prompt
        includes = self._timeline_prompt_includes(clip) if timeline else clip.get("prompt_includes") or []
        return self._resolve_prompt_mentions(prompt, clip, materials, automatic="resource" in includes)

    def _resolve_prompt_mentions(self, prompt, clip, materials, *, automatic=False):
        # Standalone Clip JSON can carry the image directly on the reference.
        rows = {}
        images = []
        for key in ("images", "videos", "audios"):
            for ref in self._ref_list(clip.get(key)):
                if isinstance(ref, dict) and ref.get("enabled") is False:
                    continue
                mid = self._ref_id(ref)
                row = materials.get(mid, ref)
                if not isinstance(row, dict):
                    continue
                if key == "images":
                    images.append(row)
                # A mixed reference still has a separate description for each original @name.
                for name, text in (row.get("prompt_descriptions") or {}).items():
                    rows[("alias", name)] = dict(name=name, setting_description=text, kind=row["kind"])
                if isinstance(ref, dict) and ref.get("use_prompt") is False:
                    row = dict(row, use_prompt=False)
                rows[mid or row.get("file") or row.get("name")] = row

        # Background runs can have only the file reference. Read its metadata lazily
        # and never merge an old embedded description into the edited timeline text.
        def description_for(row):
            description = str(row.get("setting_description") or "").strip()
            if description or not row.get("file"):
                return description
            path = self._resolved_material_path(row.get("id") or row["file"], rows, row["file"])
            return read_asset_metadata(path, row.get("kind", "image"))["description"] if os.path.isfile(path) else ""

        prompt = append_subject_descriptions(prompt, rows.values(), automatic=automatic, description_for=description_for)
        if clip.get("agent") == "Bernini":
            return compile_bernini_mentions(prompt, images)
        return prompt

    def _compose_legacy_prompt(self, clip, global_prompt, materials, style_prompt, non_diegetic_music,
                               negative_prompt, prompt_concat_order):
        includes = set(self._clip_prompt_includes(clip))
        order = self._normalize_prompt_concat_order(prompt_concat_order)
        materials = materials if isinstance(materials, dict) else {}
        media_parts = []
        refs = self._ref_list(clip.get("images")) + self._ref_list(clip.get("videos"))
        for ref in refs:
            if isinstance(ref, dict) and ref.get("use_prompt") is False:
                continue
            mid = self._ref_id(ref)
            row = materials.get(mid) if mid else None
            text = self._strip_comment_lines(row.get("setting_description") or "").strip() if isinstance(row, dict) else ""
            if text:
                media_parts.append(text)
        texts = {
            "global": self._strip_comment_lines(global_prompt).strip(),
            "style": self._strip_comment_lines(style_prompt).strip(),
            "clip": self._strip_comment_lines(clip.get("prompt") or "").strip(),
            "detailed_description": self._strip_comment_lines(
                clip.get("detailed_description") or clip.get("ai_prompt") or ""
            ).strip(),
            "media": "\n\n".join(media_parts),
            "non_diegetic_music": self._strip_comment_lines(non_diegetic_music).strip(),
            "negative": self._strip_comment_lines(negative_prompt).strip(),
        }
        return "\n\n".join(texts[key] for key in order if key in includes and texts.get(key))

    def _ref_id(self, ref) -> str:
        if isinstance(ref, dict):
            return str(ref.get("id") or "").strip()
        return str(ref or "").strip()

    def _frame_count(self, start_ms: int, end_ms: int, fps: float) -> int:
        duration_ms = max(0, int(end_ms) - int(start_ms))
        if duration_ms <= 0:
            return 1
        return max(1, int(round(duration_ms * fps / 1000)))

    def _from_tag(self, start_ms: int, frame_count: int, fps: float) -> str:
        """Filename tag: FROM_MMSS_ff_frames or FROM_HHMMSS_ff_frames (>=1h).

        Negative start_ms (head-extend before 0) uses FROM_N… .
        """
        fps_i = max(1, int(round(float(fps) or 24)))
        ms = int(start_ms)
        neg = ms < 0
        ms = abs(ms)
        total_frames = int(round(ms * fps_i / 1000))
        frames = total_frames % fps_i
        total_seconds = total_frames // fps_i
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60
        frame_digits = max(2, len(str(fps_i - 1)))
        frame_part = f"{frames:0{frame_digits}d}"
        if hours > 0:
            clock = f"{hours:02d}{minutes:02d}{seconds:02d}"
        else:
            clock = f"{minutes:02d}{seconds:02d}"
        head = "FROM_N" if neg else "FROM_"
        return f"{head}{clock}_{frame_part}_{max(1, int(frame_count))}"

    def _resolve_file_path(self, file_ref, location: str = "assets", assets_dir: str = "") -> str:
        return resolve_media_path(str(file_ref or ""), assets_dir=assets_dir, location=location)

    def _uses_master_audio(self, data: dict, clip: dict) -> bool:
        if clip.get("audios") is not None:
            return False
        return bool(str(data.get("audio_path") or "").strip())

    def _clip_audio_from_master(self, data: dict, clip: dict, trim_offset: int):
        trim_start_ms = int(data.get("trim_start_ms", 0))
        audio_path = str(data.get("audio_path", "") or "")
        clip_start_ms = int(clip.get("start_ms", 0))
        clip_end_ms = int(clip.get("end_ms", clip_start_ms))
        abs_start_ms = trim_start_ms + clip_start_ms
        abs_end_ms = trim_start_ms + max(clip_end_ms, clip_start_ms + 1) + int(trim_offset) * 1000
        duration_ms = max(1, clip_end_ms - clip_start_ms + int(trim_offset) * 1000)

        if audio_path and os.path.isfile(audio_path):
            waveform, sample_rate = self._load_waveform(audio_path)
            return self._trim(waveform, sample_rate, abs_start_ms, abs_end_ms)
        return self._silent_audio(44100, duration_ms)

    def _clip_audio_from_audios(self, clip: dict, trim_offset: int, sample_rate: int = 44100, materials: dict | None = None):
        clip_start_ms = int(clip.get("start_ms", 0))
        clip_end_ms = int(clip.get("end_ms", clip_start_ms))
        clip_duration_ms = max(1, clip_end_ms - clip_start_ms)
        output_ms = clip_duration_ms + int(trim_offset) * 1000
        n_out = max(1, int(round(output_ms / 1000 * sample_rate)))

        rows = clip.get("audios")
        if not isinstance(rows, list) or not rows:
            return self._silent_audio(sample_rate, output_ms)

        mixed = torch.zeros(1, 2, n_out)
        used = False
        materials = materials if isinstance(materials, dict) else {}

        for row in rows:
            if not isinstance(row, dict):
                continue
            path = os.path.normpath(self._audio_row_path(row, materials))
            if not path or not os.path.isfile(path):
                continue

            src_start = max(0, int(row.get("source_start_ms", 0) or 0))
            src_end = max(src_start + 1, int(row.get("source_end_ms", src_start) or src_start))
            offset_ms = max(0, int(row.get("clip_offset_ms", 0) or 0))
            slice_ms = src_end - src_start
            if trim_offset and offset_ms + slice_ms >= clip_duration_ms - 1:
                src_end += int(trim_offset) * 1000

            try:
                waveform, sr = self._load_waveform(path)
            except Exception:
                continue
            if sr != sample_rate:
                waveform = self._resample_waveform(waveform, sr, sample_rate)
            seg = self._trim(waveform, sample_rate, src_start, src_end)["waveform"]
            seg = self._ensure_stereo_batch(seg)
            seg = apply_volume_points(seg, sample_rate, src_start, row.get("volume_points"))
            rate = playback_rate(row.get("playback_rate"))
            if rate != 1:
                seg = self._resample_waveform(seg, round(sample_rate * rate), sample_rate)
            if seg.shape[1] != mixed.shape[1]:
                seg = seg.repeat(1, mixed.shape[1], 1) if seg.shape[1] == 1 else seg[:, :mixed.shape[1]]

            pos = max(0, int(round(offset_ms / 1000 * sample_rate)))
            seg_len = min(seg.shape[-1], n_out - pos)
            if seg_len <= 0:
                continue
            mixed[..., pos:pos + seg_len] += seg[..., :seg_len]
            used = True

        if not used:
            return self._silent_audio(sample_rate, output_ms)
        return self._pack(mixed, sample_rate)

    def _seq_filename_prefix(self, run_timestamp: str, from_start: str, index: int, mode: str) -> str:
        """Build Seq-To-Video filename_prefix: run_timestamp/from_start or run_timestamp/index."""
        mode = str(mode or "from_start").strip().lower()
        if mode == "index":
            leaf = f"{max(0, int(index)):04d}"
        else:
            leaf = str(from_start or "").strip() or f"{max(0, int(index)):04d}"
        prefix = str(run_timestamp or "").strip().replace("\\", "/").strip("/")
        if prefix:
            return f"{prefix}/{leaf}"
        return leaf

    def _materials_by_id(self, data: dict) -> dict:
        out = {}
        rows = data.get("materials") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return out
        try:
            schema_version = int(data.get("schema_version", 1) or 1)
        except (TypeError, ValueError):
            schema_version = 1
        for row in rows:
            if not isinstance(row, dict):
                continue
            row = dict(row)
            if schema_version < 4 and not str(row.get("setting_description") or "").strip() and str(row.get("prompt") or "").strip():
                row["setting_description"] = str(row["prompt"])
            mid = str(row.get("id") or "").strip()
            if mid:
                out[mid] = row
        return out

    def _ref_list(self, value) -> list:
        if value is None or value == "":
            return []
        if isinstance(value, list):
            return value
        return [value]

    def _ref_file(self, ref, materials: dict) -> str:
        if isinstance(ref, dict):
            path = str(ref.get("file") or "").strip()
            mid = str(ref.get("id") or "").strip()
            if not path and mid and mid in materials:
                path = str(materials[mid].get("file") or "").strip()
            return path
        s = str(ref or "").strip()
        if not s:
            return ""
        if s in materials:
            return str(materials[s].get("file") or "").strip()
        return s

    def _audio_row_path(self, row: dict, materials: dict) -> str:
        mid = str(row.get("id") or "").strip()
        mat = materials.get(mid) if mid else None
        location = "input"
        if isinstance(mat, dict):
            path = str(mat.get("file") or "").strip()
            location = str(mat.get("location") or row.get("location") or "input")
            if path:
                return self._resolve_file_path(path, location)
        path = str(row.get("file") or "").strip()
        if path in materials:
            mat = materials[path]
            return self._resolve_file_path(
                str(mat.get("file") or path),
                str(mat.get("location") or row.get("location") or "input"),
            )
        return self._resolve_file_path(path, str(row.get("location") or "assets"))

    def _first_loadable_image(self, refs, materials: dict):
        for ref in refs:
            img = self._load_reference_image(ref, materials)
            if img is not None:
                return img
        return None

    def _infer_kind(self, path: str, row: dict | None = None) -> str:
        kind = str((row or {}).get("kind") or "").lower()
        if kind in ("image", "video", "audio"):
            return kind
        ext = os.path.splitext(path or "")[1].lower()
        if ext in VIDEO_EXTENSIONS:
            return "video"
        if ext in AUDIO_EXTENSIONS:
            return "audio"
        return "image"

    def _resolved_material_path(self, mid: str, materials: dict, fallback: str = "") -> str:
        mat = materials.get(mid) if mid else None
        path = ""
        location = "input"
        if isinstance(mat, dict):
            path = str(mat.get("file") or "").strip()
            location = str(mat.get("location") or "input")
        if not path:
            path = str(fallback or "").strip()
        if not path:
            return ""
        if os.path.isabs(path) and os.path.isfile(path):
            return os.path.normpath(path)
        resolved = self._resolve_file_path(path, location)
        return os.path.normpath(resolved) if resolved else os.path.normpath(path)

    def _visual_ref_entry(self, ref, materials: dict) -> dict | None:
        mid = self._ref_id(ref)
        mat = materials.get(mid) if mid else None
        if not isinstance(mat, dict):
            mat = {}
        path = self._resolved_material_path(mid, materials, self._ref_file(ref, materials))
        if not path and isinstance(ref, dict):
            path = str(ref.get("file") or "").strip()
        if not path:
            return None
        kind = self._infer_kind(path, mat)
        entry = {
            "id": mid,
            "file": path,
            "kind": kind,
        }
        for key in ("name", "prompt", "media_type", "tags", "location", "stars", "video_trim", "grid_panels", "flip_horizontal"):
            if key in mat:
                entry[key] = copy.deepcopy(mat[key])
        return entry

    def _build_clip_json(self, clip: dict, materials: dict, *, fps: float = 24.0,
                         global_prompt: str = "", style_prompt: str = "",
                         non_diegetic_music: str = "", negative_prompt: str = "",
                         prompt_concat_order=None, prepend_prompt: str | None = None,
                         append_prompt: str | None = None, previous_output_video: str = "") -> str:
        """Self-contained clip JSON: images/videos with absolute paths + embedded materials."""
        out = copy.deepcopy(clip) if isinstance(clip, dict) else {}
        # Carry project-level fields so clip_json alone is enough for MiniMaxH3 etc.
        out["fps"] = float(fps)
        out["previous_output_video"] = str(previous_output_video or "").strip().replace("\\", "/")
        if prepend_prompt is not None or append_prompt is not None:
            out["prepend_prompt"] = prepend_prompt if isinstance(prepend_prompt, str) else ""
            out["append_prompt"] = append_prompt if isinstance(append_prompt, str) else ""
            for key in ("global_prompt", "style_prompt", "non_diegetic_music", "negative_prompt"):
                out.pop(key, None)
        else:
            out["global_prompt"] = global_prompt if isinstance(global_prompt, str) else ""
            out["style_prompt"] = style_prompt if isinstance(style_prompt, str) else ""
            out["non_diegetic_music"] = non_diegetic_music if isinstance(non_diegetic_music, str) else ""
            out["negative_prompt"] = negative_prompt if isinstance(negative_prompt, str) else ""
        includes = self._clip_prompt_includes(out)
        if prepend_prompt is not None or append_prompt is not None:
            includes = self._timeline_prompt_includes(out)
            out.pop("detailed_description", None)
            out.pop("ai_prompt", None)
            out.pop("prompt_concat_order", None)
        else:
            out["prompt_concat_order"] = self._normalize_prompt_concat_order(prompt_concat_order)
        out["prompt_includes"] = includes
        images = []
        videos = []
        used_ids: list[str] = []
        seen_ids: set[str] = set()

        def _remember(mid: str):
            mid = str(mid or "").strip()
            if mid and mid not in seen_ids and mid in materials:
                seen_ids.add(mid)
                used_ids.append(mid)

        for ref in self._ref_list(out.get("images")):
            entry = self._visual_ref_entry(ref, materials)
            if entry is None:
                continue
            if isinstance(ref, dict) and ref.get("use_prompt") is False:
                entry["use_prompt"] = False
            _remember(entry.get("id"))
            if entry.get("kind") == "video":
                videos.append(entry)
            else:
                images.append(entry)

        # Legacy clips use start_image / end_image absolute paths.
        if not images and not videos:
            for key in ("start_image", "end_image"):
                path = str(out.get(key) or "").strip()
                if not path:
                    continue
                path = os.path.normpath(path)
                images.append({
                    "file": path,
                    "kind": self._infer_kind(path),
                })

        out["images"] = images
        out["videos"] = videos
        if out.get("agent") == "Bernini":
            for key in ("prompt", "prepend_prompt", "append_prompt"):
                if "@" in (out.get(key) or ""):
                    out[key] = self._resolve_prompt_mentions(out[key], out, materials)

        audio_rows = []
        for row in out.get("audios") if isinstance(out.get("audios"), list) else []:
            if not isinstance(row, dict):
                continue
            item = copy.deepcopy(row)
            mid = str(item.get("id") or "").strip()
            path = self._audio_row_path(item, materials)
            if path:
                item["file"] = os.path.normpath(path)
            _remember(mid)
            audio_rows.append(item)
        if "audios" in out or audio_rows:
            out["audios"] = audio_rows

        materials_out = []
        for mid in used_ids:
            mat = materials.get(mid)
            if not isinstance(mat, dict):
                continue
            row = copy.deepcopy(mat)
            path = self._resolved_material_path(mid, materials, str(row.get("file") or ""))
            if path:
                row["file"] = path
            materials_out.append(row)
        out["materials"] = materials_out
        return json.dumps(out, ensure_ascii=False)

    def execute(self, data_json: str, index: int, trim_offset: int = 1, seq_name_mode: str = "from_start"):
        try:
            data = json.loads(data_json or "{}")
        except json.JSONDecodeError:
            data = {}
        if not isinstance(data, dict):
            data = {}

        clips = data.get("clips", [])
        if not isinstance(clips, list):
            clips = []

        fps = max(1.0, float(data.get("fps", 24.0)))
        global_prompt = data.get("global_prompt", "")
        style_prompt = data.get("style_prompt", "")
        non_diegetic_music = data.get("non_diegetic_music", "")
        negative_prompt = data.get("negative_prompt", "")
        fixed_prompts = any(key in data for key in (
            "prepend_prompt", "append_prompt", "prefix_prompt", "prompt_prefix", "suffix_prompt", "prompt_suffix",
        ))
        prepend_prompt = (
            data.get("prepend_prompt") or data.get("prefix_prompt") or data.get("prompt_prefix") or ""
        ) if fixed_prompts else None
        append_prompt = (
            data.get("append_prompt") or data.get("suffix_prompt") or data.get("prompt_suffix") or ""
        ) if fixed_prompts else None
        prompt_concat_order = data.get("prompt_concat_order")
        run_timestamp = str(data.get("run_timestamp") or data.get("run_prefix") or "").strip()
        materials = self._materials_by_id(data)
        clip = clips[index] if clips and 0 <= index < len(clips) else {}
        if not isinstance(clip, dict):
            clip = {}

        frames_bound = clip.get("agent") == "Bernini" and "first_frame_media_id" in clip
        if clip.get("clip_role") == "first_last" and not frames_bound:
            clip = resolve_frame_mentions(clip, materials, prepend_prompt, append_prompt)

        # Prefer source_clip_id (timeline id); runtime rows use id=runtime_XXXX.
        timeline_clip_id = str(
            clip.get("source_clip_id") or clip.get("id") or ""
        ).strip()
        if timeline_clip_id:
            notify_timeline(
                EVENT_CLIP_RUNNING,
                clip_id=timeline_clip_id,
                index=int(index),
            )

        clip_start_ms = int(clip.get("start_ms", 0) or 0)
        clip_end_ms = int(clip.get("end_ms", clip_start_ms) or clip_start_ms)
        frame_count = self._frame_count(clip_start_ms, clip_end_ms, fps)
        prompt = self._compose_prompt(
            clip,
            global_prompt,
            materials,
            style_prompt=style_prompt,
            non_diegetic_music=non_diegetic_music,
            negative_prompt=negative_prompt,
            prompt_concat_order=prompt_concat_order,
            prepend_prompt=prepend_prompt,
            append_prompt=append_prompt,
        )
        second_sample = bool(clip.get("second_sample", False))
        save_latent = bool(clip.get("save_latent", False))
        try:
            h3_ctx_len = int(round(float(clip.get("h3_motion_context_length", 0) or 0)))
        except (TypeError, ValueError):
            h3_ctx_len = 0
        load_context = int(clip["h3_timing"]["context_frames"]) > 0 if clip.get("h3_timing") else h3_ctx_len > 0
        try:
            seed = max(-1, int(clip.get("seed", -1)))
        except (TypeError, ValueError):
            seed = -1

        if clip.get("h3_timing"):
            frame_count = int(clip["h3_timing"]["raw_frames"])

        from_start = self._from_tag(clip_start_ms, frame_count, fps)
        seq_filename_prefix = self._seq_filename_prefix(run_timestamp, from_start, index, seq_name_mode)

        if self._uses_master_audio(data, clip):
            audio_out = self._clip_audio_from_master(data, clip, trim_offset)
        else:
            audio_out = self._clip_audio_from_audios(clip, trim_offset, materials=materials)

        blank = torch.zeros(1, 64, 64, 3)
        refs = self._ref_list(clip.get("images"))
        if not refs:
            refs = self._ref_list(clip.get("start_image")) + self._ref_list(clip.get("end_image"))
        first_refs, last_refs = refs, list(reversed(refs))
        if clip.get("clip_role") == "first_last":
            anchors = clip.get("anchor_image_ids")
            frame_refs = refs if anchors is None else [ref for ref in refs if self._ref_id(ref) in anchors]
            last_id = clip.get("last_frame_media_id")
            if last_id:
                last_refs = [ref for ref in frame_refs if self._ref_id(ref) == last_id]
                first_refs = [ref for ref in frame_refs if self._ref_id(ref) != last_id]
                if clip.get("first_frame_media_id") == last_id:
                    first_refs = last_refs
            elif anchors is not None:
                first_refs, last_refs = frame_refs[:1], frame_refs[1:2]
        first_frame = self._first_loadable_image(first_refs, materials)
        last_frame = self._first_loadable_image(last_refs, materials)
        if first_frame is None:
            first_frame = blank
        if last_frame is None:
            last_frame = blank
        images = self._load_images_batch(refs, materials, blank)
        clip_role = str(clip.get("clip_role") or "multi_ref").strip() or "multi_ref"
        model_type = str(clip.get("agent") or "MiniMaxH3").strip() or "MiniMaxH3"
        clip_json = self._build_clip_json(
            clip,
            materials,
            fps=fps,
            global_prompt=global_prompt,
            style_prompt=style_prompt,
            non_diegetic_music=non_diegetic_music,
            negative_prompt=negative_prompt,
            prompt_concat_order=prompt_concat_order,
            prepend_prompt=prepend_prompt,
            append_prompt=append_prompt,
            previous_output_video=clip.get("previous_output_video") or (clips[index - 1].get("output_video", "") if 0 < index < len(clips) and isinstance(clips[index - 1], dict) else ""),
        )
        output_video = str(clip.get("output_video") or "").strip().replace("\\", "/")

        return (
            audio_out,
            frame_count,
            first_frame,
            last_frame,
            prompt,
            seq_filename_prefix,
            images,
            clip_role,
            model_type,
            clip_json,
            second_sample,
            output_video,
            save_latent,
            load_context,
            seed,
        )


NODE_CLASS_MAPPINGS = {"CAP_DataJsonClipParser": CAP_DataJsonClipParser}
NODE_DISPLAY_NAME_MAPPINGS = {"CAP_DataJsonClipParser": "Data Json Clip Parser"}
