"""Match Timeline media to H3's native static sampling windows."""
from types import SimpleNamespace

import torch

from comfy_api.latest import io
from nodes import MAX_RESOLUTION
from comfy.context_windows import create_windows_static_standard
from comfy_extras.nodes_minimax_h3 import (
    FPS, EmptyMiniMaxH3LatentAV, MiniMaxH3ReferenceToVideo, video_latent_t,
)


class CAP_H3OverlapWindowConfig(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="CAP_H3OverlapWindowConfig",
            display_name="H3 Overlap Window Config",
            category="Capricorncd/MiniMaxH3",
            description="Connect to H3 Video Generator. When enabled, each Clip or selected keyframe interval is sampled at full length, using overlapping windows above the window length.",
            inputs=[
                io.Boolean.Input("enabled", default=True),
                io.Combo.Input("long_video_mode", options=["joint", "sequential"], default="joint",
                               tooltip="Joint fuses overlapping windows at each denoising step. Sequential starts with window-by-window steps and carries frames forward."),
                io.Int.Input("context_length", default=124, min=22, max=MAX_RESOLUTION, step=17,
                             tooltip="Use overlapping windows when the padded sampling frame count exceeds this length (17n+5)."),
                io.Int.Input("context_overlap", default=39, min=5, max=MAX_RESOLUTION, step=17,
                             tooltip="Video frames shared by adjacent windows (17n+5)."),
                io.Int.Input("sequential_steps", default=2, min=1, max=10000, advanced=True,
                             tooltip="Initial denoising steps run window by window in sequential mode."),
                io.Int.Input("carry_frames", default=5, min=5, max=MAX_RESOLUTION, step=17, advanced=True,
                             tooltip="Video frames carried from the previous window during sequential steps (17n+5)."),
            ],
            outputs=[io.Custom("CAP_H3_OVERLAP_WINDOW_CONFIG").Output(display_name="overlap_window_config")],
        )

    @classmethod
    def execute(cls, enabled=True, long_video_mode="joint", context_length=124, context_overlap=39, sequential_steps=2, carry_frames=5):
        if not enabled:
            return io.NodeOutput(None)
        config = dict(context_length=context_length, context_overlap=context_overlap, fuse_method="pyramid", freenoise=long_video_mode == "joint")
        if long_video_mode == "sequential":
            config.update(sequential_steps=sequential_steps, carry_frames=carry_frames)
        return io.NodeOutput(config)


def _video_slice(frames, start, count):
    if 0 <= start and start + count <= len(frames):
        return frames[start:start + count]
    # Motion context precedes the selected source. H3 grid padding can outlast it.
    indices = torch.arange(start, start + count, device=frames.device).clamp_(0, len(frames) - 1)
    return frames.index_select(0, indices)


def _audio_slice(audio, start, count):
    rate = audio["sample_rate"]
    a, b = (round(i * rate / FPS) for i in (start, start + count))
    wave = audio["waveform"]
    result = wave.new_zeros((*wave.shape[:-1], b - a))
    left, right = max(0, a), min(b, wave.shape[-1])
    if left < right:
        result[..., left - a:right - a] = wave[..., left:right]
    return dict(audio, waveform=result)


def encode_reference_windows(windows, video_prefix, timed_videos, timed_audios, *, length,
                             ref_videos, ref_video_audios, ref_audios, **inputs):
    total = video_latent_t(length)
    size = video_latent_t(windows["context_length"])
    overlap = min(video_latent_t(windows["context_overlap"]), size - 5)
    plan = create_windows_static_standard(total, SimpleNamespace(context_length=size, context_overlap=overlap), {})
    count = (size - 2) // 5 * 17 + 5
    # The native encoder caps every video by length, including global prompt references.
    encode_length = max([count] + [len(v) for key, v in ref_videos.items() if key not in timed_videos])
    conditioning = []
    for window in plan:
        # H3 starts each native window on a five-token / seventeen-frame boundary.
        start = window[0] // 5 * 17
        videos, paired = dict(ref_videos), dict(ref_video_audios)
        for key in timed_videos:
            videos[key] = _video_slice(ref_videos[key], start - video_prefix, count)
            soundtrack = key.replace("ref_video_", "ref_video_audio_")
            if soundtrack in paired:
                paired[soundtrack] = _audio_slice(paired[soundtrack], start - video_prefix, count)
        audios = dict(ref_audios)
        for key in timed_audios:
            audios[key] = _audio_slice(ref_audios[key], start, count)
        local, _ = MiniMaxH3ReferenceToVideo.execute(length=encode_length, ref_videos=videos, ref_video_audios=paired,
            ref_audios=audios, **inputs).args
        conditioning.extend([embedding, dict(meta, cap_h3_window_start=window[0])] for embedding, meta in local)
    latent, = EmptyMiniMaxH3LatentAV.execute(inputs["width"], inputs["height"], length).args
    return conditioning, latent


def select_window_conditioning(executor, model, conds, x, timestep, model_options):
    start = model_options["transformer_options"]["context_window"].index_list[0]
    selected = [None if rows is None else [r for r in rows if r.get("cap_h3_window_start", start) == start]
                for rows in conds]
    return executor(model, selected, x, timestep, model_options)
