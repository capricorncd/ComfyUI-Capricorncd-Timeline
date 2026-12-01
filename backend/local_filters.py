"""Import downloaded single-LUT filters from local material packages."""

import json
import logging
import os
import re
import struct
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from .portrait_filters import FILTER_DIR, LOCAL_PRESET

IMPORTED = FILTER_DIR / "local"
_import_lock = threading.Lock()
log = logging.getLogger(__name__)


def _read_catalog():
    path = IMPORTED / "index.json"
    return json.loads(path.read_bytes()) if path.is_file() else []


# Shadow through highlight, four skin tones, then six hues at medium saturation.
_SWATCHES = np.array([(v, v, v) for v in (24, 64, 112, 160, 208, 235)] + [
    (88, 53, 40), (170, 108, 82), (222, 168, 138), (243, 202, 177),
    (202, 69, 59), (218, 159, 60), (67, 143, 72), (62, 147, 162), (63, 98, 182), (158, 84, 151),
], dtype=np.uint8)


def _color_features(samples):
    gray = samples[:6]
    luma = gray @ [0.2126, 0.7152, 0.0722]
    r, g, b = gray.mean(axis=0)
    skin = samples[6:10].mean(axis=0)
    return np.array([luma[2:4].mean(), luma[:2].mean(), (luma[4:].mean() - luma[:2].mean()) * 0.7,
                     r - b, g - (r + b) / 2, (skin[0] - skin[2]) * 0.75,
                     np.ptp(samples[10:], axis=1).mean() * 0.65])


def _suggest_names(rows):
    missing = [row for row in rows if not row.get("name") and not row.get("suggested_name")]
    if not missing:
        return False
    chart = Image.fromarray(_SWATCHES[None])
    original = _SWATCHES.astype(float)
    samples = {}
    for row in rows:
        preset = row["id"]
        if not LOCAL_PRESET.fullmatch(preset) or (not row.get("name") and row.get("suggested_name")):
            continue
        path = IMPORTED / (preset + ".rgb")
        if not path.is_file():
            continue
        colors = np.fromfile(path, dtype="<f4")
        size = round((colors.size / 3) ** (1 / 3))
        if 2 <= size <= 65 and colors.size == size ** 3 * 3:
            lut = ImageFilter.Color3DLUT(size, colors.reshape(-1, 3))
            samples[preset] = np.asarray(chart.filter(lut))[0].astype(float)

    references = [(row["name"], samples[row["id"]]) for row in rows if row.get("name") and row["id"] in samples]
    used = {row.get("name") or row.get("suggested_name") for row in rows}
    labels = [("暗调", "明调"), ("浓影", "柔雾"), ("柔光", "高反差"), ("冷调", "暖调"),
              ("粉调", "青调"), ("冷肤", "暖肤"), ("淡彩", "鲜彩")]
    styles = [("暮色", "晴光"), ("深影", "薄雾"), ("柔光", "光影"), ("冷蓝", "暖金"),
              ("玫瑰", "青绿"), ("冷白肤", "蜜糖肤"), ("灰调", "浓彩")]
    neutral = _color_features(original)
    changed = False
    for row in sorted(missing, key=lambda item: item["id"]):
        rgb = samples.get(row["id"])
        if rgb is None:
            continue
        features = _color_features(rgb)
        delta = features - neutral
        base = None
        if references:
            distance, nearest = min((np.mean((rgb - ref) ** 2), i) for i, (_, ref) in enumerate(references))
            # Only borrow a known name for a close match on the 8-bit RGB chart.
            if distance <= 18 ** 2:
                base, reference = references[nearest]
                delta = features - _color_features(reference)
        if base is None:
            i = np.argmax(abs(delta))
            base = styles[i][int(delta[i] > 0)] if abs(delta[i]) >= 3 else "自然"
            delta[i] = 0
        cutoff = max(2, abs(delta).max() * 0.55)
        ranked = [i for i in np.argsort(-abs(delta)) if abs(delta[i]) >= 2]
        tags = [labels[i][int(delta[i] > 0)] for i in ranked]
        candidates = [base + "·" + tag for i, tag in zip(ranked, tags) if abs(delta[i]) >= cutoff]
        if not candidates:
            candidates.append(base + "·近似")
        if len(tags) > 1:
            candidates.append(base + "·" + tags[0] + tags[1])
        name = next((candidate for candidate in candidates if candidate not in used), candidates[0])
        variant = 2
        stem = name
        while name in used:
            name = f"{stem} {variant}"
            variant += 1
        row["suggested_name"] = name
        used.add(name)
        changed = True
    return changed


def _save_catalog(rows):
    rows.sort(key=lambda row: (row.get("name") or row.get("suggested_name") or "", row["id"]))
    manifest = IMPORTED / "index.tmp"
    manifest.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    manifest.replace(IMPORTED / "index.json")


def catalog():
    with _import_lock:
        rows = _read_catalog()
        if _suggest_names(rows):
            _save_catalog(rows)
        return rows


def _draft_names(user_data):
    names = {}
    for path in (user_data / "Projects/com.lveditor.draft").glob("*/key_value.json"):
        try:
            values = json.loads(path.read_bytes())
        except (OSError, ValueError):
            continue
        if not isinstance(values, dict):
            continue
        for row in values.values():
            if isinstance(row, dict) and row.get("materialCategory") == "filter" and row.get("materialName"):
                names[str(row.get("materialId"))] = row["materialName"]
    return names


def _read_cube(path):
    lines = [line.split("#", 1)[0].strip() for line in path.read_text("utf-8-sig").splitlines()]
    lines = [line for line in lines if line and not line.startswith("TITLE ")]
    if path.suffix == ".3dl":
        mesh = np.fromstring(lines[0], sep=" ")
        size = len(mesh)
        if size < 2 or not np.allclose(mesh, np.linspace(0, mesh[-1], size), atol=0.5):
            raise ValueError("Nonuniform 3DL input mesh")
        rgb = np.loadtxt(lines[1:], dtype=np.int32).reshape(size, size, size, 3)
        # Photoshop .3dl rows advance blue first and use integer output codes.
        maximum = (1 << int(rgb.max()).bit_length()) - 1
        return rgb.transpose(2, 1, 0, 3) / max(1, maximum)
    headers = [line for line in lines if line[0].isalpha()]
    size = next((int(line.split()[1]) for line in headers if line.startswith("LUT_3D_SIZE ")), 0)
    for line in headers:
        if line.startswith("LUT_3D_SIZE "):
            continue
        key, *values = line.split()
        if key not in {"DOMAIN_MIN", "DOMAIN_MAX"} or list(map(float, values)) != [float(key == "DOMAIN_MAX")] * 3:
            raise ValueError("Unsupported cube domain")
    return np.loadtxt([line for line in lines if not line[0].isalpha()], dtype="<f4").reshape(size, size, size, 3)


def _package_lut(package):
    config = json.loads((package / "config.json").read_bytes())
    links = config.get("effect", {}).get("Link", [])
    if len(links) != 1 or links[0].get("type") != "AmazingFeature":
        return None
    shaders = [p for p in package.rglob("*.frag") if "metal" not in p.relative_to(package).parts]
    if len(shaders) != 1:
        return None
    shader = shaders[0].read_text("utf-8")
    if ("texture(inputImageTexture2, baseColor.rgb)" in shader
            and shader.count("uniform sampler3D") == shader.count("uniform sampler2D") == 1):
        feature = shaders[0].relative_to(package).parts[0]
        sources = [p for p in (package / feature / "texture").glob("*") if p.suffix in {".vf", ".cube", ".3dl"}]
        if len(sources) != 1:
            return None
        path = sources[0]
        if path.suffix != ".vf":
            return _read_cube(path)
        raw = path.read_bytes()
        if len(raw) < 10 or raw[:4] != b"VF_V":
            raise ValueError("Invalid VF volume")
        x, y, z = struct.unpack_from("<3H", raw, 4)
        if x != y or y != z or not 2 <= x <= 65:
            raise ValueError("Unsupported VF volume dimensions")
        return np.frombuffer(raw, dtype="<f4", offset=10).reshape(z, y, x, 3)
    if shaders[0].name == "pass6.frag" and "lm_take_effect_filter" in shader and "blueColor=textureColor.b*63." in shader:
        path = shaders[0].parents[1] / "image/filter.png"
        with Image.open(path) as image:
            if image.size != (512, 512):
                raise ValueError("Expected an 8 by 8 LUT atlas")
            tiles = np.asarray(image.convert("RGB")).reshape(8, 64, 8, 64, 3)
        return tiles.transpose(0, 2, 1, 3, 4).reshape(64, 64, 64, 3) / np.float32(255)
    return None


def filter_thumbnail(photo, colors):
    """Preview a LUT on the shared portrait at the timeline's default strength."""
    size = colors.shape[0]
    lut = ImageFilter.Color3DLUT(size, np.ascontiguousarray(colors, dtype=np.float32).reshape(-1, 3))
    return Image.blend(photo, photo.filter(lut), 0.7)


def import_filters():
    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    user_data = next((p.parents[1] for p in sorted(local.glob("*/User Data/Cache/artistEffect"))), local / "User Data")
    cache = user_data / "Cache/artistEffect"
    if not cache.is_dir():
        raise FileNotFoundError("Local filter cache missing")
    with _import_lock:
        IMPORTED.mkdir(exist_ok=True)
        entries = {row["id"].split("-")[1]: row for row in _read_catalog()}
        names = _draft_names(user_data)
        sample = FILTER_DIR / "sample.webp"
        sample_mtime = sample.stat().st_mtime_ns
        with Image.open(sample) as image:
            photo = image.convert("RGB")
        for metadata in cache.glob("*/cache.json"):
            resource = metadata.parent.name
            if not re.fullmatch(r"[0-9]{1,24}", resource):
                continue
            try:
                common = json.loads(metadata.read_bytes()).get("common_attr", {})
                preset = f"jy-{resource}-{common.get('md5', '')}"
                if common.get("effect_type") != 12 or not LOCAL_PRESET.fullmatch(preset):
                    continue
                path = IMPORTED / (preset + ".rgb")
                thumb = path.with_suffix(".webp")
                if not path.is_file():
                    package = metadata.parent / common["md5"]
                    if not (package / "config.json").is_file():
                        continue
                    colors = _package_lut(package)
                    if colors is None:
                        continue
                    if not 2 <= len(colors) <= 65 or not np.isfinite(colors).all():
                        raise ValueError("Invalid LUT samples")
                    colors = np.ascontiguousarray(colors, dtype="<f4")
                    colors.tofile(path.with_suffix(".part"))
                    path.with_suffix(".part").replace(path)
                if not thumb.is_file() or thumb.stat().st_mtime_ns < max(sample_mtime, path.stat().st_mtime_ns):
                    values = np.fromfile(path, dtype="<f4")
                    size = round((values.size / 3) ** (1 / 3))
                    colors = values.reshape(size, size, size, 3)
                    filter_thumbnail(photo, colors).save(thumb.with_suffix(".tmp"), format="WEBP", quality=90)
                    thumb.with_suffix(".tmp").replace(thumb)
                previous = entries.get(resource, {})
                name = names.get(resource) or common.get("name") or previous.get("name", "")
                entries[resource] = {"id": preset, "name": name}
                if not name and previous.get("id") == preset and previous.get("suggested_name"):
                    entries[resource]["suggested_name"] = previous["suggested_name"]
            except (ValueError, OSError, IndexError) as exc:
                log.warning("Skipped local filter %s: %s", resource, exc)
        rows = list(entries.values())
        _suggest_names(rows)
        _save_catalog(rows)
        return rows
