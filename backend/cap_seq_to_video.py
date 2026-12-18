from __future__ import annotations
import datetime
import glob
import json
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import wave

import folder_paths

from .cap_video_metadata import execution_graph, generation_record, embed_video_generation

from .cap_i18n import get_last_known_lang, t as _t
from .cap_save_sidecar import build_sidecar_payload, sidecar_path, write_sidecar
from .cap_te_notify import (
    EVENT_VIDEO_SAVED,
    clip_id_from_output_video,
    notify_timeline,
    pending_videos,
)

log = logging.getLogger(__name__)

_IMAGE_EXTS = ("jpg", "jpeg", "png", "webp", "bmp")


def link_bernini_clip_json(graph):
    """Link the current Clip before loop nodes clone the submitted graph."""
    sources = {key for key, node in graph.items() if node.get("class_type") == "CAP_BerniniS2VConditioning"}
    if not sources:
        return
    for node in graph.values():
        if node.get("class_type") != "CAP_SeqToVideo":
            continue
        inputs = node["inputs"]
        if inputs.get("clip_id_or_json") or inputs.get("clip_id") or clip_id_from_output_video(inputs.get("filename_prefix")):
            continue
        images = inputs.get("images")
        if not isinstance(images, list) or len(images) != 2 or images[0] not in graph:
            continue
        upstream = sources.intersection(execution_graph(graph, unique_id=images[0]))
        if len(upstream) == 1:
            inputs["clip_id_or_json"] = [upstream.pop(), 5]  # Cap Bernini S2V Conditioning: clip_json


def _resolve_clip(value: str, output_path: str, graph: dict) -> tuple[str, str]:
    project_id = ""
    value = str(value or "").strip()
    if value.startswith(("{", "[")):
        try:
            clip = json.loads(value)
        except json.JSONDecodeError:
            clip = None
        value = ""
        if isinstance(clip, dict):
            project_id = str(clip.get("project_id") or "").strip()
            segment = clip.get("keyframe_segment")
            parent_id = segment.get("clip_id") if isinstance(segment, dict) else None
            for candidate in (parent_id, clip.get("source_clip_id"), clip.get("clip_id"), clip.get("id")):
                if isinstance(candidate, str) and candidate.strip():
                    value = candidate.strip()
                    break
    clip_id = value or clip_id_from_output_video(output_path)
    if clip_id and not project_id:
        projects = set()
        for node in graph.values():
            if node.get("class_type") != "CAP_TimelineEditor":
                continue
            raw = node.get("inputs", {}).get("project_json")
            if not isinstance(raw, str):
                continue
            try:
                project = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(project, dict) and project.get("id") and any(
                str(c.get("id")) == clip_id for track in project.get("tracks", []) for c in track.get("clips", [])
            ):
                projects.add(str(project["id"]))
        if len(projects) == 1:
            project_id = projects.pop()
    return clip_id, project_id


def _ffmpeg_path(path: str) -> str:
    return os.path.abspath(path).replace("\\", "/")


def _list_frame_files(frames_dir: str) -> list[str]:
    files: list[str] = []
    for ext in _IMAGE_EXTS:
        files.extend(glob.glob(os.path.join(frames_dir, f"*.{ext}")))
        files.extend(glob.glob(os.path.join(frames_dir, f"*.{ext.upper()}")))
    return sorted(set(files))


def _parse_image_paths(text: str) -> list[str]:
    text = str(text or "").strip()
    if not text:
        return []
    paths: list[str] = []
    for part in text.split(","):
        p = part.strip()
        if not p:
            continue
        if (len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'"):
            p = p[1:-1].strip()
        paths.append(os.path.normpath(p))
    return paths


def _resolve_image_list(image_paths: str) -> list[str]:
    files = _parse_image_paths(image_paths)
    if not files:
        return []
    valid: list[str] = []
    for path in files:
        if not os.path.isfile(path):
            raise ValueError(_t("image_file_not_found", get_last_known_lang(), path=path))
        ext = os.path.splitext(path)[1].lstrip(".").lower()
        if ext not in _IMAGE_EXTS:
            raise ValueError(_t("unsupported_image_format", get_last_known_lang(), path=path))
        valid.append(path)
    return valid


def _concat_file_line(path: str) -> str:
    escaped = _ffmpeg_path(path).replace("'", r"'\''")
    return f"file '{escaped}'"


def _write_concat_list(files: list[str], fps: float) -> str:
    fd, path = tempfile.mkstemp(suffix=".txt", prefix="cap_stv_concat_")
    os.close(fd)
    duration = 1.0 / float(fps)
    lines: list[str] = []
    for file_path in files:
        lines.append(_concat_file_line(file_path))
        lines.append(f"duration {duration:.9f}")
    with open(path, "w", encoding="utf-8", newline="\n") as wf:
        wf.write("\n".join(lines) + "\n")
    return path


def _detect_pattern(frames_dir: str):
    """Return (ffmpeg_pattern, ext, start_num) for the first numeric image sequence found."""
    files = _list_frame_files(frames_dir)

    if not files:
        return None, None, 0

    basename = os.path.basename(files[0])
    m = re.match(r"^(.*?)(\d+)(\.[^.]+)$", basename)
    if not m:
        return None, None, 0

    prefix, num_str, ext = m.group(1), m.group(2), m.group(3)
    start_num = int(num_str)
    pattern = f"{prefix}%0{len(num_str)}d{ext}"
    return os.path.join(frames_dir, pattern), ext.lstrip(".").lower(), start_num


def _write_images_tmp(images) -> tuple[list[str], str]:
    import numpy as np
    from PIL import Image

    tmp_dir = tempfile.mkdtemp(prefix="cap_stv_frames_")
    paths: list[str] = []
    try:
        for i, image in enumerate(images):
            path = os.path.join(tmp_dir, f"frame_{i:05d}.png")
            arr = image.cpu().numpy()
            if arr.dtype != np.uint8:
                arr = (arr * 255.0).clip(0, 255).astype(np.uint8)
            Image.fromarray(arr).save(path)
            paths.append(path)
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    if not paths:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise ValueError(_t("empty_images_batch", get_last_known_lang()))
    return paths, tmp_dir


def _write_audio_tmp(audio: dict) -> str | None:
    """Write ComfyUI AUDIO dict to a 16-bit PCM WAV temp file (no torchaudio)."""
    try:
        import numpy as np
        import torch

        waveform = audio["waveform"]
        sample_rate = audio["sample_rate"]
        if isinstance(sample_rate, torch.Tensor):
            sample_rate = int(sample_rate.item())
        else:
            sample_rate = int(sample_rate)

        if waveform.dim() == 3:
            waveform = waveform[0]
        elif waveform.dim() == 1:
            waveform = waveform.unsqueeze(0)

        wav = waveform.float().cpu().clamp(-1.0, 1.0).numpy()
        if wav.size == 0:
            log.warning("[CAP_SeqToVideo] audio waveform is empty")
            return None

        channels = int(wav.shape[0])
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)

        with wave.open(path, "wb") as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            pcm = (wav.T.reshape(-1) * 32767.0).astype(np.int16)
            wf.writeframes(pcm.tobytes())

        if os.path.getsize(path) <= 44:
            os.unlink(path)
            log.warning("[CAP_SeqToVideo] audio temp file has no samples")
            return None
        return path
    except Exception as exc:
        log.warning("[CAP_SeqToVideo] failed to write audio temp file: %s", exc)
        return None


class CAP_SeqToVideo:
    """Compose image sequence + audio into MP4 via ffmpeg."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "frames_dir": ("STRING", {"default": ""}),
                "fps": ("FLOAT", {"default": 24.0, "min": 1.0, "max": 240.0, "step": 0.1}),
                "filename_prefix": ("STRING", {
                    "default": "STV",
                    "tooltip": "Output name under ComfyUI output/. Prefix mode: dir/STV → dir/STV_{timestamp}.mp4. Exact path: dir/xxxx/xxx.mp4 → save as that file (overwrite).",
                }),
            },
            "optional": {
                "images": ("IMAGE",),
                "audio": ("AUDIO",),
                "image_paths": ("STRING", {
                    "default": "",
                    "multiline": True,
                    "tooltip": "Comma-separated list of image paths; lower priority than images, higher priority than the frame sequence directory.",
                }),
                "metadata": ("STRING", {
                    "default": "",
                    "multiline": True,
                    "tooltip": "Stored in the MP4 generation metadata as a note. Can be connected to a clip's prompt.",
                }),
                "save_sidecar": ("BOOLEAN", {
                    "default": False,
                    "label_on": "Save JSON",
                    "label_off": "Skip",
                    "tooltip": "Also write a JSON file next to the MP4 with the generation details.",
                }),
                "seed": ("INT", {"default": -1, "min": -1, "max": 0xffffffffffffffff,
                                 "tooltip": "Connect the actual sampling seed (e.g. MiniMaxH3 seed output). -1 means unknown; never generates a seed."}),
                "clip_id_or_json": ("STRING", {"default": "", "tooltip": "Enter a Clip ID or connect clip_json or Bernini info. Leave blank to use the timeline filename or a single upstream Cap Bernini conditioning node."}),
            },
            "hidden": {
                "clip_id": ("STRING",),  # Older API workflows
                "prompt": "PROMPT",
                "extra_pnginfo": "EXTRA_PNGINFO",
                "unique_id": "UNIQUE_ID",
                "dynprompt": "DYNPROMPT",
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("filename",)
    OUTPUT_NODE = True
    FUNCTION = "execute"
    CATEGORY = "Capricorncd/Video"
    DESCRIPTION = (
        "Compose image sequence and optional audio into MP4 using ffmpeg. "
        "The MP4 comment stores available models, seeds, prompts, and sampling settings. "
        "Enable save_sidecar to also write a same-name JSON file."
    )

    @classmethod
    def IS_CHANGED(cls, frames_dir, fps, filename_prefix, images=None, audio=None, image_paths="", **_kwargs):
        return float("nan")  # always re-run

    def _build_output_path(self, filename_prefix: str) -> tuple[str, str, str]:
        """Return (filename, subfolder, full_path) for ComfyUI /view API.

        filename_prefix may include subfolders (e.g. ``video/nsfw-audio/STV``).
        Those must go into ``subfolder``, not ``filename``, otherwise the
        browser preview URL cannot resolve the file.

        If the prefix ends with ``.mp4`` (e.g. ``dir/xxxx/xxx.mp4``), save to
        that exact relative path under output/ without appending a timestamp.
        """
        output_dir = os.path.abspath(folder_paths.get_output_directory())
        prefix = str(filename_prefix or "").strip().replace("\\", "/").lstrip("/") or "STV"
        # Exact relative path — keep the given name, do not append a stamp.
        if prefix.lower().endswith(".mp4"):
            subfolder = os.path.dirname(prefix)
            output_filename = os.path.basename(prefix) or "video.mp4"
            full_output_folder = os.path.abspath(os.path.join(output_dir, subfolder)) if subfolder else output_dir
            if os.path.commonpath((output_dir, full_output_folder)) != output_dir:
                raise ValueError("Saving video outside the output folder is not allowed.")
            os.makedirs(full_output_folder, exist_ok=True)
            output_path = os.path.join(full_output_folder, output_filename)
            subfolder_ui = subfolder.replace("\\", "/") if subfolder else ""
            return output_filename, subfolder_ui, output_path

        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        subfolder = os.path.dirname(prefix)
        base = os.path.basename(prefix) or "STV"
        output_filename = f"{base}_{stamp}.mp4"

        full_output_folder = os.path.abspath(os.path.join(output_dir, subfolder)) if subfolder else output_dir
        if os.path.commonpath((output_dir, full_output_folder)) != output_dir:
            raise ValueError("Saving video outside the output folder is not allowed.")
        os.makedirs(full_output_folder, exist_ok=True)

        output_path = os.path.join(full_output_folder, output_filename)
        subfolder_ui = subfolder.replace("\\", "/") if subfolder else ""
        return output_filename, subfolder_ui, output_path

    def _append_encode_args(self, cmd: list, audio_tmp: str | None, video_duration: float) -> list:
        if audio_tmp:
            cmd += [
                "-i", _ffmpeg_path(audio_tmp),
                "-map", "0:v:0",
                "-map", "1:a:0",
                "-c:v", "libx264",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-b:a", "192k",
                "-t", f"{video_duration:.6f}",
            ]
        else:
            cmd += [
                "-c:v", "libx264",
                "-pix_fmt", "yuv420p",
                "-t", f"{video_duration:.6f}",
            ]
        return cmd

    def _run_ffmpeg(self, cmd: list) -> None:
        kwargs: dict = {"capture_output": True, "text": True, "timeout": 600}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        result = subprocess.run(cmd, **kwargs)
        if result.returncode != 0:
            raise RuntimeError(_t("ffmpeg_failed", get_last_known_lang(), detail=result.stderr[-2000:]))

    def execute(
        self,
        frames_dir: str,
        fps: float,
        filename_prefix: str,
        images=None,
        audio=None,
        image_paths="",
        metadata="",
        save_sidecar=False,
        prompt=None,
        extra_pnginfo=None,
        seed=-1,
        clip_id_or_json="",
        unique_id=None,
        dynprompt=None,
        clip_id="",
    ):
        output_filename, subfolder, output_path = self._build_output_path(filename_prefix)
        fps = float(fps)

        audio_tmp = None
        if audio is not None:
            audio_tmp = _write_audio_tmp(audio)
            if audio_tmp:
                log.info("[CAP_SeqToVideo] audio tmp: %s", audio_tmp)
            else:
                log.warning("[CAP_SeqToVideo] audio 写入失败，将跳过音频轨道")

        concat_tmp = None
        frames_tmp_dir = None
        list_files: list[str] = []

        if images is not None:
            list_files, frames_tmp_dir = _write_images_tmp(images)
            mode = "images"
        else:
            list_files = _resolve_image_list(image_paths)
            if list_files:
                mode = "list"
            else:
                mode = "dir"

        if mode in ("images", "list"):
            frame_count = len(list_files)
            video_duration = frame_count / fps
            concat_tmp = _write_concat_list(list_files, fps)
            cmd = [
                "ffmpeg", "-y",
                "-f", "concat",
                "-safe", "0",
                "-r", str(fps),
                "-i", _ffmpeg_path(concat_tmp),
            ]
            log.info("[CAP_SeqToVideo] mode=%s frames=%d", mode, frame_count)
        else:
            frames_dir = str(frames_dir).strip()
            if not frames_dir or not os.path.isdir(frames_dir):
                raise ValueError(_t("invalid_frames_dir", get_last_known_lang(), path=repr(frames_dir)))

            pattern, _, start_num = _detect_pattern(frames_dir)
            if not pattern:
                raise ValueError(_t("no_image_sequence_found", get_last_known_lang(), path=frames_dir))

            frame_count = len(_list_frame_files(frames_dir))
            video_duration = frame_count / fps
            cmd = [
                "ffmpeg", "-y",
                "-start_number", str(start_num),
                "-framerate", str(fps),
                "-i", _ffmpeg_path(pattern),
            ]
            log.info("[CAP_SeqToVideo] mode=dir frames=%d dir=%s", frame_count, frames_dir)

        cmd = self._append_encode_args(cmd, audio_tmp, video_duration)
        cmd += ["-r", str(fps), "-fps_mode", "cfr", "-frames:v", str(frame_count)]
        cmd.append(_ffmpeg_path(output_path))
        log.info(
            "[CAP_SeqToVideo] frames=%d duration=%.3fs",
            frame_count, video_duration,
        )
        log.info("[CAP_SeqToVideo] cmd: %s", " ".join(cmd))

        try:
            self._run_ffmpeg(cmd)
        finally:
            if audio_tmp and os.path.exists(audio_tmp):
                os.unlink(audio_tmp)
            if concat_tmp and os.path.exists(concat_tmp):
                os.unlink(concat_tmp)
            if frames_tmp_dir and os.path.isdir(frames_tmp_dir):
                shutil.rmtree(frames_tmp_dir, ignore_errors=True)

        log.info("[CAP_SeqToVideo] 输出: %s", output_path)
        graph = execution_graph(prompt, dynprompt, unique_id)
        clip_id, project_id = _resolve_clip(clip_id_or_json or clip_id, output_path, graph)
        generation = generation_record(graph, clip_id, seed)
        if project_id:
            generation["project_id"] = project_id
        generation.update(fps=fps, frames=frame_count, duration=round(video_duration, 6))
        if metadata:
            generation["note"] = str(metadata)
        embed_video_generation(output_path, generation)
        if save_sidecar:
            write_sidecar(
                sidecar_path(output_path),
                build_sidecar_payload(
                    output_filename,
                    note=metadata,
                    prompt=graph,
                    extra={
                        "fps": fps,
                        "frames": frame_count,
                        "duration": round(video_duration, 6),
                        "generation": generation,
                    },
                ),
            )
        rel_name = f"{subfolder}/{output_filename}" if subfolder else output_filename
        rel_name = str(rel_name).replace("\\", "/")
        pending_id = None
        if project_id and clip_id and not rel_name.startswith("capricorncd-timeline/h3_drafts/"):
            try:
                pending_id = pending_videos(folder_paths.get_user_directory(), project_id, save=(clip_id, rel_name))
            except sqlite3.Error as exc:
                log.warning("Could not queue timeline video %s: %s", rel_name, exc)
        notify_timeline(
            EVENT_VIDEO_SAVED,
            project_id=project_id or None,
            pending_id=pending_id,
            clip_id=clip_id or None,
            file=rel_name,
            filename=output_filename,
            subfolder=subfolder or "",
        )

        video = dict(filename=output_filename, subfolder=subfolder, type="output")
        ui = {"video": [video]}
        if clip_id:
            ui["clip_videos"] = [dict(video, clip_id=clip_id, project_id=project_id)]
        return {
            "ui": ui,
            "result": (rel_name,),
        }


NODE_CLASS_MAPPINGS = {"CAP_SeqToVideo": CAP_SeqToVideo}
NODE_DISPLAY_NAME_MAPPINGS = {"CAP_SeqToVideo": "Seq To Video"}
