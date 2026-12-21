# Copyright (c) 2026 capricorncd
# SPDX-License-Identifier: Apache-2.0
# See ../LICENSE for the full license text.

"""Compose Timeline Editor director output, media, subtitles and audio into one MP4."""

from __future__ import annotations

import base64
import datetime
import io
import logging
import os
import re
import shutil
import tempfile
from typing import Any

import folder_paths
from PIL import Image, ImageFilter

from .audio_envelope import normalize_volume_points, volume_points_filter
from .media_speed import playback_rate, audio_speed_filter
from .portrait_filters import collect_filters, sharpen_kernel, write_lut
from .video_effects import video_effect_filter
from .clip_adjustments import active_adjustments, adjustment_filters, grain_vignette_filter
from .compose_stream_copy import stream_copy_plan, copy_segments
from .cap_i18n import get_last_known_lang, t as _t
from .cap_compose_clip_videos import _probe_has_audio, _run_ffmpeg
from .cap_seq_to_video import _ffmpeg_path
from .cap_timeline_project_io import _safe_name
from .cap_watermark import resolve_font_path
from .timecode import resolve_media_path

log = logging.getLogger(__name__)


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _ms(value: Any, default: int = 0) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def _clip_volume(value: Any) -> float:
    try:
        return max(0.0, min(5.0, float(value)))
    except (TypeError, ValueError):
        return 1.0


def _resolve_output_video(rel: str) -> str:
    from .cap_timeline_project_io import _norm_generated_file

    rel = _norm_generated_file(rel)
    if not rel:
        return ""
    root = os.path.abspath(folder_paths.get_output_directory())
    path = os.path.abspath(os.path.join(root, *rel.split("/")))
    if path != root and not path.startswith(root + os.sep):
        raise ValueError(_t("invalid_generated_video_path", get_last_known_lang(), path=rel))
    return path if os.path.isfile(path) else ""


def _media_by_id(project: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for row in _as_list(project.get("media")):
        if not isinstance(row, dict):
            continue
        mid = str(row.get("id") or "").strip()
        if mid:
            out[mid] = row
    return out


def _clip_audio_file(clip: dict, media_map: dict[str, dict]) -> str:
    for mid in _as_list(clip.get("media_ids")):
        row = media_map.get(str(mid or ""))
        if isinstance(row, dict) and str(row.get("kind") or "").lower() == "audio":
            file = str(row.get("file") or "").strip()
            if file:
                return file
    source = _as_dict(clip.get("source"))
    file = str(source.get("file") or clip.get("audio_file") or "").strip()
    return file


def _even_dim(value: int) -> int:
    value = max(16, int(value))
    return value if value % 2 == 0 else value - 1


def _compose_size(width: int, height: int, resolution: str) -> tuple[int, int]:
    short_sides = {"720p": 720, "1080p": 1080, "2k": 1440}
    if resolution == "project":
        return _even_dim(width), _even_dim(height)
    if resolution not in short_sides:
        raise ValueError(f"Unsupported output resolution: {resolution}")
    scale = short_sides[resolution] / min(width, height)
    return _even_dim(round(width * scale)), _even_dim(round(height * scale))


def _collect_plan(
    project: dict,
    output_resolution: str = "project",
) -> dict:
    settings = _as_dict(project.get("settings"))
    width = max(16, int(settings.get("width") or 1344))
    height = max(16, int(settings.get("height") or 768))
    fps = max(1.0, float(settings.get("fps") or 24.0))
    media_map = _media_by_id(project)

    tracks = [t for t in _as_list(project.get("tracks")) if isinstance(t, dict)]
    tracks.sort(key=lambda t: int(t.get("order", 0) or 0))

    video_segs: list[dict] = []
    audio_segs: list[dict] = []
    subtitle_segs: list[dict] = []
    end_ms = 0

    for paint_order, track in enumerate(reversed(tracks)):
        track_type = str(track.get("type") or "").lower()
        for clip in _as_list(track.get("clips")):
            if isinstance(clip, dict) and clip.get("enabled", True) is not False:
                end_ms = max(end_ms, _ms(clip.get("start_ms")) + _ms(clip.get("duration_ms")))

        if track_type in ("subtitle", "text"):
            if track.get("visible", True) is False:
                continue
            track_style = _as_dict(track.get("subtitle_style"))
            for clip in _as_list(track.get("clips")):
                if not isinstance(clip, dict) or clip.get("enabled", True) is False or clip.get("visible", True) is False:
                    continue
                text = str(clip.get("text") or clip.get("name") or "").strip()
                if not text:
                    continue
                start = _ms(clip.get("start_ms")) / 1000.0
                duration = max(1, _ms(clip.get("duration_ms"), 1)) / 1000.0
                subtitle_segs.append({
                    "paint_order": paint_order,
                    "id": clip.get("id"),
                    "text": text,
                    "start_sec": start,
                    "end_sec": start + duration,
                    "style": track_style or clip,
                })
            continue

        if track_type == "media":
            if track.get("visible", True) is False:
                continue
            for clip in _as_list(track.get("clips")):
                if not isinstance(clip, dict) or clip.get("enabled", True) is False or clip.get("visible", True) is False:
                    continue
                start_sec = _ms(clip.get("start_ms")) / 1000.0
                clip_duration = max(1, _ms(clip.get("duration_ms"), 1)) / 1000.0
                enabled_flags = _as_list(clip.get("media_enabled"))
                adjustments = active_adjustments(clip["color_adjustments"]) if clip.get("color_adjustments") else {}
                media_rows = []
                for media_index, media_id in enumerate(_as_list(clip.get("media_ids"))):
                    if media_index < len(enabled_flags) and enabled_flags[media_index] is False:
                        continue
                    media = media_map.get(str(media_id or ""))
                    if isinstance(media, dict) and str(media.get("kind") or "").lower() in ("image", "video"):
                        media_rows.append(media)
                media_duration = clip_duration / max(1, len(media_rows))
                source = _as_dict(clip.get("source"))
                for media_index, media in enumerate(media_rows):
                    kind = str(media.get("kind") or "image").lower()
                    file = str(media.get("file") or "").strip()
                    path = resolve_media_path(file, location="input")
                    if not path or not os.path.isfile(path):
                        key = "video_file_not_found" if kind == "video" else "image_file_not_found"
                        raise ValueError(_t(key, get_last_known_lang(), file=file))
                    segment_start = start_sec + media_index * media_duration
                    source_in = _ms(source.get("in_ms")) / 1000.0 if kind == "video" and len(media_rows) == 1 else 0.0
                    video_segs.append({
                        "paint_order": paint_order,
                        "path": path,
                        "kind": kind,
                        "layer": "media",
                        "color_adjustments": adjustments,
                        "playback_rate": playback_rate(clip.get("playback_rate")) if kind == "video" else 1.0,
                        "reverse_video": kind == "video" and clip.get("reverse_video") is True,
                        "opacity": max(0.0, min(1.0, float(clip.get("opacity", 1.0)))),
                        "flip_horizontal": clip.get("flip_horizontal") is True,
                        "scale": max(1.0, min(300.0, float(clip.get("media_scale", 100)))) / 100,
                        "offset_x": max(-100.0, min(100.0, float(clip.get("media_offset_x", 0)))) / 100,
                        "offset_y": max(-100.0, min(100.0, float(clip.get("media_offset_y", 0)))) / 100,
                        "start_sec": segment_start,
                        "duration_sec": media_duration,
                        "end_sec": segment_start + media_duration,
                        "source_in_sec": source_in,
                        "muted": kind != "video" or bool(track.get("muted")) or bool(clip.get("muted")),
                        "volume": _clip_volume(clip.get("volume", 1.0)),
                    })
                    end_ms = max(end_ms, round((segment_start + media_duration) * 1000))
            continue

        if track_type in ("director", "visual", "image", "video", ""):
            if track.get("visible", True) is False:
                continue
            for clip in _as_list(track.get("clips")):
                if not isinstance(clip, dict):
                    continue
                if clip.get("enabled", True) is False:
                    continue
                if clip.get("visible", True) is False:
                    continue
                start_sec = _ms(clip.get("start_ms")) / 1000.0
                clip_duration = max(1, _ms(clip.get("duration_ms"), 1)) / 1000.0
                # Saved rows follow subtrack order, top first; paint bottom first.
                adjustments = active_adjustments(clip["color_adjustments"]) if clip.get("color_adjustments") else {}
                for gen in reversed(_as_list(clip.get("generated_videos"))):
                    if not isinstance(gen, dict) or gen.get("enabled", True) is False:
                        continue
                    file = str(gen.get("file") or "").strip()
                    if not file:
                        continue
                    offset = max(0.0, float(gen.get("edit_start_sec") or 0))
                    source_in = max(0.0, float(gen.get("trim_in_sec") or 0))
                    rate = playback_rate(gen.get("playback_rate"))
                    duration = clip_duration - offset
                    source_end = gen.get("trim_out_sec") or gen.get("duration_sec")
                    if source_end is not None:
                        duration = min(duration, (float(source_end) - source_in) / rate)
                    if duration <= 0:
                        continue
                    reference = media_map.get(str(gen.get("media_id") or ""))
                    path = resolve_media_path(reference["file"], location="input") if reference and reference.get("kind") == "video" else _resolve_output_video(file)
                    if not path:
                        raise ValueError(_t("generated_video_not_found", get_last_known_lang(), file=file))
                    end_ms = max(end_ms, round((start_sec + clip_duration) * 1000))
                    video_segs.append({
                        "paint_order": paint_order,
                        "path": path,
                        "kind": "video",
                        "layer": "director",
                        "color_adjustments": adjustments,
                        "playback_rate": rate,
                        "flip_horizontal": gen.get("flip_horizontal") is True,
                        "scale": max(1.0, min(300.0, float(gen.get("media_scale", 100)))) / 100,
                        "offset_x": max(-100.0, min(100.0, float(gen.get("media_offset_x", 0)))) / 100,
                        "offset_y": max(-100.0, min(100.0, float(gen.get("media_offset_y", 0)))) / 100,
                        "start_sec": start_sec + offset,
                        "duration_sec": duration,
                        "end_sec": start_sec + offset + duration,
                        "source_in_sec": source_in,
                        "muted": bool(gen.get("muted")) or bool(track.get("muted")) or bool(clip.get("muted")),
                        "volume": _clip_volume(clip.get("volume", 1.0)) * _clip_volume(gen.get("volume", 1.0)),
                    })
                if not track.get("muted") and not clip.get("muted"):
                    for audio in _as_list(clip.get("gen_edit_audios")):
                        if not isinstance(audio, dict) or audio.get("muted") or audio.get("enabled") is False:
                            continue
                        offset = max(0.0, float(audio.get("edit_start_sec") or 0))
                        duration = min(float(audio.get("duration") or 0), clip_duration - offset)
                        if duration <= 0:
                            continue
                        file = str(audio.get("file") or "").strip()
                        path = resolve_media_path(file, location="input")
                        if not path or not os.path.isfile(path):
                            raise ValueError(_t("audio_file_not_found", get_last_known_lang(), file=file))
                        audio_segs.append({
                            "path": path,
                            "start_sec": start_sec + offset,
                            "duration_sec": duration,
                            "source_in_sec": max(0.0, float(audio.get("source_offset") or 0)),
                            "fade_in_sec": 0.0,
                            "fade_out_sec": 0.0,
                            "volume": _clip_volume(clip.get("volume", 1.0)) * _clip_volume(audio.get("volume", 1.0)),
                            "volume_points": normalize_volume_points(audio.get("volume_points")),
                        })
            continue

        if track_type == "voiceover":
            if track.get("muted"):
                continue
            for clip in _as_list(track.get("clips")):
                if not isinstance(clip, dict) or clip.get("enabled", True) is False:
                    continue
                start = _ms(clip.get("start_ms")) / 1000.0
                clip_duration = _ms(clip.get("duration_ms")) / 1000.0
                for audio in _as_list(clip.get("generated_audios")):
                    if not isinstance(audio, dict) or audio.get("enabled", True) is False or not audio.get("file"):
                        continue
                    offset = max(0.0, float(audio.get("edit_start_sec") or 0))
                    source_in = max(0.0, float(audio.get("trim_in_sec") or 0))
                    duration = clip_duration - offset
                    source_end = audio.get("trim_out_sec") or audio.get("duration_sec")
                    if source_end is not None:
                        duration = min(duration, float(source_end) - source_in)
                    if duration <= 0:
                        continue
                    file = str(audio["file"]).replace("\\", "/")
                    path = resolve_media_path(file, location="output" if "/" in file else "input")
                    if not path or not os.path.isfile(path):
                        raise ValueError(_t("audio_file_not_found", get_last_known_lang(), file=file))
                    fade_in = max(0.0, float(audio.get("fade_in_sec") or 0))
                    fade_out = max(0.0, float(audio.get("fade_out_sec") or 0))
                    scale = min(1.0, duration / (fade_in + fade_out)) if fade_in + fade_out else 1.0
                    audio_segs.append({
                        "path": path, "start_sec": start + offset, "duration_sec": duration,
                        "source_in_sec": source_in, "fade_in_sec": fade_in * scale, "fade_out_sec": fade_out * scale,
                        "volume": 0.0 if clip.get("muted") or audio.get("muted") else _clip_volume(clip.get("volume", 1.0)),
                        "volume_points": [], "playback_rate": 1.0,
                    })
            continue

        if track_type != "audio":
            continue
        if track.get("muted"):
            continue
        for clip in _as_list(track.get("clips")):
            if not isinstance(clip, dict):
                continue
            if clip.get("enabled", True) is False:
                continue
            if clip.get("muted"):
                continue
            file = _clip_audio_file(clip, media_map)
            if not file:
                continue
            path = resolve_media_path(file, location="input")
            if not path or not os.path.isfile(path):
                raise ValueError(_t("audio_file_not_found", get_last_known_lang(), file=file))
            start = _ms(clip.get("start_ms"))
            duration = max(1, _ms(clip.get("duration_ms"), 1))
            source = _as_dict(clip.get("source"))
            source_in = _ms(source.get("in_ms"))
            end = start + duration
            end_ms = max(end_ms, end)
            dur_sec = duration / 1000.0
            fade_in_sec = max(0.0, _ms(clip.get("fade_in_ms")) / 1000.0)
            fade_out_sec = max(0.0, _ms(clip.get("fade_out_ms")) / 1000.0)
            if fade_in_sec + fade_out_sec > dur_sec and (fade_in_sec + fade_out_sec) > 0:
                scale = dur_sec / (fade_in_sec + fade_out_sec)
                fade_in_sec *= scale
                fade_out_sec = max(0.0, dur_sec - fade_in_sec)
            audio_segs.append({
                "path": path,
                "start_sec": start / 1000.0,
                "duration_sec": dur_sec,
                "source_in_sec": source_in / 1000.0,
                "fade_in_sec": fade_in_sec,
                "fade_out_sec": fade_out_sec,
                "volume": _clip_volume(clip.get("volume", 1.0)),
                "volume_points": normalize_volume_points(clip.get("volume_points")),
                "playback_rate": playback_rate(clip.get("playback_rate")),
            })

    # Project milliseconds and source trim seconds must share the output frame grid.
    for seg in video_segs:
        start_frame = round(seg["start_sec"] * fps)
        end_frame = round(seg["end_sec"] * fps)
        seg["start_sec"] = start_frame / fps
        seg["end_sec"] = end_frame / fps
        seg["duration_sec"] = (end_frame - start_frame) / fps
        seg["source_in_sec"] = round(seg["source_in_sec"] * fps) / fps
    video_segs = [seg for seg in video_segs if seg["duration_sec"] > 0]

    width, height = _compose_size(width, height, output_resolution)

    return {
        "width": width,
        "height": height,
        "fps": fps,
        "total_sec": max(end_ms / 1000.0, 0.1),
        "video_segs": video_segs,
        "audio_segs": audio_segs,
        "subtitle_segs": subtitle_segs,
        "filter_segs": collect_filters(tracks, fps),
    }


def _escape_enable(start: float, end: float) -> str:
    return f"between(t\\,{start:.6f}\\,{end:.6f})"


_WM_POSITIONS = (
    "top-left", "top-right", "bottom-left", "bottom-right",
    "center", "top-center", "bottom-center",
)


def _clamp_margin(margin: dict, width: int, height: int) -> dict:
    m = _as_dict(margin)

    def clamp(value, limit):
        try:
            value = int(round(float(value)))
        except (TypeError, ValueError):
            value = 0
        return max(0, min(value, limit))

    return {
        "top": clamp(m.get("top", 0), height // 2),
        "bottom": clamp(m.get("bottom", 0), height // 2),
        "left": clamp(m.get("left", 0), width // 2),
        "right": clamp(m.get("right", 0), width // 2),
    }


def _overlay_xy(position: str, margin: dict) -> tuple[str, str]:
    t, r, b, l = margin["top"], margin["right"], margin["bottom"], margin["left"]
    table = {
        "top-left": (f"{l}", f"{t}"),
        "top-right": (f"main_w-overlay_w-{r}", f"{t}"),
        "bottom-left": (f"{l}", f"main_h-overlay_h-{b}"),
        "bottom-right": (f"main_w-overlay_w-{r}", f"main_h-overlay_h-{b}"),
        "center": ("(main_w-overlay_w)/2", "(main_h-overlay_h)/2"),
        "top-center": ("(main_w-overlay_w)/2", f"{t}"),
        "bottom-center": ("(main_w-overlay_w)/2", f"main_h-overlay_h-{b}"),
    }
    return table.get(position, table["bottom-right"])


def _render_text_watermark_png(text_cfg: dict, scale_pct: float) -> str:
    """Render the watermark text to a transparent PNG with Pillow and return
    its temp file path.

    Deliberately not using ffmpeg's own `drawtext` filter: on this class of
    Windows ffmpeg build (fontconfig + freetype + fribidi all compiled in),
    `drawtext` segfaults with a native access violation regardless of
    fontfile/config, which takes the whole compose down with it. Rendering
    the text ourselves and compositing it as a plain image sidesteps that
    entirely and reuses the same overlay path as an image watermark.
    """
    from PIL import Image, ImageDraw, ImageFont

    lines = str(text_cfg.get("content") or "").split("\n") or [""]
    try:
        font_size = max(1, round(float(text_cfg.get("fontSize", 32)) * scale_pct))
    except (TypeError, ValueError):
        font_size = max(1, round(32 * scale_pct))
    try:
        letter_spacing = round(float(
            text_cfg.get("letterSpacing", text_cfg.get("letter_spacing", 0)) or 0
        ) * scale_pct)
    except (TypeError, ValueError):
        letter_spacing = 0
    color = str(text_cfg.get("color") or "#ffffff").strip().lstrip("#") or "ffffff"
    if len(color) != 6:
        color = "ffffff"
    rgb = tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))

    font_path = resolve_font_path(text_cfg.get("fontPath") or "")
    font = ImageFont.truetype(font_path, font_size) if font_path else ImageFont.load_default()

    scratch = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    line_gap = max(2, round(font_size * 0.25))

    def _line_size(line: str) -> tuple[int, int, int, int]:
        sample = line if line else " "
        if not letter_spacing:
            return scratch.textbbox((0, 0), sample, font=font)
        chars = list(sample)
        max_top = 0
        max_bottom = 0
        width = 0
        for i, ch in enumerate(chars):
            box = scratch.textbbox((0, 0), ch, font=font)
            if i == 0:
                max_top = box[1]
                max_bottom = box[3]
            else:
                max_top = min(max_top, box[1])
                max_bottom = max(max_bottom, box[3])
            width += box[2] - box[0]
            if i < len(chars) - 1:
                width += letter_spacing
        return (0, max_top, width, max_bottom)

    boxes = [_line_size(line) for line in lines]
    width = max(1, max(b[2] - b[0] for b in boxes))
    height = max(1, sum(b[3] - b[1] for b in boxes) + line_gap * (len(lines) - 1))

    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    y = 0
    for line, box in zip(lines, boxes):
        sample = line if line else " "
        if not letter_spacing:
            draw.text((-box[0], y - box[1]), sample, font=font, fill=(*rgb, 255))
        else:
            x = 0
            for i, ch in enumerate(list(sample)):
                ch_box = scratch.textbbox((0, 0), ch, font=font)
                draw.text((x - ch_box[0], y - ch_box[1]), ch, font=font, fill=(*rgb, 255))
                x += (ch_box[2] - ch_box[0]) + (letter_spacing if i < len(sample) - 1 else 0)
        y += (box[3] - box[1]) + line_gap

    fd, path = tempfile.mkstemp(suffix=".png", prefix="cap_wm_text_")
    os.close(fd)
    img.save(path)
    return path


def _subtitle_rgba(value: str, opacity: float) -> tuple[int, int, int, int]:
    color = str(value or "").strip()
    hex_color = re.fullmatch(r"#([\da-f]{6})([\da-f]{2})?", color, re.I)
    if hex_color:
        rgb = tuple(int(hex_color[1][i:i + 2], 16) for i in (0, 2, 4))
        alpha = int(hex_color[2], 16) / 255 if hex_color[2] else 1
    else:
        rgba = re.fullmatch(r"rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d*\.?\d+)\s*\)", color, re.I)
        rgb = tuple(min(255, int(rgba[i])) for i in (1, 2, 3)) if rgba else (0, 0, 0)
        alpha = min(1, float(rgba[4])) if rgba else 1
    return (*rgb, round(255 * alpha * opacity))


def _render_subtitle_image(text: str, style: dict, font_path: str):
    from PIL import Image, ImageDraw, ImageFont

    try:
        font_size = max(1, round(float(style.get("font_size", 36))))
    except (TypeError, ValueError):
        font_size = 36
    render_scale = 2
    font = ImageFont.truetype(font_path, font_size * render_scale) if font_path else ImageFont.load_default(size=font_size * render_scale)
    color = str(style.get("color") or "#ffffff").lstrip("#")
    if len(color) != 6:
        color = "ffffff"
    opacity = max(0.0, min(1.0, float(style.get("opacity", 1))))
    fill = tuple(int(color[i:i + 2], 16) for i in (0, 2, 4)) + (round(255 * opacity),)
    # Canvas strokes straddle the glyph edge; Pillow's stroke extends outward.
    stroke_width = max(0, round(float(style.get("stroke_width", 0) or 0) * render_scale / 2)) if style.get("stroke_enabled", True) is not False else 0
    stroke_fill = _subtitle_rgba(style.get("stroke_color"), opacity)
    align = str(style.get("align") or "center").lower()
    spacing = max(2, round(font_size * 0.25)) * render_scale
    scratch = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    box = scratch.multiline_textbbox((0, 0), text, font=font, spacing=spacing, align=align, stroke_width=stroke_width)
    shadow_enabled = style.get("shadow_enabled", True) is not False
    shadow_x = round(float(style.get("shadow_offset_x", 0) or 0) * render_scale) if shadow_enabled else 0
    shadow_y = round(float(style.get("shadow_offset_y", 0) or 0) * render_scale) if shadow_enabled else 0
    shadow_radius = max(0, float(style.get("shadow_blur", 0) or 0)) * render_scale / 2 if shadow_enabled else 0
    pad = stroke_width + max(abs(shadow_x), abs(shadow_y)) + round(shadow_radius * 3) + 2 * render_scale
    width = max(1, box[2] - box[0] + pad * 2)
    height = max(1, box[3] - box[1] + pad * 2)
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    pos = (pad - box[0], pad - box[1])
    if shadow_enabled:
        shadow_fill = _subtitle_rgba(style.get("shadow_color"), opacity)
        ImageDraw.Draw(image).multiline_text((pos[0] + shadow_x, pos[1] + shadow_y), text, font=font, fill=shadow_fill, spacing=spacing, align=align, stroke_width=stroke_width, stroke_fill=shadow_fill)
        if shadow_radius:
            image = image.filter(ImageFilter.GaussianBlur(shadow_radius))
    foreground = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(foreground)
    draw.multiline_text(pos, text, font=font, fill=fill, spacing=spacing, align=align, stroke_width=stroke_width, stroke_fill=stroke_fill)
    image = Image.alpha_composite(image, foreground)
    subtitle_scale = max(10.0, min(300.0, float(style.get("subtitle_scale", 100)))) / 100
    return image.resize((max(1, round(width * subtitle_scale / render_scale)), max(1, round(height * subtitle_scale / render_scale))), Image.Resampling.LANCZOS)


def _render_subtitle_png(text: str, style: dict) -> str:
    font_path = resolve_font_path(style.get("font_path") or "")
    try:
        image = _render_subtitle_image(text, style, font_path)
    except OSError:
        # FreeType can open a font and still fail when measuring or drawing its glyphs.
        fallback = resolve_font_path("")
        if os.path.normcase(fallback) == os.path.normcase(font_path):
            raise
        image = _render_subtitle_image(text, style, fallback)
    fd, path = tempfile.mkstemp(suffix=".png", prefix="cap_subtitle_")
    os.close(fd)
    image.save(path)
    return path


def _save_karaoke_overlay(sheet, animation, size, path):
    """Compose cropped RGBA frames from the editor's glyphs and frame clock.

    Keeping one PNG stream per line avoids a full-resolution image per frame
    in the HTTP request and an FFmpeg input for every individual word.
    """
    tiles = animation.get("tiles")
    frames = animation.get("frames")
    if not isinstance(tiles, list) or not tiles or not isinstance(frames, list) or not frames:
        raise ValueError("Missing karaoke tiles or timing")
    if sheet.mode != "RGBA" or sheet.height % 2:
        raise ValueError("Expected two rows of RGBA karaoke glyphs")
    height = sheet.height // 2
    cursor = 0
    for tile in tiles:
        if not isinstance(tile, list) or len(tile) != 4 or not all(type(n) is int for n in tile):
            raise ValueError("Invalid karaoke tile")
        sx, width, x, y = tile
        if sx != cursor or width <= 0 or sx + width > sheet.width:
            raise ValueError("Karaoke tile outside the image")
        cursor += width
    for frame in frames:
        if not isinstance(frame, list) or len(frame) != 3 or not all(type(n) is int for n in frame):
            raise ValueError("Invalid karaoke frame")
        index, cut, lift = frame
        if not (-1 <= index <= len(tiles) and 0 <= lift <= height
                and 0 <= cut <= (tiles[index][1] if 0 <= index < len(tiles) else 0)):
            raise ValueError("Karaoke frame outside the image")

    left = max(0, min(tile[2] for tile in tiles)) // 2 * 2
    top = max(0, min(tile[3] for tile in tiles) - max(frame[2] for frame in frames)) // 2 * 2
    right = min(size[0], max(x + w for _, w, x, _ in tiles))
    bottom = min(size[1], max(tile[3] for tile in tiles) + height)
    bounds = (max(1, right - left), max(1, bottom - top))
    sweep = animation.get("sweep") is True
    with open(path, "wb") as stream:
        for current, cut, lift in frames:
            image = Image.new("RGBA", bounds)
            for i, (sx, width, x, y) in enumerate(tiles):
                lit = cut if i == current else width if sweep and i < current else 0
                if lit:
                    image.alpha_composite(sheet, (x - left, y - top - (lift if i == current else 0)),
                                          (sx, height, sx + lit, sheet.height))
                if lit < width:
                    image.alpha_composite(sheet, (x + lit - left, y - top), (sx + lit, 0, sx + width, height))
            image.save(stream, "PNG", compress_level=1)
    return path, left, top


def _save_subtitle_overlays(overlays: dict, size: tuple[int, int], directory: str) -> dict:
    if not isinstance(overlays, dict):
        raise ValueError("Expected subtitle overlays keyed by clip ID")
    rendered = {}
    prefix = "data:image/png;base64,"
    for index, (clip_id, overlay) in enumerate(overlays.items()):
        png = overlay.get("png") if isinstance(overlay, dict) else overlay
        if not isinstance(png, str) or not png.startswith(prefix):
            raise ValueError("Expected a PNG subtitle overlay")
        data = base64.b64decode(png[len(prefix):], validate=True)
        with Image.open(io.BytesIO(data), formats=("PNG",)) as image:
            if isinstance(overlay, dict):
                path = os.path.join(directory, f"{index}.pngs")
                rendered[clip_id] = _save_karaoke_overlay(image, overlay, size, path)
                continue
            if image.size != size or image.mode != "RGBA":
                raise ValueError("Subtitle overlay must match the export size and include alpha")
            left, top, right, bottom = image.getbbox() or (0, 0, 1, 1)
            # Keep the crop origin on the 4:2:0 chroma grid used by FFmpeg overlay.
            left -= left % 2
            top -= top % 2
            path = os.path.join(directory, f"{index}.png")
            image.crop((left, top, right, bottom)).save(path)
        rendered[clip_id] = (path, left, top)
    return rendered


def _random_schedule(total_sec: float, rng) -> list[tuple[float, float, str]]:
    segments: list[tuple[float, float, str]] = []
    t = 0.0
    prev = None
    while t < total_sec - 1e-6:
        end = min(total_sec, t + rng.uniform(10.0, 30.0))
        choices = [p for p in _WM_POSITIONS if p != prev] or list(_WM_POSITIONS)
        pos = rng.choice(choices)
        segments.append((t, end, pos))
        prev = pos
        t = end
    return segments or [(0.0, total_sec, rng.choice(_WM_POSITIONS))]


def _resolve_watermark_mode(watermark: dict) -> str:
    if watermark.get("enabled") is False:
        return "none"
    image = _as_dict(watermark.get("image"))
    if str(image.get("file") or "").strip() and image.get("disabled") is not True:
        return "image"
    if str(_as_dict(watermark.get("text")).get("content") or "").strip():
        return "text"
    return "none"


def _build_watermark_filters(
    watermark: dict,
    width: int,
    height: int,
    total_sec: float,
    image_input_index: int,
    render_scale: float = 1.0,
) -> tuple[list[str], list[str], str, str | None]:
    """Return (extra -i args, extra filter_complex fragments, final video
    label, temp-file-to-delete-afterward-or-None).

    The base video stream must already be available as `[vout]`; the returned
    filters consume it (fanning out over one overlay per scheduled position
    segment) and produce a new final label. Both text and image watermarks
    end up as a plain image `overlay` — text is rendered to a transparent
    PNG with Pillow first (see `_render_text_watermark_png` for why).
    """
    import random

    watermark = _as_dict(watermark)
    mode = _resolve_watermark_mode(watermark)
    if mode == "none":
        return [], [], "vout", None

    try:
        opacity = max(0.0, min(100.0, float(watermark.get("opacity", 80)))) / 100.0
    except (TypeError, ValueError):
        opacity = 0.8
    try:
        scale_pct = max(10.0, min(300.0, float(watermark.get("scale", 100)))) / 100.0
    except (TypeError, ValueError):
        scale_pct = 1.0
    scale_pct *= render_scale
    margin = _clamp_margin({
        key: float(value) * render_scale
        for key, value in _as_dict(watermark.get("margin")).items()
        if key in ("top", "right", "bottom", "left")
    }, width, height)
    position = str(watermark.get("position") or "bottom-right")

    if position == "random-fixed":
        schedule = [(0.0, total_sec, random.choice(_WM_POSITIONS))]
    elif position == "random-interval":
        schedule = _random_schedule(total_sec, random.Random())
    elif position in _WM_POSITIONS:
        schedule = [(0.0, total_sec, position)]
    else:
        schedule = [(0.0, total_sec, "bottom-right")]

    cleanup_path: str | None = None
    if mode == "image":
        file = str(_as_dict(watermark.get("image")).get("file") or "").strip()
        path = resolve_media_path(file, location="input")
        if not path or not os.path.isfile(path):
            raise ValueError(_t("watermark_image_not_found", get_last_known_lang(), file=file))
        pre_scale = f"scale=iw*{scale_pct:.6f}:ih*{scale_pct:.6f},"
    else:
        path = _render_text_watermark_png(_as_dict(watermark.get("text")), scale_pct)
        cleanup_path = path
        pre_scale = ""  # scale is already baked into the rendered font size

    input_args = ["-loop", "1", "-i", _ffmpeg_path(path)]
    filters: list[str] = [
        f"[{image_input_index}:v]{pre_scale}format=rgba,colorchannelmixer=aa={opacity:.6f}[wm]"
    ]
    label = "vout"
    for i, (start, end, pos) in enumerate(schedule):
        x, y = _overlay_xy(pos, margin)
        out = f"vwm{i}"
        filters.append(
            f"[{label}][wm]overlay=x={x}:y={y}:eof_action=pass:enable='{_escape_enable(start, end)}'[{out}]"
        )
        label = out
    return input_args, filters, label, cleanup_path


def compose_timeline_project(
    project: dict,
    output_path: str,
    watermark: dict | None = None,
    output_resolution: str = "project",
    export_quality: str = "maximum",
    export_range: dict | None = None,
    export_video: bool = True,
    audio_output_path: str | None = None,
    audio_format: str = "wav",
    output_fps: float | None = None,
    subtitle_overlays: dict | None = None,
) -> dict:
    if not export_video and not audio_output_path:
        raise ValueError("Select video or audio for export")
    if audio_format not in ("mp3", "wav"):
        raise ValueError(f"Unsupported audio format: {audio_format}")
    if not shutil.which("ffmpeg"):
        raise RuntimeError(_t("ffmpeg_not_found", get_last_known_lang()))
    if not isinstance(project, dict):
        raise ValueError(_t("invalid_project", get_last_known_lang()))
    quality_crf = {"auto": 18, "high": 18, "maximum": 16, "standard": 23}
    if export_quality not in quality_crf:
        raise ValueError(f"Unsupported export quality: {export_quality}")

    plan = _collect_plan(
        project,
        output_resolution=output_resolution,
    )
    width = plan["width"]
    height = plan["height"]
    render_scale = height / max(16, int(_as_dict(project.get("settings")).get("height") or 768))
    fps = plan["fps"]
    output_fps = fps if output_fps is None else float(output_fps)
    if not 1 <= output_fps <= 120:
        raise ValueError("Export frame rate must be between 1 and 120 fps")
    total = plan["total_sec"]
    range_start_frame = 0
    range_end_frame = max(1, round(total * fps))
    if export_range is not None:
        if not isinstance(export_range, dict):
            raise ValueError("Invalid export range")
        range_start_frame = export_range.get("start_frame")
        range_end_frame = export_range.get("end_frame")
        if (type(range_start_frame) is not int or type(range_end_frame) is not int
                or not 0 <= range_start_frame < range_end_frame <= max(1, round(total * fps))):
            raise ValueError("Export range must contain at least one frame within the timeline")
    range_start = range_start_frame / fps
    range_end = range_end_frame / fps
    duration = (range_end_frame - range_start_frame) / fps
    # The plan is already ordered bottom to top for both parent and subtracks.
    video_segs = list(plan["video_segs"])
    audio_segs = plan["audio_segs"]
    subtitle_segs = plan["subtitle_segs"]
    subtitle_overlays = subtitle_overlays or {}
    if not video_segs and not audio_segs and not subtitle_segs:
        raise ValueError(_t("no_generated_videos_to_compose", get_last_known_lang()))

    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)

    fallback_reason = "range_or_audio_export" if export_video and export_quality == "auto" and (export_range is not None or audio_output_path) else ""
    if output_fps != fps:
        fallback_reason = "frame_rate_changed"
    if export_video and not audio_output_path and export_range is None and export_quality == "auto" and output_fps == fps:
        segments, fallback_reason = stream_copy_plan(plan, _resolve_watermark_mode(_as_dict(watermark)) != "none")
        if segments:
            copy_segments(segments, output_path, _run_ffmpeg)
            return {
                "width": width, "height": height, "fps": fps, "duration_sec": total,
                "video_count": len(video_segs), "audio_count": sum(not s["muted"] for s in video_segs),
                "subtitle_count": 0, "output_path": output_path, "encoding_mode": "copy",
            }

    cmd: list[str] = [
        "ffmpeg", "-y", "-hide_banner",
        "-f", "lavfi",
        "-i", f"color=c=black:s={width}x{height}:d={total:.6f}:r={fps}",
    ]
    if not export_video:
        video_segs = [seg for seg in video_segs if seg.get("kind") != "image" and not seg["muted"]]
        cmd = ["ffmpeg", "-y", "-hide_banner"]
    for seg in video_segs:
        if seg.get("kind") == "image":
            cmd += ["-loop", "1", "-t", f"{seg['duration_sec']:.6f}", "-i", _ffmpeg_path(seg["path"])]
        else:
            cmd += ["-i", _ffmpeg_path(seg["path"])]
    video_input_offset = 1 if export_video else 0
    audio_input_offset = video_input_offset + len(video_segs)
    for seg in audio_segs:
        cmd += ["-i", _ffmpeg_path(seg["path"])]

    overlay_paths: list[str] = []
    lut_paths: list[str] = []
    adjustment_paths = {}
    adjustment_dir = (tempfile.TemporaryDirectory(prefix="cap_clip_grades_")
                      if export_video and any(seg.get("color_adjustments") for seg in video_segs) else None)
    filters: list[str] = []
    wm_cleanup_path = None
    if export_video:
        watermark_input_index = audio_input_offset + len(audio_segs)
        wm_input_args, wm_filters, video_out_label, wm_cleanup_path = _build_watermark_filters(
            watermark, width, height, total, watermark_input_index, render_scale,
        )
        cmd += wm_input_args
        subtitle_input_index = watermark_input_index + (1 if wm_input_args else 0)
        for seg in subtitle_segs:
            overlay = subtitle_overlays.get(seg["id"])
            if overlay:
                path = overlay[0]
            else:
                path = _render_subtitle_png(seg["text"], seg["style"])
                overlay_paths.append(path)
            if path.endswith(".pngs"):
                cmd += ["-f", "image2pipe", "-framerate", str(fps), "-c:v", "png", "-threads", "1", "-i", _ffmpeg_path(path)]
            else:
                cmd += ["-loop", "1", "-i", _ffmpeg_path(path)]

        for i, seg in enumerate(video_segs):
            idx = i + 1
            start = float(seg["start_sec"])
            dur = float(seg["duration_sec"])
            start_frame = round(start * fps)
            count = round(dur * fps)
            source_frame = round(seg["source_in_sec"] * fps)
            rate = seg.get("playback_rate", 1.0)
            speed_filter = (f"setpts=(PTS-STARTPTS)/{rate},fps={fps},"
                            f"tpad=stop_mode=clone:stop_duration={1 / fps:.9f},trim=end_frame={count},") if rate != 1 else ""
            timing_filter = (
                f"fps={fps},trim=start_frame={source_frame}:end_frame={source_frame + round(count * rate)},"
                f"{'reverse,' if seg.get('reverse_video') else ''}"
                f"{speed_filter}"
                f"settb=expr=1/{fps},setpts=N+{start_frame},"
            )
            if seg.get("color_adjustments"):
                timing_filter += adjustment_filters(seg["color_adjustments"], start_frame, adjustment_dir.name, adjustment_paths)
            if seg.get("flip_horizontal"):
                timing_filter += "hflip,"
            if (seg.get("layer") == "media" or seg.get("kind") == "image"
                    or seg.get("scale", 1) != 1 or seg.get("offset_x", 0) != 0 or seg.get("offset_y", 0) != 0):
                scaled_width = max(1, round(width * seg.get("scale", 1)))
                scaled_height = max(1, round(height * seg.get("scale", 1)))
                filters.append(
                    f"[{idx}:v]{timing_filter}"
                    f"format=rgba,scale={scaled_width}:{scaled_height}:force_original_aspect_ratio=decrease,"
                    f"setsar=1,"
                    f"format=rgba,colorchannelmixer=aa={seg.get('opacity', 1.0):.6f}[v{i}]"
                )
            else:
                filters.append(
                    f"[{idx}:v]{timing_filter}"
                    f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                    f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
                    f"format=yuv420p[v{i}]"
                )

        def frame_boundary(seconds):
            # Test between frame centers so FFmpeg time-base rounding cannot leave a gap.
            return (round(seconds * fps) - 0.5) / fps

        def visible_between(start, end):
            return f"gte(t\\,{start:.9f})*lt(t\\,{end:.9f})"

        picture_layers = []
        coverage = [(seg["paint_order"], seg["start_sec"], seg["end_sec"]) for seg in subtitle_segs]
        for i, seg in enumerate(video_segs):
            start, end = frame_boundary(seg["start_sec"]), frame_boundary(seg["end_sec"])
            coverage.append((seg["paint_order"], start, end))
            enable = visible_between(start, end)
            x = f"(W-w)/2+W*{seg.get('offset_x', 0):.6f}"
            y = f"(H-h)/2+H*{seg.get('offset_y', 0):.6f}"
            picture_layers.append((seg["paint_order"], f"[v{i}]overlay=x='{x}':y='{y}':eof_action=pass:repeatlast=0:enable='{enable}'"))
        effect_input_index = subtitle_input_index + len(subtitle_segs)
        for index, effect in enumerate(plan["filter_segs"]):
            # Only grade frames where a lower picture or caption is present.
            effect_start, effect_end = frame_boundary(effect["start"]), frame_boundary(effect["end"])
            intervals = sorted((max(effect_start, start), min(effect_end, end))
                               for order, start, end in coverage if order < effect["paint_order"])
            windows = []
            for start, end in intervals:
                if end <= start:
                    continue
                if windows and start <= windows[-1][1]:
                    windows[-1][1] = max(windows[-1][1], end)
                else:
                    windows.append([start, end])
            if not windows:
                continue
            enable = "+".join(visible_between(start, end) for start, end in windows)
            preset = effect["preset"]
            if preset.startswith("fx-"):
                layer, image = video_effect_filter(effect, width, height, fps, enable, index, effect_input_index)
                if image is not None:
                    with tempfile.NamedTemporaryFile(suffix=".png", prefix="cap_effect_", delete=False) as file:
                        image.save(file, format="PNG")
                    overlay_paths.append(file.name)
                    cmd += ["-i", _ffmpeg_path(file.name)]
                    image.close()
                    effect_input_index += 1
                picture_layers.append((effect["paint_order"], layer))
                continue
            spatial = effect.get("spatial", {})
            chain = []
            if spatial or preset == "blur":
                chain.append("format=gbrap")
            if preset == "blur":
                radius = int(min(128, max(1, min(width, height)*0.025)) * effect["strength"] + 0.5)
                if not radius:
                    continue
                chain.append(f"avgblur=sizeX={radius}:sizeY={radius}:planes=7:enable='{enable}'")
            if spatial.get("sharpen"):
                kernel = sharpen_kernel(spatial, width, height, effect["strength"])
                matrix = " ".join(str(round(k*10000)) for k in kernel)
                planes = [f"{i}m='{matrix}':{i}rdiv=0.0001" for i in range(3)]
                chain.append("convolution=" + ":".join(planes) + f":enable='{enable}'")
            if preset not in ("blur", "sharpen"):
                path = write_lut(preset, effect["strength"])
                lut_paths.append(path)
                escaped = path.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
                chain.append(f"lut3d=file='{escaped}':interp=trilinear:enable='{enable}'")
            if spatial.get("grain"):
                grain = grain_vignette_filter(spatial["grain"] * effect["strength"], 0)
                chain.append(f"{grain}:enable='{enable}'")
            picture_layers.append((effect["paint_order"], ",".join(chain)))
        top_picture = max((order for order, _ in picture_layers), default=-1)
        top_captions = []
        for i, seg in enumerate(subtitle_segs):
            label = f"{subtitle_input_index + i}:v"
            overlay = subtitle_overlays.get(seg["id"])
            start, end = seg["start_sec"], seg["end_sec"]
            if overlay:
                path, x, y = overlay
                if path.endswith(".pngs"):
                    # The stream is clip-local at project fps. Shift it before
                    # range trimming so exporting mid-line preserves progress.
                    filters.append(f"[{label}]setpts=PTS-STARTPTS+{round(start * fps)}[karaoke{i}]")
                    label = f"karaoke{i}"
                    start, end = frame_boundary(start), frame_boundary(end)
            else:
                style = seg["style"]
                align = str(style.get("align") or "center").lower()
                v_align = str(style.get("v_align") or "bottom").lower()
                offset_x = float(style.get("offset_x", 0) or 0) / 100.0
                offset_y = float(style.get("offset_y", 0) or 0) / 100.0
                pad = round(width * 0.04)
                x_base = str(pad) if align == "left" else f"main_w-overlay_w-{pad}" if align == "right" else "(main_w-overlay_w)/2"
                y_base = str(pad) if v_align == "top" else "(main_h-overlay_h)/2" if v_align in ("center", "middle") else f"main_h-overlay_h-{pad}"
                x = f"({x_base})+main_w*{offset_x:.6f}"
                y_sign = "-" if v_align not in ("top", "center", "middle") else "+"
                y = f"({y_base}){y_sign}main_h*{offset_y:.6f}"
                filters.append(f"[{label}]scale=iw*{render_scale:.9f}:ih*{render_scale:.9f}[subscaled{i}]")
                label = f"subscaled{i}"
            overlay = f"[{label}]overlay=x={x}:y={y}:eof_action=pass:enable='{visible_between(start, end)}'"
            if seg["paint_order"] > top_picture:
                top_captions.append(overlay)
            else:
                picture_layers.append((seg["paint_order"], overlay))

        prev = "0:v"
        for i, (_, layer) in enumerate(sorted(picture_layers, key=lambda item: item[0])):
            out = f"layer{i}"
            filters.append(f"[{prev}]{layer}[{out}]")
            prev = out
        filters.append(f"[{prev}]format=yuv420p[vout]")
        filters += wm_filters
        for i, overlay in enumerate(top_captions):
            out = f"vsub{i}"
            filters.append(f"[{video_out_label}]{overlay}[{out}]")
            video_out_label = out

    amix_labels: list[str] = []
    for i, seg in enumerate(video_segs):
        if seg["muted"] or seg.get("kind") == "image":
            continue
        idx = i + video_input_offset
        if not _probe_has_audio(seg["path"]):
            continue
        delay_ms = max(0, int(round(seg["start_sec"] * 1000)))
        label = f"ga{i}"
        filters.append(
            f"[{idx}:a]atrim=start={seg['source_in_sec']:.6f}:duration={seg['duration_sec'] * seg.get('playback_rate', 1):.6f},asetpts=PTS-STARTPTS"
            f"{audio_speed_filter(seg.get('playback_rate', 1))},"
            f"volume={seg['volume']:.6f},adelay={delay_ms}|{delay_ms}[{label}]"
        )
        amix_labels.append(label)

    for j, seg in enumerate(audio_segs):
        idx = audio_input_offset + j
        delay_ms = max(0, int(round(seg["start_sec"] * 1000)))
        label = f"aa{j}"
        chain = (
            f"[{idx}:a]atrim=start={seg['source_in_sec']:.6f}:duration={seg['duration_sec'] * seg.get('playback_rate', 1):.6f},"
            f"asetpts=PTS-STARTPTS"
        )
        fade_in = float(seg.get("fade_in_sec") or 0.0)
        chain += volume_points_filter(seg.get("volume_points"), seg["source_in_sec"])
        chain += audio_speed_filter(seg.get("playback_rate", 1))
        fade_out = float(seg.get("fade_out_sec") or 0.0)
        if fade_in > 0:
            chain += f",afade=t=in:st=0:d={fade_in:.6f}"
        if fade_out > 0:
            out_st = max(0.0, float(seg["duration_sec"]) - fade_out)
            chain += f",afade=t=out:st={out_st:.6f}:d={fade_out:.6f}"
        chain += f",volume={seg['volume']:.6f},adelay={delay_ms}|{delay_ms}[{label}]"
        filters.append(chain)
        amix_labels.append(label)

    video_args = []
    audio_args = []
    if export_video:
        filters.append(f"[{video_out_label}]trim=start_frame={range_start_frame}:end_frame={range_end_frame},setpts=PTS-STARTPTS[vexport]")
        video_args = ["-map", "[vexport]"]
    if amix_labels:
        joined = "".join(f"[{name}]" for name in amix_labels)
        filters.append(
            f"{joined}amix=inputs={len(amix_labels)}:duration=longest:normalize=0,"
            f"apad,atrim=start={range_start:.9f}:end={range_end:.9f},asetpts=PTS-STARTPTS[aexport]"
        )
    elif audio_output_path:
        filters.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={duration:.9f}[aexport]")
    if amix_labels or audio_output_path:
        audio_label = "aexport"
        if export_video and audio_output_path:
            filters.append("[aexport]asplit=2[avideo][afile]")
            audio_label = "afile"
        if export_video:
            video_args += ["-map", "[avideo]" if audio_output_path else "[aexport]", "-c:a", "aac", "-b:a", "192k"]
        if audio_output_path:
            audio_args = ["-map", f"[{audio_label}]", "-vn"]
            audio_args += ["-c:a", "libmp3lame", "-b:a", "320k"] if audio_format == "mp3" else ["-c:a", "pcm_s16le"]
            audio_args += ["-ar", "48000", "-ac", "2", "-t", f"{duration:.9f}", _ffmpeg_path(audio_output_path)]
    elif export_video:
        video_args.append("-an")

    filter_fd, filter_path = tempfile.mkstemp(suffix=".txt", prefix="cap_ffmpeg_filters_")
    with os.fdopen(filter_fd, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(";".join(filters))

    cmd += ["-filter_complex_script", _ffmpeg_path(filter_path)]
    if export_video:
        cmd += [
            *video_args, "-c:v", "libx264",
            "-crf", str(quality_crf[export_quality]), "-preset", "medium",
            "-pix_fmt", "yuv420p", "-r", str(output_fps), "-t", f"{duration:.9f}",
            "-movflags", "+faststart", _ffmpeg_path(output_path),
        ]
    cmd += audio_args
    log.info(
        "[compose_timeline] %d video + %d audio -> %s",
        len(video_segs),
        len(audio_segs),
        output_path,
    )
    log.debug("[compose_timeline] ffmpeg: %s", " ".join(cmd))
    try:
        _run_ffmpeg(cmd)
    finally:
        if os.path.exists(filter_path):
            os.unlink(filter_path)
        if wm_cleanup_path and os.path.exists(wm_cleanup_path):
            os.unlink(wm_cleanup_path)
        if adjustment_dir:
            adjustment_dir.cleanup()
        for path in overlay_paths + lut_paths:
            if os.path.exists(path):
                os.unlink(path)
    return {
        "width": width,
        "height": height,
        "fps": output_fps,
        "duration_sec": duration,
        "video_count": len(video_segs),
        "audio_count": len(audio_segs) + sum(1 for s in video_segs if not s["muted"]),
        "subtitle_count": len(subtitle_segs),
        "output_path": output_path,
        "encoding_mode": "encode",
        "export_quality": export_quality,
        "fallback_reason": fallback_reason,
    }


def build_compose_filename(project_name: str, stamp: str | None = None, *, short_side: int | None = None) -> str:
    safe = _safe_name(project_name, "Untitled Project")
    safe = re.sub(r"\s+", "_", safe)
    if short_side is not None:
        safe += "_2K" if short_side == 1440 else f"_{short_side}P"
    if not stamp:
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    stamp = re.sub(r"[^0-9_]", "", str(stamp)) or datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{safe}_{stamp}.mp4"


DEFAULT_COMPOSE_PREFIX = "cap_timeline_compose/"


def _safe_under_output(candidate: str) -> str:
    from .cap_compose_clip_videos import _safe_under
    root = os.path.abspath(folder_paths.get_output_directory())
    return _safe_under(root, candidate)


def resolve_compose_output_path(
    filename_prefix: str,
    project_name: str,
    filename: str | None = None,
    extension: str = "mp4",
    output_directory: str | None = None,
) -> tuple[str, str, str]:
    """Resolve a file in ComfyUI output, or directly in a selected local directory."""
    if extension not in ("mp4", "mp3", "wav"):
        raise ValueError(f"Unsupported export format: {extension}")
    output_dir = os.path.abspath(folder_paths.get_output_directory())
    raw = str(filename_prefix or "").strip().replace("\\", "/") or DEFAULT_COMPOSE_PREFIX
    # Prefix is relative to output (folder path). Trailing slash optional.
    subfolder = raw.strip("/")
    if output_directory:
        if not os.path.isabs(output_directory) or output_directory.startswith(("\\\\", "//")):
            raise ValueError("Export directory must be an absolute local path")
        output_dir = os.path.realpath(output_directory)
        if output_dir.startswith(("\\\\", "//")) or not os.path.isdir(output_dir):
            raise ValueError("Export directory must be an existing local directory")
        subfolder = ""

    leaf = str(filename or "").strip().replace("\\", "/")
    leaf = os.path.basename(leaf)
    if leaf:
        leaf = re.sub(r"\.(mp4|mp3|wav)$", "", leaf, flags=re.I) + f".{extension}"
        leaf = re.sub(r'[<>:"|?*\x00-\x1f]', "_", leaf).strip(" .")
    if not leaf:
        leaf = os.path.splitext(build_compose_filename(project_name))[0] + f".{extension}"

    full_folder = output_dir if not subfolder else os.path.join(output_dir, *subfolder.split("/"))
    if not output_directory:
        full_folder = _safe_under_output(full_folder)
    os.makedirs(full_folder, exist_ok=True)
    output_path = os.path.join(full_folder, leaf)
    if output_directory:
        if os.path.commonpath([output_dir, os.path.realpath(output_path)]) != output_dir:
            raise ValueError("Export file leaves the selected directory")
    else:
        output_path = _safe_under_output(output_path)
    subfolder_ui = subfolder.replace("\\", "/") if subfolder else ""
    return leaf, subfolder_ui, output_path


def compose_to_output(
    project: dict,
    filename_prefix: str | None = None,
    filename: str | None = None,
    watermark: dict | None = None,
    output_resolution: str = "project",
    export_quality: str = "maximum",
    export_range: dict | None = None,
    export_video: bool = True,
    export_audio: bool = False,
    audio_format: str = "wav",
    output_fps: float | None = None,
    output_directory: str | None = None,
    subtitle_overlays: dict | None = None,
) -> dict:
    if type(export_video) is not bool or type(export_audio) is not bool:
        raise ValueError("Video and audio selections must be booleans")
    if not export_video and not export_audio:
        raise ValueError("Select video or audio for export")
    if audio_format not in ("mp3", "wav"):
        raise ValueError(f"Unsupported audio format: {audio_format}")
    project_name = _as_dict(project).get("name") or "Untitled Project"
    filename = os.path.basename(str(filename or "").strip().replace("\\", "/"))
    size = None
    if export_video and (not filename or subtitle_overlays):
        settings = _as_dict(project.get("settings"))
        size = _compose_size(
            max(16, int(settings.get("width") or 1344)),
            max(16, int(settings.get("height") or 768)),
            output_resolution,
        )
    if not filename:
        filename = build_compose_filename(project_name, short_side=min(size) if size else None)
    outputs = []
    for extension in (["mp4"] if export_video else []) + ([audio_format] if export_audio else []):
        leaf, subfolder, path = resolve_compose_output_path(
            filename_prefix or DEFAULT_COMPOSE_PREFIX, project_name, filename, extension, output_directory,
        )
        outputs.append({"filename": leaf, "subfolder": subfolder, "output_path": path})
    primary = outputs[0]
    with tempfile.TemporaryDirectory(prefix="cap_subtitle_overlays_") as directory:
        rendered = {}
        if export_video and subtitle_overlays:
            rendered = _save_subtitle_overlays(subtitle_overlays, size, directory)
        meta = compose_timeline_project(
            project, primary["output_path"], watermark=watermark,
            output_resolution=output_resolution, export_quality=export_quality,
            export_range=export_range, export_video=export_video,
            audio_output_path=outputs[-1]["output_path"] if export_audio else None,
            audio_format=audio_format, output_fps=output_fps, subtitle_overlays=rendered,
        )
    meta.update(primary)
    meta["outputs"] = outputs
    return meta
