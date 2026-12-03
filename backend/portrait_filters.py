"""Local portrait LUTs shared with the timeline preview."""

import json
import math
import os
import re
import tempfile
import threading
from pathlib import Path


FILTER_DIR = Path(__file__).resolve().parents[1] / "js" / "filters"
LUT_FILE = FILTER_DIR / "portrait.json"
LOCAL_PRESET = re.compile(r"local-[0-9]{1,24}-[a-f0-9]{32}")
_OLD_PRESET = re.compile(r"[a-z]{2}-([0-9]{1,24}-[a-f0-9]{32})")
_cache_lock = threading.Lock()


def normalize_preset(preset):
    match = _OLD_PRESET.fullmatch(preset)
    return "local-" + match[1] if match else preset


def local_filter_dir():
    folder = FILTER_DIR / "local"
    with _cache_lock:
        if folder.is_dir():
            return folder
        # Upgrade existing generated caches, including revisions still used by
        # saved projects but no longer listed in the current catalog.
        for index in FILTER_DIR.glob("*/index.json"):
            if index.parent.resolve().parent != FILTER_DIR.resolve():
                continue
            rows = json.loads(index.read_bytes())
            if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) and
                    isinstance(row.get("id"), str) and LOCAL_PRESET.fullmatch(normalize_preset(row["id"])) for row in rows):
                continue
            for asset in index.parent.iterdir():
                if asset.suffix in (".rgb", ".webp") and _OLD_PRESET.fullmatch(asset.stem):
                    asset.replace(asset.with_stem(normalize_preset(asset.stem)))
            for row in rows:
                row["id"] = normalize_preset(row["id"])
            tmp = index.with_suffix(".tmp")
            tmp.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
            tmp.replace(index)
            index.parent.rename(folder)
            break
    return folder


def collect_filters(tracks, fps):
    rows = []
    spatial = None
    for paint_order, track in enumerate(reversed(tracks)):
        if track.get("type") != "filter" or track.get("visible") is False:
            continue
        for clip in track.get("clips", []):
            if clip.get("enabled") is False or clip.get("visible") is False:
                continue
            strength = max(0, min(1, float(clip.get("filter_strength", 0.7))))
            start = round(float(clip.get("start_ms", 0)) * fps / 1000) / fps
            end = round((float(clip.get("start_ms", 0)) + float(clip.get("duration_ms", 0))) * fps / 1000) / fps
            if strength > 0 and end > start:
                preset = normalize_preset(clip.get("filter_preset", "fair"))
                row = {"preset": preset, "strength": strength, "start": start, "end": end, "paint_order": paint_order}
                if preset == "sharpen":
                    row["spatial"] = {"sharpen": 1.5}
                elif LOCAL_PRESET.fullmatch(preset):
                    if spatial is None:
                        catalog = local_filter_dir() / "index.json"
                        spatial = {item["id"]: item["spatial"] for item in json.loads(catalog.read_bytes())
                                   if item.get("spatial")} if catalog.is_file() else {}
                    if preset in spatial:
                        row["spatial"] = spatial[preset]
                rows.append(row)
    return rows


def sharpen_kernel(profile, width, height, strength):
    # Separable radius-one blur sampled at the material's reference resolution.
    step = 1
    if "reference_side" in profile:
        side = max(width, height)
        step = min(1, (1000 / 1.1 if side > 1000 else side) / profile["reference_side"])
    weight = math.exp(-1 / 224)
    tap = step * weight / (1 + 2*weight)
    gain = profile["sharpen"] * strength
    corner, edge = -gain*tap*tap, -gain*tap*(1-2*tap)
    return [corner, edge, corner, edge, 1-4*(edge+corner), edge, corner, edge, corner]


def write_lut(preset, strength):
    preset = normalize_preset(preset)
    if LOCAL_PRESET.fullmatch(preset):
        path = local_filter_dir() / (preset + ".rgb")
        if not path.is_file():
            raise ValueError(f"Missing imported local filter: {preset}")
        colors = memoryview(path.read_bytes()).cast("f")
        size = round((len(colors) / 3) ** (1 / 3))
        if not 2 <= size <= 65 or len(colors) != size**3 * 3:
            raise ValueError(f"Invalid local LUT: {preset}")
    else:
        data = json.loads(LUT_FILE.read_text(encoding="utf-8"))
        if preset not in data["presets"]:
            raise ValueError(f"Unknown portrait filter: {preset}")
        size = data["size"]
        colors = data["presets"][preset]
    fd, path = tempfile.mkstemp(suffix=".cube", prefix="cap_portrait_")
    with os.fdopen(fd, "w", encoding="ascii", newline="\n") as stream:
        stream.write(f"LUT_3D_SIZE {size}\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1 1 1\n")
        for b in range(size):
            for g in range(size):
                for r in range(size):
                    index = ((b * size + g) * size + r) * 3
                    original = (r / (size - 1), g / (size - 1), b / (size - 1))
                    values = [original[i] + (colors[index + i] - original[i]) * strength for i in range(3)]
                    stream.write(" ".join(f"{v:.7f}" for v in values) + "\n")
    return path
