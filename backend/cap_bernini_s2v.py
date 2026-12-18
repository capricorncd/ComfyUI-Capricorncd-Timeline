"""Bernini conditioning from one Timeline Editor runtime clip."""

import json
from pathlib import Path

import torch

import folder_paths
import nodes
from comfy_api.latest import io
from comfy_api.latest._input_impl.video_types import VideoFromFile
from comfy_extras.nodes_audio_encoder import AudioEncoderLoader
from comfy_extras.nodes_wan import linear_interpolation

from .cap_data_json_parser import CAP_DataJsonClipParser
from .cap_minimax_h3 import _frames_at_fps
from .cap_timeline_editor import CAP_TimelineEditor
from .h3_prompt_mentions import resolve_video_mentions
from .media_speed import playback_rate
from .timecode import _safe_join


S2V_AUDIO_FPS = 16


def _read_clip(data_json, clip_index):
    text = data_json.strip()
    if text.lower().endswith(".json"):
        path = _safe_join(folder_paths.get_input_directory(), text)
        if not path:
            raise ValueError("Bernini requires a JSON file inside ComfyUI/input.")
        text = Path(path).read_text(encoding="utf-8-sig")
    data = json.loads(text)
    clips = data.get("clips") if isinstance(data, dict) else None
    if not isinstance(clips, list) or not clips:
        raise ValueError("Connect Timeline Editor data_json with at least one enabled clip.")
    if not 0 <= clip_index < len(clips):
        raise ValueError(f"Clip index {clip_index} is out of range (0–{len(clips) - 1}).")
    return data, clips[clip_index]


def _info_path(path):
    return Path(path).absolute().as_posix()


def _video_frames(entry, length, fps):
    trim = entry.get("video_trim") or {}
    rate = playback_rate(trim.get("rate"))
    duration = length / fps * rate
    if trim.get("duration"):
        duration = min(duration, float(trim["duration"]))
    path = trim.get("file") or entry["file"]
    video = VideoFromFile(path, start_time=float(trim.get("start", 0)), duration=duration)
    components = video.get_components()
    frames = _frames_at_fps(components.images, float(components.frame_rate) * rate, fps, duration / rate)
    return (frames.flip([2]) if entry.get("flip_horizontal") else frames), _info_path(path)


def _visual_inputs(parser, clip, materials, length, fps, prepend, append):
    refs = parser._ref_list(clip.get("images")) + parser._ref_list(clip.get("videos"))
    if not refs:
        refs = parser._ref_list(clip.get("start_image")) + parser._ref_list(clip.get("end_image"))
    images, videos = [], []
    image_paths = {}
    for ref in refs:
        if isinstance(ref, dict) and ref.get("enabled") is False:
            continue
        entry = parser._visual_ref_entry(ref, materials)
        if not entry:
            raise ValueError(f"Missing Bernini reference {parser._ref_id(ref)}.")
        if entry["kind"] == "video":
            row = materials.get(entry.get("id"), ref)
            if isinstance(row, dict):
                for key in ("name", "prompt_aliases"):
                    if key in row:
                        entry[key] = row[key]
            videos.append(entry)
        elif entry["kind"] == "image":
            image = parser._load_reference_image(entry, materials)
            if image is None:
                raise ValueError(f"Cannot read Bernini image{len(images)}: {entry['file']}")
            image_paths[f"image{len(images)}"] = _info_path(entry["file"])
            images.append(image)
    if len(videos) > 2:
        raise ValueError("Bernini accepts one source and one reference video. Combine extra videos in the reference timeline.")
    slots = resolve_video_mentions(clip, videos, prepend, append)
    if not slots and videos:
        first = "sv" if clip.get("clip_role") == "video_edit" or len(videos) == 2 else "rv"
        slots[first] = 0
    if len(videos) == 2:
        if "sv" not in slots:
            slots["sv"] = 1 - slots["rv"]
        elif "rv" not in slots:
            slots["rv"] = 1 - slots["sv"]
        elif slots["sv"] == slots["rv"]:
            raise ValueError("Assign <sv> and <rv> to different videos when using two videos.")
    frames = [_video_frames(entry, length, fps) for entry in videos]
    source, source_path = frames[slots["sv"]] if "sv" in slots else (None, None)
    reference, reference_path = frames[slots["rv"]] if "rv" in slots else (None, None)
    # Bernini sorts slot names lexically before encoding each native aspect ratio.
    digits = len(str(max(0, len(images) - 1)))
    inputs = dict(source_video=source, reference_video=reference,
                  reference_images={f"reference_image_{i:0{digits}d}": image for i, image in enumerate(images)})
    return inputs, dict(images=image_paths, source_video=source_path, reference_video=reference_path)


def _speaker_track(parser, editor, row, materials, duration_ms, source_paths):
    start = row.get("source_start_ms", 0)
    end = row.get("source_end_ms", start + duration_ms)
    if row.get("prompt_only"):
        # An @audio reference can end before the clip. V2 places the next
        # speaker at the end of the encoded audio, including any silence.
        path = parser._audio_row_path(row, materials)
        waveform, rate = parser._load_waveform(path)
        source_paths.append(path)
        return parser._trim(waveform, rate, start, end)
    span = round((end - start) / playback_rate(row.get("playback_rate")))
    stop = min(duration_ms, row.get("clip_offset_ms", 0) + span)
    return editor._mix_audio_rows([row], stop, materials=materials, source_paths=source_paths)


def _encode_audio_track(audio_encoder, track, fps):
    encoded = audio_encoder.encode_audio(track["waveform"], track["sample_rate"])
    if fps == S2V_AUDIO_FPS:
        return encoded
    # V2 reads features and speaker mask durations on a fixed 16 fps clock.
    # Retime both after encoding so the waveform and its pitch stay unchanged.
    layers = encoded["encoded_audio_all_layers"]
    steps = max(2, round(layers[0].shape[1] * fps / S2V_AUDIO_FPS))
    return dict(encoded, audio_samples=round(encoded["audio_samples"] * fps / S2V_AUDIO_FPS),
                encoded_audio_all_layers=[linear_interpolation(layer, S2V_AUDIO_FPS, fps, output_len=steps)
                                          for layer in layers])


def _audio_inputs(parser, data, clip, materials, duration_ms, fps, audio_encoder, mask_1, mask_2, speaker_2_start_frame):
    rows = clip.get("audios") or []
    paths = {"audio_1": [], "audio_2": []}
    if not rows and not parser._uses_master_audio(data, clip):
        return {}, paths
    editor = CAP_TimelineEditor()
    if mask_2 is not None:
        if len(rows) != 2:
            raise ValueError("For two speaker masks, select two audio clips or disconnect mask_2.")
        first, second = rows
        if speaker_2_start_frame < 0 and second.get("clip_offset_ms", 0) > 0:
            speaker_2_start_frame = round(second["clip_offset_ms"] * fps / 1000)
        tracks = [_speaker_track(parser, editor, first, materials, duration_ms, paths["audio_1"]),
                  _speaker_track(parser, editor, dict(second, clip_offset_ms=0), materials, duration_ms, paths["audio_2"])]
    elif rows:
        tracks = [editor._mix_audio_rows(rows, duration_ms, materials=materials, source_paths=paths["audio_1"])]
    else:
        tracks = [parser._clip_audio_from_master(data, clip, trim_offset=0)]
        if Path(data["audio_path"]).is_file():
            paths["audio_1"].append(data["audio_path"])
    if any(track is None for track in tracks):
        raise ValueError("Cannot read the selected Bernini clip audio. Check its files and trim range.")
    if audio_encoder is None:
        audio_encoder, = AudioEncoderLoader.execute("wav2vec2_large_english_fp16.safetensors").args
    inputs = {f"audio_{i}": _encode_audio_track(audio_encoder, track, fps) for i, track in enumerate(tracks, 1)}
    inputs["mask_1"] = torch.ones((1, 1, 1)) if mask_1 is None else mask_1
    if mask_2 is not None:
        inputs.update(mask_2=mask_2, speaker_2_start_frame=speaker_2_start_frame)
    return inputs, {key: [_info_path(path) for path in files] for key, files in paths.items()}


class CAP_BerniniS2VConditioning(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="CAP_BerniniS2VConditioning",
            display_name="Cap Bernini S2V Conditioning",
            category="Capricorncd/Timeline",
            description="Encode the selected Timeline prompt with CLIP and load its images, videos and audio. Round the clip frame count up to 4n+1 at the timeline frame rate. Clips with audio use Bernini S2V v2.",
            inputs=[
                io.Clip.Input("clip", tooltip="Encode the selected clip's positive prompt from data_json."),
                io.Vae.Input("vae"),
                io.String.Input("data_json", force_input=True, tooltip="Timeline Editor data_json or a JSON filename under ComfyUI/input. Use <sv> @source and <rv> @reference in the prompt to override automatic video assignment."),
                io.Int.Input("clip_index", default=0, min=0, tooltip="Zero-based clip index. Connect the loop index here."),
                io.Int.Input("width", default=0, min=0, max=8192, step=16, tooltip="0 uses timeline width."),
                io.Int.Input("height", default=0, min=0, max=8192, step=16, tooltip="0 uses timeline height."),
                io.Int.Input("batch_size", default=1, min=1, max=4096),
                io.Int.Input("ref_max_size", default=848, min=16, max=8192, step=16),
                io.Float.Input("audio_inject_scale", default=1.0, min=0.0, max=10.0, step=0.01),
                io.AudioEncoder.Input("audio_encoder", optional=True, tooltip="Defaults to wav2vec2_large_english_fp16.safetensors when the clip has audio."),
                io.Mask.Input("mask_1", optional=True, tooltip="Lip-sync region on the output frame. Defaults to the whole frame."),
                io.Mask.Input("mask_2", optional=True, tooltip="Connect to assign two audio clips to separate speakers. Otherwise the timeline mix drives mask_1."),
                io.Int.Input("speaker_2_start_frame", default=-1, min=-1, max=8192, advanced=True,
                             tooltip="-1 uses the second clip offset, or starts after the first when both start at zero."),
                io.Int.Input("mask_crossfade_frames", default=4, min=0, max=64, advanced=True),
                io.String.Input("negative_prompt", default="", multiline=True,
                                tooltip="Negative prompt encoded by CLIP. Leave blank to encode empty text."),
            ],
            outputs=[
                io.Conditioning.Output(display_name="positive"),
                io.Conditioning.Output(display_name="negative"),
                io.Latent.Output(display_name="latent"),
                io.String.Output(display_name="prompt", tooltip="Exact positive text encoded by CLIP."),
                io.String.Output(display_name="info", tooltip="JSON with timeline fps, clip and aligned frame counts, and source paths by input."),
                io.String.Output(display_name="clip_json", tooltip="Selected Timeline clip with project ID, source clip ID and materials. Connect to Seq To Video's clip_id_or_json."),
            ],
        )

    @classmethod
    def execute(cls, clip, vae, data_json, clip_index=0, width=0, height=0,
                batch_size=1, ref_max_size=848, audio_inject_scale=1.0, audio_encoder=None, mask_1=None,
                mask_2=None, speaker_2_start_frame=-1, mask_crossfade_frames=4, negative_prompt=""):
        data, row = _read_clip(data_json, clip_index)
        row = dict(row, agent="Bernini")
        parser = CAP_DataJsonClipParser()
        materials = parser._materials_by_id(data)
        prepend, append = data.get("prepend_prompt"), data.get("append_prompt")
        prompt = parser._compose_prompt(
            row, data.get("global_prompt", ""), materials,
            prepend_prompt=prepend, append_prompt=append,
        )
        encoder = nodes.CLIPTextEncode()
        positive, = encoder.encode(clip, prompt)
        negative, = encoder.encode(clip, negative_prompt)

        duration_ms = int(row["end_ms"]) - int(row["start_ms"])
        fps = max(1.0, float(data.get("fps") or row.get("fps") or S2V_AUDIO_FPS))
        clip_frames = max(1, round(duration_ms * fps / 1000))
        length = clip_frames + (1 - clip_frames) % 4
        audio, audio_paths = _audio_inputs(parser, data, row, materials, duration_ms, fps, audio_encoder,
                                          mask_1, mask_2, speaker_2_start_frame)
        node_id = "BerniniS2VConditioningV2" if audio else "BerniniConditioning"
        conditioning = nodes.NODE_CLASS_MAPPINGS.get(node_id)
        if conditioning is None:
            raise RuntimeError(f"Cap Bernini requires {node_id}. Check the installed nodes and restart ComfyUI.")
        if audio:
            audio.update(audio_inject_scale=audio_inject_scale, mask_crossfade_frames=mask_crossfade_frames)
        visuals, visual_paths = _visual_inputs(parser, row, materials, length, fps, prepend, append)
        result = conditioning.execute(
            positive=positive, negative=negative, vae=vae,
            width=width or data["width"], height=height or data["height"], length=length,
            batch_size=batch_size, ref_max_size=ref_max_size, **visuals, **audio,
        )
        info = dict(clip_index=clip_index, clip_id=row.get("source_clip_id") or row.get("id"),
                    fps=fps, clip_frames=clip_frames, total_frames=length, **visual_paths, **audio_paths)
        if row.get("project_id"):
            info["project_id"] = row["project_id"]
        previous = data["clips"][clip_index - 1] if clip_index else {}
        clip_json = parser._build_clip_json(
            row, materials, fps=fps, prepend_prompt=prepend, append_prompt=append,
            global_prompt=data.get("global_prompt", ""), negative_prompt=negative_prompt,
            previous_output_video=row.get("previous_output_video") or previous.get("output_video", ""),
        )
        return io.NodeOutput(*result.args, prompt, json.dumps(info, ensure_ascii=False, indent=2), clip_json)
