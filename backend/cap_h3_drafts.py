"""Persistent first-pass AV latents; manifests contain the conditioning input snapshot."""
import copy
import json
import re
import secrets
from datetime import datetime
from pathlib import Path

import folder_paths
from safetensors.torch import load_file, save_file
from comfy.nested_tensor import NestedTensor


DRAFT_ROOT = "capricorncd-timeline/h3_drafts"


def draft_directory(version_id):
    if not isinstance(version_id, str) or not re.fullmatch(r"(?:[0-9a-f]{32}|[0-9]{8}(?:[01][0-9]|2[0-3])?-[0-9a-f]{8})", version_id):
        raise ValueError("Invalid first-pass version ID.")
    root = Path(folder_paths.get_output_directory()).resolve()
    path = (root / DRAFT_ROOT / version_id).resolve()
    if not path.is_relative_to(root):
        raise ValueError("First-pass version is outside the output directory.")
    return path


def read_draft(version_id):
    path = draft_directory(version_id)
    if not (path / "latent.safetensors").is_file() or not (path / "version.json").is_file():
        raise ValueError("First-pass latent is missing. Generate a new candidate or restore the version files.")
    manifest = json.loads((path / "version.json").read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1 or manifest.get("id") != version_id:
        raise ValueError("Unsupported first-pass version manifest.")
    return manifest


def save_draft(latent, data, index, width, height, frame_count, prompt, steps):
    while True:
        version_id = f"{datetime.now():%Y%m%d%H}-{secrets.token_hex(4)}"
        path = draft_directory(version_id)
        try:
            path.mkdir(parents=True, exist_ok=False)
            break
        except FileExistsError:
            continue
    tensors, layout = {}, {}
    for key in ("samples", "noise_mask"):
        value = latent.get(key)
        if value is None:
            continue
        nested = isinstance(value, NestedTensor)
        parts = value.unbind() if nested else [value]
        layout[key] = {"nested": nested, "count": len(parts)}
        for i, part in enumerate(parts):
            tensors[f"{key}_{i}"] = part.detach().cpu().contiguous().clone()
    save_file(tensors, str(path / "latent.safetensors"))
    row = data["clips"][index]
    manifest = {"schema_version": 1, "id": version_id,
                "clip_id": str((row.get("keyframe_segment") or {}).get("clip_id") or row.get("source_clip_id") or row["id"]),
                "source_output": row["output_video"],
                "seed": row["seed"], "width": width, "height": height, "frames": frame_count,
                "fps": data["fps"], "prompt": prompt, "steps": steps,
                "data": copy.deepcopy(data), "index": index, "layout": layout}
    if row.get("keyframe_segment"):
        timing = row["h3_timing"]
        manifest["keyframe_segment"] = {**row["keyframe_segment"], "output_fps": data["fps"],
            "trim_frames": timing["context_frames"] - timing.get("context_carry_frames", 0), "raw_frames": frame_count}
    (path / "version.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return manifest


def load_draft_latent(manifest):
    tensors = load_file(str(draft_directory(manifest["id"]) / "latent.safetensors"))
    latent = {}
    for key, layout in manifest["layout"].items():
        parts = [tensors[f"{key}_{i}"] for i in range(layout["count"])]
        latent[key] = NestedTensor(parts) if layout["nested"] else parts[0]
    return latent


def finish_draft(manifest, filename):
    manifest["file"] = filename
    path = draft_directory(manifest["id"]) / "version.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return {key: manifest[key] for key in ("id", "clip_id", "source_output", "seed", "width", "height", "frames", "fps", "prompt", "file")} | ({"keyframe_segment": manifest["keyframe_segment"]} if manifest.get("keyframe_segment") else {})


def restore_draft(data, version_id):
    manifest = read_draft(version_id)
    current = data["clips"]
    if len(current) != 1 or str((current[0].get("keyframe_segment") or {}).get("clip_id") or current[0].get("source_clip_id") or current[0]["id"]) != manifest["clip_id"]:
        raise ValueError("Select a first-pass version belonging to this director Clip.")
    snapshot = copy.deepcopy(manifest["data"])
    row = snapshot["clips"][manifest["index"]]
    saved_duration = row["end_ms"] - row["start_ms"]
    current_duration = current[0]["end_ms"] - current[0]["start_ms"]
    # Rebasing frame-aligned endpoints can change their integer-ms difference by one.
    same_duration = (abs(saved_duration - current_duration) <= 1
                     and round(saved_duration * data["fps"] / 1000) == round(current_duration * data["fps"] / 1000))
    if snapshot["fps"] != data["fps"] or not same_duration:
        raise ValueError("Clip duration or project fps changed. Restore them or generate a new first-pass candidate.")
    saved_segment = row.get("keyframe_segment") or {}
    current_segment = current[0].get("keyframe_segment") or {}
    if any(saved_segment.get(key) != current_segment.get(key) for key in ("clip_id", "start_frame", "end_frame", "fps")):
        raise ValueError("Preview belongs to a different keyframe segment. Generate a matching candidate.")
    row["output_video"] = current[0]["output_video"]
    row["h3_refine_version"] = version_id
    timing = row.get("h3_timing") or {}
    if timing.get("context_frames"):
        previous_id = timing.get("previous_source_clip_id")
        previous = next((item for item in reversed(snapshot["clips"][:manifest["index"]])
                         if not previous_id or str(item.get("source_clip_id") or item["id"]) == str(previous_id)), None)
        if previous and previous.get("output_video"):
            row["previous_output_video"] = previous["output_video"]
    snapshot.update(width=data["width"], height=data["height"], clips=[row])
    return snapshot, manifest


def latest_draft(data, row):
    for version in row.get("h3_drafts", []):
        if version.get("enabled") is False:
            continue
        try:
            return restore_draft({**data, "clips": [row]}, version.get("id"))
        except (ValueError, OSError, KeyError, IndexError):
            continue
    return None


def latest_draft_for_clip(clip_id, row=None):
    # Unlinking keeps the files on disk. Continuation must skip those previews even when scanning by Clip ID.
    row = row or {}
    excluded = set(row.get("h3_draft_removed") or [])
    excluded.update(str(version.get("id")) for version in row.get("h3_drafts", []) if version.get("enabled") is False)
    root = Path(folder_paths.get_output_directory()) / DRAFT_ROOT
    try:
        candidates = sorted((path for path in root.iterdir()
                             if path.is_dir() and path.name not in excluded and (path / "version.json").is_file()),
                            key=lambda path: (path / "version.json").stat().st_mtime_ns, reverse=True)
    except (FileNotFoundError, OSError):
        return None
    for path in candidates:
        try:
            manifest = read_draft(path.name)
        except (ValueError, OSError, KeyError):
            continue
        if manifest.get("clip_id") == str(clip_id) and manifest.get("layout", {}).get("samples", {}).get("count", 0):
            return manifest
    return None
