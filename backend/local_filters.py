"""Import color filters from locally installed material packages."""

import json
import logging
import os
import re
import sqlite3
import struct
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from .portrait_filters import FILTER_DIR, LOCAL_PRESET, local_filter_dir, sharpen_kernel

IMPORTED = FILTER_DIR / "local"
_import_lock = threading.Lock()
log = logging.getLogger(__name__)


def _read_catalog():
    path = local_filter_dir() / "index.json"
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
            candidates.append(base)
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


def _filter_caches():
    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    return sorted(local.glob("*/User Data/Cache/artistEffect"))


def _grade_regions(shader):
    shader = re.sub(r"/\*.*?\*/|//[^\n]*", "", shader, flags=re.S)
    if "mix(skinColor, lipsColor, lipsMask)" in shader:
        return ["skin", "lips", "background"]
    if "mix(newColor.rgb, bgColor.rgb, 1.0-mask)" in shader or "mix(newColor12.rgb, newColor22.rgb, mask)" in shader:
        return ["skin", "background"]
    return []


def _catalog_regions(rows, caches):
    changed = False
    for row in rows:
        if "regions" in row or not LOCAL_PRESET.fullmatch(row["id"]):
            continue
        _, resource, digest = row["id"].split("-")
        for cache in caches:
            package = cache / resource / digest
            if not package.is_dir():
                continue
            regions = []
            for path in package.rglob("*.frag"):
                if path.name not in {"filter.frag", "skinseg.frag"} or {"metal", "__MACOSX"}.intersection(path.relative_to(package).parts):
                    continue
                try:
                    regions = _grade_regions(path.read_text("utf-8", errors="replace"))
                except OSError:
                    continue
                if regions:
                    break
            row["regions"] = regions
            changed = True
            break
    return changed


def catalog():
    with _import_lock:
        rows = _read_catalog()
        regions_changed = any("regions" not in row for row in rows) and _catalog_regions(rows, _filter_caches())
        if _suggest_names(rows) or regions_changed:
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


def _panel_names(cache):
    database = cache / "rp.db"
    if database.is_file():
        for query in ("mode=ro", "mode=ro&immutable=1"):
            try:
                db = sqlite3.connect(f"{database.as_uri()}?{query}", uri=True)
                try:
                    return {str(key): title for key, title in db.execute(
                        "SELECT effect_id, title FROM effect WHERE effect_type = 12 AND title != ''")}
                finally:
                    db.close()
            except sqlite3.Error:
                continue
    return {}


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


def _read_volume(path):
    if path.suffix != ".vf":
        return _read_cube(path)
    raw = path.read_bytes()
    if len(raw) < 10 or raw[:4] != b"VF_V":
        raise ValueError("Invalid VF volume")
    x, y, z = struct.unpack_from("<3H", raw, 4)
    if x != y or y != z or not 2 <= x <= 65:
        raise ValueError("Unsupported VF volume dimensions")
    return np.frombuffer(raw, dtype="<f4", offset=10).reshape(z, y, x, 3)


def _read_atlas(path):
    with Image.open(path) as image:
        if image.size != (512, 512):
            raise ValueError("Expected an 8 by 8 LUT atlas")
        tiles = np.asarray(image.convert("RGB")).reshape(8, 64, 8, 64, 3)
    return tiles.transpose(0, 2, 1, 3, 4).reshape(64, 64, 64, 3) / np.float32(255)


def _regional_lut(background, skin, lips=None):
    # Estimate soft skin/lip masks in input color space and bake the original
    # regional grades into one cube shared by the thumbnail, preview and export.
    if background.shape != skin.shape or (lips is not None and lips.shape != skin.shape):
        raise ValueError("Regional LUT dimensions differ")
    b, g, r = np.meshgrid(*[np.linspace(0, 1, len(skin), dtype=np.float32)] * 3, indexing="ij")
    y = 0.299*r + 0.587*g + 0.114*b
    cb, cr = (b-y)*0.564, (r-y)*0.713
    def ramp(x):
        x = x.clip(0, 1)
        return x*x*(3-2*x)
    skin_mask = ramp((cr-0.012)/0.065)*ramp((0.065-cb)/0.10)*ramp((0.27-cr)/0.10)*ramp((cb+0.24)/0.10)
    if lips is not None:
        lip_mask = ramp((cr-0.06)/0.08)*ramp((b-g+0.035)/0.08)*ramp((0.86-y)/0.22)
        skin = skin + (lips-skin)*lip_mask[..., None]
    return background + (skin-background)*skin_mask[..., None]


def _package_lut(package):
    config = json.loads((package / "config.json").read_bytes())
    links = config.get("effect", {}).get("Link", [])
    if len(links) != 1 or links[0].get("type") != "AmazingFeature":
        return None
    shaders = [p for p in package.rglob("*.frag") if not p.name.startswith("._")
               and not {"metal", "__MACOSX"}.intersection(p.relative_to(package).parts)]
    by_name = {p.name: p for p in shaders}
    if not shaders or len(by_name) != len(shaders):
        return None
    names = set(by_name)
    passes = {"pass0.frag", "pass1.frag", "pass3.frag", "pass4.frag", "pass6.frag"}
    spatial = {}
    if names == {"pass6.frag"} or names in (passes, passes | {"fshader.frag"}):
        path = by_name["pass6.frag"]
        shader = path.read_text("utf-8")
        if "lm_take_effect_filter" not in shader or "blueColor=textureColor.b*63." not in shader:
            return None
        feature = path.parents[1]
        if names != {"pass6.frag"}:
            if "firstBlurColor-resultColor" not in by_name["pass4.frag"].read_text("utf-8"):
                return None
            lua = (feature / "lua/SeekModeScript.lua").read_text("utf-8-sig")
            params = {k: float(v) for k, v in re.findall(
                r"^\s*local (blurRadius|sharpenRadius|sharpness|standard_side|slider_value)\s*=\s*(\d+(?:\.\d+)?)\s*$", lua, re.M)}
            # The material sends both radii to integer uniforms.
            if int(params.get("blurRadius", -1)) != 0 or int(params.get("sharpenRadius", -1)) not in (0, 1):
                return None
            if int(params["sharpenRadius"]):
                if not (0 < params.get("standard_side", 0) and 0 < params.get("sharpness", 0) <= 8):
                    return None
                spatial.update(sharpen=params["sharpness"], reference_side=params["standard_side"])
            if "fshader.frag" in names:
                if not (0 <= params.get("slider_value", -1) <= 1 and "uTime" in by_name["fshader.frag"].read_text("utf-8")):
                    return None
                spatial["grain"] = 0.16 * params["slider_value"]
        return _read_atlas(feature / "image/filter.png"), spatial
    if names == {"skinseg.frag"}:
        path = by_name["skinseg.frag"]
        if "mix(newColor12.rgb, newColor22.rgb, mask)" not in path.read_text("utf-8"):
            return None
        images = path.parents[1] / "image"
        return _regional_lut(_read_atlas(images / "filter_bg.png"), _read_atlas(images / "filter_skin.png")), {}
    if names not in ({"filter.frag"}, {"filter.frag", "pass3.frag"}, {"filter.frag", "gles2_anlrol.frag"}) and len(shaders) != 1:
        return None
    path = by_name.get("filter.frag", shaders[0])
    shader = path.read_text("utf-8")
    feature = path.relative_to(package).parts[0]
    texture = package / feature / "texture"
    if len(shaders) > 1:
        # These templates include auxiliary passes. The final grade samples
        # the source frame directly, plus a face mask for the lip variant.
        material = package / feature / "material/Filter.material"
        if not material.is_file() or b"share://input.texture" not in material.read_bytes():
            return None
    regions = _grade_regions(shader)
    if regions:
        def volume(region):
            return _read_volume(texture / f"filter_{region}.3dl.vf")
        lips = volume("lips") if "lips" in regions else None
        return _regional_lut(volume("bg"), volume("skin"), lips), {}
    if ("texture(inputImageTexture2, baseColor.rgb)" in shader
            and shader.count("uniform sampler3D") == shader.count("uniform sampler2D") == 1):
        sources = [p for p in texture.glob("*") if p.suffix in {".vf", ".cube", ".3dl"} and not p.name.startswith("._")]
        if len(sources) != 1:
            return None
        return _read_volume(sources[0]), {}
    return None


def filter_thumbnail(photo, colors, spatial=None):
    """Preview a LUT on the shared portrait at the timeline's default strength."""
    size = colors.shape[0]
    lut = ImageFilter.Color3DLUT(size, np.ascontiguousarray(colors, dtype=np.float32).reshape(-1, 3))
    spatial = spatial or {}
    if spatial.get("sharpen"):
        kernel = sharpen_kernel(spatial, photo.width, photo.height, 0.7)
        photo = photo.filter(ImageFilter.Kernel((3, 3), kernel, scale=1))
    result = Image.blend(photo, photo.filter(lut), 0.7)
    if spatial.get("grain"):
        y, x = np.indices((photo.height, photo.width))
        seed = (37*x + 17*y) % 251
        noise = (((seed+19)*(seed+71) + x%251)%251/250 - 0.5) * spatial["grain"]*0.7*255
        result = Image.fromarray(np.rint(np.asarray(result) + noise[..., None]).clip(0, 255).astype(np.uint8))
    return result


def import_filters():
    caches = _filter_caches()
    if not caches:
        raise FileNotFoundError("Local filter cache missing")
    with _import_lock:
        entries = {row["id"].split("-")[1]: row for row in _read_catalog()}
        IMPORTED.mkdir(exist_ok=True)
        names = {}
        for cache in caches:
            names.update(_draft_names(cache.parents[1]) | _panel_names(cache.parent))
        sample = FILTER_DIR / "sample.webp"
        sample_mtime = sample.stat().st_mtime_ns
        with Image.open(sample) as image:
            photo = image.convert("RGB")
        for metadata in (file for cache in caches for file in cache.glob("*/cache.json")):
            resource = metadata.parent.name
            if not re.fullmatch(r"[0-9]{1,24}", resource):
                continue
            try:
                common = json.loads(metadata.read_bytes()).get("common_attr", {})
                preset = f"local-{resource}-{common.get('md5', '')}"
                if common.get("effect_type") != 12 or not LOCAL_PRESET.fullmatch(preset):
                    continue
                path = IMPORTED / (preset + ".rgb")
                thumb = path.with_suffix(".webp")
                previous = entries.get(resource, {})
                spatial = previous.get("spatial", {}) if previous.get("id") == preset else {}
                if not path.is_file() or previous.get("id") != preset:
                    package = metadata.parent / common["md5"]
                    if not (package / "config.json").is_file():
                        continue
                    result = _package_lut(package)
                    if result is None:
                        continue
                    colors, spatial = result
                    if not 2 <= len(colors) <= 65 or not np.isfinite(colors).all():
                        raise ValueError("Invalid LUT samples")
                    colors = np.ascontiguousarray(colors, dtype="<f4")
                    colors.tofile(path.with_suffix(".part"))
                    path.with_suffix(".part").replace(path)
                if not thumb.is_file() or thumb.stat().st_mtime_ns < max(sample_mtime, path.stat().st_mtime_ns):
                    values = np.fromfile(path, dtype="<f4")
                    size = round((values.size / 3) ** (1 / 3))
                    colors = values.reshape(size, size, size, 3)
                    filter_thumbnail(photo, colors, spatial).save(thumb.with_suffix(".tmp"), format="WEBP", quality=90)
                    thumb.with_suffix(".tmp").replace(thumb)
                name = names.get(resource) or common.get("name") or previous.get("name", "")
                entries[resource] = {"id": preset, "name": name}
                if previous.get("id") == preset and "regions" in previous:
                    entries[resource]["regions"] = previous["regions"]
                if spatial:
                    entries[resource]["spatial"] = spatial
                if not name and previous.get("id") == preset and previous.get("suggested_name"):
                    entries[resource]["suggested_name"] = previous["suggested_name"]
            except (ValueError, OSError, IndexError) as exc:
                log.warning("Skipped local filter %s: %s", resource, exc)
        rows = list(entries.values())
        _catalog_regions(rows, caches)
        _suggest_names(rows)
        _save_catalog(rows)
        return rows
