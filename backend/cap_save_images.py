from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
import uuid
import zipfile
from contextlib import closing
from datetime import datetime
from xml.etree import ElementTree

from aiohttp import web
from comfy.cli_args import args
import folder_paths
import numpy as np
from PIL import Image, PngImagePlugin

from .cap_save_sidecar import build_sidecar_payload, write_sidecar
from .cap_reveal_file import reveal_file
from .cap_video_metadata import execution_graph
from .prompt_text import strip_comment_lines


def _preview_database():
    # Absolute save directories are supported. Never accept a path from a preview request.
    directory = folder_paths.get_system_user_directory("capricorncd")
    os.makedirs(directory, exist_ok=True)
    db = sqlite3.connect(os.path.join(directory, "saved-images.sqlite3"))
    db.execute("""CREATE TABLE IF NOT EXISTS previews (
        token TEXT, idx INTEGER, path TEXT UNIQUE, PRIMARY KEY (token, idx))""")
    return db


def _register_previews(token, paths):
    with closing(_preview_database()) as db, db:
        db.executemany("INSERT OR REPLACE INTO previews VALUES (?, ?, ?)", (
            (token, index, os.path.realpath(path))
            for index, path in enumerate(paths)
        ))


def _saved_path(token, index):
    with closing(_preview_database()) as db:
        row = db.execute("SELECT path FROM previews WHERE token = ? AND idx = ?", (token, index)).fetchone()
    if not row or os.path.realpath(row[0]) != row[0] or not os.path.isfile(row[0]):
        raise web.HTTPNotFound()
    return row[0]


def _conditioning_text(graph, value, role, seen):
    """Follow text and conditioning inputs only. CLIP and model links can lead to filenames."""
    if isinstance(value, str):
        return value.strip()
    if not isinstance(value, list) or len(value) != 2 or not isinstance(value[0], str) or value[0] in seen:
        return ""
    seen.add(value[0])
    node = graph.get(value[0], {})
    inputs = node.get("inputs", {})
    if node.get("class_type") == "ConditioningZeroOut":
        return ""
    if role in inputs:
        return _conditioning_text(graph, inputs[role], role, seen)
    parts = []
    for key in ("text", "prompt", "text_g", "text_l", "clip_l", "t5xxl", "conditioning",
                "conditioning_1", "conditioning_2", "conditioning_to", "conditioning_from", "value", "string"):
        if key in inputs:
            text = _conditioning_text(graph, inputs[key], role, seen)
            if node.get("class_type") == "CAP_RichPromptInput":
                text = strip_comment_lines(text).strip()
            if text and text not in parts:
                parts.append(text)
    return "\n".join(parts)


def _generation_prompts(graph):
    """Use the sampler's conditioning labels to distinguish positive and negative text."""
    for node in graph.values():
        inputs = node.get("inputs", {})
        if node.get("class_type") == "BasicGuider":
            return _conditioning_text(graph, inputs.get("conditioning"), "positive", set()), ""
        if "positive" in inputs or "positive_prompt" in inputs:
            return tuple(_conditioning_text(graph, inputs.get(role, inputs.get(role + "_prompt")), role, set())
                         for role in ("positive", "negative"))
    for node in graph.values():
        inputs = node.get("inputs", {})
        if "prompt" in inputs and node.get("class_type") != "CAP_RichPromptInput":
            return (_conditioning_text(graph, inputs["prompt"], "positive", set()),
                    _conditioning_text(graph, inputs.get("negative_prompt"), "negative", set()))
    return "", ""


def _sd_parameters(positive, negative, parameters, size):
    """Image Prompt Manager reads the SD parameters block separately from the original prompt."""
    sampling = {}
    for item in parameters.get("samplers", []):
        for key, value in item.items():
            sampling.setdefault(key, value)
    models = parameters.get("models", [])
    model = next((item["file"] for item in models
                  if item["name"] in ("ckpt_name", "unet_name", "model_name", "base_model")), None)
    fields = {"Steps": sampling.get("steps"), "Sampler": sampling.get("sampler_name"),
              "Scheduler": sampling.get("scheduler"), "CFG scale": sampling.get("cfg"),
              "Seed": sampling.get("seed", sampling.get("noise_seed")), "Size": f"{size[0]}x{size[1]}", "Model": model}
    loras = [f'{item["file"]}: {item.get("strength_model", item.get("strength", 1))}'
             for item in models if item["name"] == "lora_name"]
    if loras:
        fields["LoRA"] = ", ".join(loras)
    lines = [positive]
    if negative:
        lines.append(f"Negative prompt: {negative}")
    lines.append(", ".join(f"{key}: {value}" for key, value in fields.items() if value is not None))
    return "\n".join(lines)


def image_metadata_options(path, prompt, extra_pnginfo, note, parameters, size):
    if args.disable_metadata:
        return {}
    fields = dict(extra_pnginfo or {})
    if prompt is not None:
        fields["prompt"] = prompt
    fields["CapricorncdSaveImages"] = parameters
    if note:
        fields["Comment"] = note
    record = fields.get("ImageAssetMetadata")
    if isinstance(record, str):
        try:
            record = json.loads(record)
        except json.JSONDecodeError:
            record = {}
    if not isinstance(record, dict):
        record = {}
    positive = (record.get("generation_prompt") or fields.get("GenerationPrompt")
                or fields.get("generation_prompt") or parameters.get("positive_prompt"))
    if not record.get("generation_prompt"):
        fields["ImageAssetMetadata"] = {
            "schema_version": 1, "asset_name": os.path.basename(path), "asset_type": "image",
            "generation_mode": "external", "reference_images": [], **record,
            "generation_prompt": positive,
            "generation_prompt_status": "extracted" if positive else "unavailable",
            "generation_prompt_source": "ComfyUI prompt graph" if positive else "No generation text supplied.",
        }
    if isinstance(positive, str) and positive:
        fields.setdefault("GenerationPrompt", positive)
        fields.setdefault("parameters", _sd_parameters(positive, parameters.get("negative_prompt"), parameters, size))
    image_format = Image.registered_extensions().get(os.path.splitext(path)[1].lower())
    if image_format == "PNG":
        pnginfo = PngImagePlugin.PngInfo()
        for key, value in fields.items():
            if key in ("prompt", "workflow"):
                pnginfo.add_text(key, json.dumps(value))
            else:
                pnginfo.add_itxt(key, value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
        return {"pnginfo": pnginfo}
    if image_format == "GIF":
        return {"comment": json.dumps(fields, ensure_ascii=False).encode("utf-8")}
    if image_format not in {"JPEG", "WEBP", "TIFF"}:
        logging.warning("[Capricorncd] %s cannot store generation metadata; use PNG, JPEG, WebP or TIFF.", image_format)
        return {}

    xmp = ElementTree.Element("{adobe:ns:meta/}xmpmeta")
    rdf = ElementTree.SubElement(xmp, "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF")
    description = ElementTree.SubElement(rdf, "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}Description")
    text = ElementTree.SubElement(description, "{http://purl.org/dc/elements/1.1/}description")
    text.text = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
    packet = ElementTree.tostring(xmp, encoding="utf-8")
    if image_format == "TIFF":
        return {"tiffinfo": {700: packet}}
    if image_format == "JPEG" and len(packet) > 65504:
        raise ValueError("Generation metadata exceeds the JPEG XMP limit; save as PNG, WebP or TIFF.")
    return {"xmp": packet}


def register_save_image_routes(routes):
    async def saved_path(request):
        try:
            index = int(request.match_info["index"])
        except ValueError:
            raise web.HTTPNotFound() from None
        if not 0 <= index <= 2**63 - 1:
            raise web.HTTPNotFound()
        return await asyncio.to_thread(_saved_path, request.match_info["token"], index)

    @routes.get("/cap/saved_images/{token}/{index}")
    async def preview_saved_image(request):
        return web.FileResponse(await saved_path(request))

    @routes.post("/cap/saved_images/{token}/{index}/reveal")
    async def reveal_saved_image(request):
        origin = request.headers.get("Origin")
        if (request.remote not in {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
                or request.content_type != "application/json"
                or (origin and origin != f"{request.scheme}://{request.host}")):
            raise web.HTTPForbidden()
        await asyncio.to_thread(reveal_file, await saved_path(request))
        return web.json_response({"ok": True})


class CAP_SaveImages:
    """Save an IMAGE batch to disk (relative under output, or absolute anywhere)."""

    DOC_SLUG = "save-images"
    OUTPUT_TOOLTIPS = {
        "image_dir": "Absolute path of the directory where images were saved",
        "image_paths": "Comma-separated list of saved file paths",
    }

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "images": ("IMAGE", {
                    "tooltip": "Batch of images to save",
                }),
                "filename_prefix": ("STRING", {
                    "default": "temp/cap-save-images/%Y%m%d_%H%M%S/CSI",
                    "tooltip": (
                        "Relative to ComfyUI output: earlier segments are subfolders, "
                        "last segment is the file prefix. "
                        "An absolute path is the save directory anywhere on disk "
                        "(prefix defaults to CSI). Supports strftime."
                    ),
                }),
                "filename": ("STRING", {
                    "default": "{prefix}_{index}.png",
                    "tooltip": "File name template with {prefix} and {index} (zero-padded to 5 digits)",
                }),
                "quality": ("INT", {
                    "default": 100,
                    "min": 1,
                    "max": 100,
                    "step": 1,
                    "tooltip": "JPEG quality (1–100); for PNG mapped to zlib compression",
                }),
                "dpi": ("INT", {
                    "default": 72,
                    "min": 1,
                    "max": 2400,
                    "step": 1,
                    "tooltip": "DPI metadata written to the image file",
                }),
                "save_as_zip": ("BOOLEAN", {
                    "default": False,
                    "label_on": "Zip",
                    "label_off": "Images only",
                    "tooltip": "Also pack saved images into a zip next to the folder",
                }),
                "save_sidecar": ("BOOLEAN", {
                    "default": False,
                    "label_on": "Save JSON",
                    "label_off": "Skip",
                    "tooltip": "Also write a JSON next to the sequence. Generation parameters are embedded in each image regardless of this option.",
                }),
            },
            "optional": {
                "metadata": ("STRING", {
                    "default": "",
                    "tooltip": "Note embedded in image metadata and included in the optional JSON",
                }),
            },
            "hidden": {
                "prompt": "PROMPT",
                "extra_pnginfo": "EXTRA_PNGINFO",
                "unique_id": "UNIQUE_ID",
                "dynprompt": "DYNPROMPT",
            },
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("image_dir", "image_paths")
    FUNCTION = "save_images"
    OUTPUT_NODE = True
    CATEGORY = "Capricorncd/Image"
    DESCRIPTION = (
        "Save a batch of images to disk. "
        "Relative filename_prefix is under ComfyUI output (last segment = file prefix). "
        "Absolute filename_prefix is the save directory anywhere on disk "
        "(file prefix defaults to CSI). Supports strftime. "
        "filename supports {prefix} and {index} (zero-padded to 5 digits). "
        "PNG, JPEG, WebP and TIFF embed generation parameters, the ComfyUI prompt graph and workflow. "
        "When save_as_zip is true, also pack the saved images into a zip next to the folder. "
        "When save_sidecar is true, write {prefix}.json in the save directory "
        "with prompts, models, and sampler settings."
    )

    def _resolve_save_dir(self, filename_prefix: str) -> tuple[str, str]:
        output_dir = os.path.abspath(folder_paths.get_output_directory())
        raw = datetime.now().strftime((filename_prefix or "CSI").strip())

        if os.path.isabs(raw):
            # Absolute path = save directory anywhere on disk.
            save_dir = os.path.abspath(os.path.normpath(raw))
            name_prefix = "CSI"
            return save_dir, name_prefix

        resolved = raw
        for lead in ("output/", "output\\", "./output/", "./output\\"):
            if resolved.startswith(lead):
                resolved = resolved[len(lead):]
                break

        resolved = os.path.normpath(resolved.replace("\\", "/"))
        if resolved in (".", ""):
            resolved = "CSI"

        subfolder = os.path.dirname(resolved)
        name_prefix = os.path.basename(resolved) or "CSI"
        save_dir = os.path.join(output_dir, subfolder) if subfolder else output_dir
        save_dir = os.path.abspath(save_dir)

        try:
            under_output = os.path.commonpath((output_dir, save_dir)) == output_dir
        except ValueError:
            under_output = False
        if not under_output:
            raise Exception(
                "Relative filename_prefix must resolve under the ComfyUI output folder.\n"
                f" save_dir: {save_dir}\n"
                f" output_dir: {output_dir}"
            )
        return save_dir, name_prefix

    def save_images(
        self,
        images,
        filename_prefix,
        filename,
        quality,
        dpi,
        save_as_zip=False,
        save_sidecar=False,
        metadata="",
        prompt=None,
        extra_pnginfo=None,
        unique_id=None,
        dynprompt=None,
    ):
        save_dir, name_prefix = self._resolve_save_dir(filename_prefix)
        os.makedirs(save_dir, exist_ok=True)

        if not isinstance(metadata, str):
            metadata = str(metadata)

        # Keep the complete graph for ComfyUI, but summarize only this output's ancestors.
        graph = execution_graph(prompt, dynprompt, unique_id)
        positive, negative = _generation_prompts(graph)
        parameters = build_sidecar_payload(name_prefix, note=metadata, prompt=graph,
                                          extra={"quality": quality, "dpi": dpi,
                                                 "positive_prompt": positive or None, "negative_prompt": negative or None})
        saved_paths = []
        for image in images:
            img = Image.fromarray((image.cpu().numpy() * 255).astype(np.uint8))

            index = 0
            while True:
                path = os.path.join(
                    save_dir,
                    filename.format(index=f"{index:05d}", prefix=name_prefix),
                )
                if not os.path.exists(path):
                    break
                index += 1

            image_parameters = {**parameters, "file": os.path.basename(path)}
            options = image_metadata_options(path, prompt, extra_pnginfo, metadata, image_parameters, img.size)
            img.save(path, quality=quality, dpi=(dpi, dpi), **options)
            del image
            saved_paths.append(path)

        sidecar = ""
        if save_sidecar and saved_paths:
            sidecar = write_sidecar(
                os.path.join(save_dir, f"{name_prefix}.json"),
                {**parameters, "file": f"{name_prefix}.json", "files": [os.path.basename(p) for p in saved_paths]},
            )

        if save_as_zip and saved_paths:
            save_dir_stripped = save_dir.rstrip("/\\")
            zip_path = f"{save_dir_stripped}.zip"
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for path in saved_paths:
                    zf.write(path, arcname=os.path.basename(path))
                if sidecar and os.path.isfile(sidecar):
                    zf.write(sidecar, arcname=os.path.basename(sidecar))

        token = uuid.uuid4().hex
        _register_previews(token, saved_paths)
        return {"ui": {"cap_saved_images": [
            {"filename": os.path.basename(path), "token": token, "index": index}
            for index, path in enumerate(saved_paths)
        ]}, "result": (save_dir, ", ".join(saved_paths))}


NODE_CLASS_MAPPINGS = {"CAP_SaveImages": CAP_SaveImages}
NODE_DISPLAY_NAME_MAPPINGS = {"CAP_SaveImages": "Save Images"}
