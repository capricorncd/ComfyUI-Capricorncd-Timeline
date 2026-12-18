import ast
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call

import torch
import test_h3_prompt_mentions as prompts


ROOT = Path(__file__).resolve().parents[1]
source = ROOT / "backend/cap_bernini_s2v.py"
tree = ast.parse(source.read_text(encoding="utf-8"))
tree.body = [n for n in tree.body if not isinstance(n, (ast.Import, ast.ImportFrom))]


class BerniniConditioningTests(unittest.TestCase):
    def setUp(self):
        self.visual, self.speech = Mock(), Mock()
        registry = {"BerniniConditioning": self.visual, "BerniniS2VConditioningV2": self.speech}
        for node in registry.values():
            node.execute.return_value.args = ("conditioned", "unconditioned", "latent")
        self.text_encoder = Mock()
        self.text_encoder.encode.side_effect = lambda clip, prompt: ("encoded " + prompt,)
        self.parser = parser = Mock()
        parser._compose_prompt.side_effect = prompts.MentionTests().make_parser()._compose_prompt
        parser._materials_by_id.side_effect = lambda data: {row["id"]: row for row in data.get("materials", [])}
        parser._uses_master_audio.return_value = False
        parser._ref_list.side_effect = lambda value: value or []
        parser._visual_ref_entry.side_effect = lambda ref, materials: ref
        parser._load_reference_image.side_effect = lambda entry, materials: entry["file"]
        self.editor = Mock()
        self.editor._mix_audio_rows.return_value = dict(waveform="mixed", sample_rate=44100)
        self.loader = Mock()
        self.encoder = Mock()
        self.encoder.encode_audio.return_value = dict(audio_samples=16000, encoded_audio_all_layers=[torch.ones(1, 50, 2)])
        self.interpolate = Mock()
        self.sample_video = Mock(side_effect=lambda frames, *args: frames)
        self.loader.execute.return_value.args = (self.encoder,)
        scope = dict(io=SimpleNamespace(ComfyNode=object, NodeOutput=lambda *args: args), json=json, torch=torch, Path=Path,
                     nodes=SimpleNamespace(NODE_CLASS_MAPPINGS=registry, CLIPTextEncode=lambda: self.text_encoder),
                     VideoFromFile=lambda path, **kw: SimpleNamespace(get_components=lambda: SimpleNamespace(images=path, frame_rate=24)),
                     _frames_at_fps=self.sample_video, linear_interpolation=self.interpolate,
                     AudioEncoderLoader=self.loader,
                     CAP_TimelineEditor=lambda: self.editor, CAP_DataJsonClipParser=lambda: parser,
                     resolve_video_mentions=prompts.h3.resolve_video_mentions,
                     playback_rate=lambda value: value or 1)
        exec(compile(tree, str(source), "exec"), scope)
        self.node = scope["CAP_BerniniS2VConditioning"]
        self.clip = dict(start_ms=1000, end_ms=6000)
        self.data = dict(width=576, height=1024, fps=24, clips=[{}, self.clip], prepend_prompt="", append_prompt="")

    def execute(self, **kwargs):
        return self.node.execute("CLIP", "vae", json.dumps(self.data), 1, **kwargs)

    def test_clip_encodes_and_returns_the_same_composed_prompt(self):
        self.data.update(prepend_prompt="暖色。\n// 注释", append_prompt="推近@柳云舒，<D>。")
        self.clip.update(clip_role="first_last", prompt="<ff> @柳云舒（<d>）。<Rv> @舞蹈。\n// 跳过",
                         images=[dict(kind="video", name="舞蹈", file="dance.mp4"),
                                 dict(kind="image", name="柳云舒", file="face.png", setting_description="白衣")])
        result = self.execute()
        expected = "暖色。\n\nimage0（白衣）。@舞蹈。\n\n推近image0，白衣。"
        self.assertEqual(result[:4], ("conditioned", "unconditioned", "latent", expected))
        self.assertEqual(self.text_encoder.encode.call_args_list, [call("CLIP", expected), call("CLIP", "")])
        values = self.visual.execute.call_args.kwargs
        self.assertEqual((values["positive"], values["negative"]), ("encoded " + expected, "encoded "))
        self.assertEqual(values["reference_video"], "dance.mp4")

    def test_info_follows_slot_assignment_trim_and_clip_index(self):
        self.clip.update(id="runtime_2", project_id="timeline", source_clip_id="镜头二", prompt="<sv> @原片 <rv>@舞蹈",
                         images=[dict(kind="image", file="禁用.png", enabled=False),
                                 dict(kind="video", name="舞蹈", file="dance.mp4"),
                                 dict(kind="image", file="柳云舒.png"),
                                 dict(kind="video", name="原片", file="original.mp4", video_trim={"file": "trim.mp4"})])
        text = self.execute()[4]
        self.assertIn("柳云舒.png", text)
        self.assertEqual(json.loads(text), dict(
            clip_index=1, project_id="timeline", clip_id="镜头二", fps=24, clip_frames=120, total_frames=121,
            images={"image0": Path("柳云舒.png").absolute().as_posix()},
            source_video=Path("trim.mp4").absolute().as_posix(), reference_video=Path("dance.mp4").absolute().as_posix(),
            audio_1=[], audio_2=[]))
        args = self.parser._build_clip_json.call_args
        self.assertEqual(args.args[0]["source_clip_id"], "镜头二")
        self.assertEqual(args.args[0]["project_id"], "timeline")
        self.assertEqual(args.kwargs["fps"], 24)
        self.data["clips"][0] = dict(id="first", start_ms=0, end_ms=1000)
        outputs = self.node.execute("CLIP", "vae", json.dumps(self.data), 0)
        self.assertIs(outputs[5], self.parser._build_clip_json.return_value)
        first = json.loads(outputs[4])
        self.assertEqual(first, dict(clip_index=0, clip_id="first", fps=24, clip_frames=24, total_frames=25,
                                     images={}, source_video=None, reference_video=None, audio_1=[], audio_2=[]))

    def test_info_separates_mixed_audio_and_speaker_tracks(self):
        self.clip["audios"] = [dict(file="歌声.wav", source_end_ms=500),
                               dict(file="对白.wav", source_end_ms=300, prompt_only=True)]
        def mix(rows, duration, *, materials, source_paths):
            source_paths.extend(row["file"] for row in rows)
            return dict(waveform="mixed", sample_rate=44100)

        self.editor._mix_audio_rows.side_effect = mix
        paths = [Path(row["file"]).absolute().as_posix() for row in self.clip["audios"]]
        mixed = json.loads(self.execute()[4])
        self.assertEqual((mixed["audio_1"], mixed["audio_2"]), (paths, []))
        self.parser._audio_row_path.return_value = "对白.wav"
        self.parser._load_waveform.return_value = ("voice", 16000)
        self.parser._trim.return_value = dict(waveform="trimmed", sample_rate=16000)
        speakers = json.loads(self.execute(mask_2="right")[4])
        self.assertEqual((speakers["audio_1"], speakers["audio_2"]), (paths[:1], paths[1:]))

    def test_multiline_negative_prompt_is_encoded_separately_with_audio(self):
        self.data.update(prepend_prompt="禁用", append_prompt="结尾")
        self.clip.update(prompt="台词", use_prepend_prompt=False, audios=[dict(source_end_ms=500)])
        negative = "画面闪烁，过曝\n模糊，水印"
        result = self.execute(negative_prompt=negative)
        self.assertEqual(result[3], "台词\n\n结尾")
        self.assertEqual(self.text_encoder.encode.call_args_list, [call("CLIP", result[3]), call("CLIP", negative)])
        values = self.speech.execute.call_args.kwargs
        self.assertEqual((values["positive"], values["negative"]), ("encoded " + result[3], "encoded " + negative))

    def test_clip_order_keeps_all_images_and_skips_disabled_media(self):
        self.clip["images"] = [dict(kind="image", file="disabled", enabled=False),
                               dict(kind="video", file="dance")] + [
            dict(kind="image", file=str(i), use_prompt=False) for i in range(12)]
        self.execute()
        values = self.visual.execute.call_args.kwargs
        self.assertEqual((values["width"], values["height"], values["length"]), (576, 1024, 121))
        images = values["reference_images"]
        self.assertEqual([images[key] for key in sorted(images)], list(map(str, range(12))))
        self.assertEqual(values["reference_video"], "dance")
        self.assertIsNone(values["source_video"])
        self.loader.execute.assert_not_called()

    def test_source_and_reference_video(self):
        self.clip.update(clip_role="video_edit", end_ms=3000, videos=[dict(kind="video", file="source")])
        self.execute(width=832, height=480)
        values = self.visual.execute.call_args.kwargs
        self.assertEqual((values["width"], values["height"], values["length"]), (832, 480, 49))
        self.assertEqual(values["source_video"], "source")
        self.assertIsNone(values["reference_video"])
        self.clip["videos"].append(dict(kind="video", file="reference"))
        self.execute()
        self.assertEqual(self.visual.execute.call_args.kwargs["reference_video"], "reference")

    def test_frame_count_rounds_up_to_4n_plus_1_at_timeline_fps(self):
        for fps, duration_ms, frames, total in [
            (24, 0, 1, 1), (24, 1000, 24, 25), (24, 1042, 25, 25), (24, 1083, 26, 29),
            (16, 5000, 80, 81), (30, 5000, 150, 153), (23.976, 19435, 466, 469), (60, 1200, 72, 73),
        ]:
            with self.subTest(fps=fps, duration_ms=duration_ms):
                self.data["fps"] = fps
                self.clip["end_ms"] = self.clip["start_ms"] + duration_ms
                info = json.loads(self.execute()[4])
                self.assertEqual((info["fps"], info["clip_frames"], info["total_frames"]), (fps, frames, total))
                self.assertIsInstance(info["total_frames"], int)
                self.assertEqual(self.visual.execute.call_args.kwargs["length"], total)

    def test_audio_uses_clip_duration_even_when_the_track_is_shorter(self):
        self.clip.update(end_ms=2125, audios=[dict(source_end_ms=500)])
        self.data["fps"] = 30
        self.execute()
        values = self.speech.execute.call_args.kwargs
        self.assertEqual(values["length"], 37)
        self.assertEqual(values["audio_1"]["audio_samples"], 30000)
        self.assertEqual(self.interpolate.call_args.kwargs["output_len"], 94)
        self.assertEqual(self.encoder.encode_audio.return_value["audio_samples"], 16000)

    def test_native_audio_rate_preserves_encoder_output(self):
        self.data["fps"] = 16
        self.clip["audios"] = [dict(source_end_ms=500)]
        self.execute()
        self.interpolate.assert_not_called()
        self.assertIs(self.speech.execute.call_args.kwargs["audio_1"], self.encoder.encode_audio.return_value)

    def test_video_sampling_uses_the_project_rate_and_aligned_length(self):
        self.data["fps"] = 30
        self.clip["videos"] = [dict(kind="video", file="a.mp4"), dict(kind="video", file="b.mp4")]
        self.execute()
        self.assertEqual(self.sample_video.call_args_list, [
            call("a.mp4", 24, 30, 153 / 30), call("b.mp4", 24, 30, 153 / 30)])

    def test_video_markers_override_order_and_fill_only_the_free_slot(self):
        self.clip["images"] = [dict(kind="video", name="动作", file="dance.mp4"),
                               dict(kind="image", file="hero.png"),
                               dict(kind="video", name="原片", file="source.mp4")]
        for prompt in ("<rV> @动作。<Sv>　@原片。", "<RV>@动作 @原片", "@动作 <sv>  @原片",
                       "// <SV>@动作\n<rv>\t@动作 <sV>@原片"):
            with self.subTest(prompt=prompt):
                self.clip["prompt"] = prompt
                self.execute()
                values = self.visual.execute.call_args.kwargs
                self.assertEqual((values["source_video"], values["reference_video"]), ("source.mp4", "dance.mp4"))
                self.assertEqual(values["reference_images"], {"reference_image_0": "hero.png"})
        self.clip["prompt"] = "@原片 @动作"
        self.execute()
        values = self.visual.execute.call_args.kwargs
        self.assertEqual((values["source_video"], values["reference_video"]), ("dance.mp4", "source.mp4"))

    def test_single_video_uses_active_markers_including_timeline_aliases(self):
        self.data.update(materials=[dict(id="v", name="组合", prompt_aliases=["动作(2)"])],
                         prepend_prompt="<sv> @动作(2)", append_prompt="<Rv> @组合")
        self.clip.update(videos=[dict(id="v", kind="video", file="render.mp4")], prompt="// <rv>@组合",
                         clip_role="video_ref", use_append_prompt=False)
        self.execute()
        values = self.visual.execute.call_args.kwargs
        self.assertEqual((values["source_video"], values["reference_video"]), ("render.mp4", None))
        self.clip.update(clip_role="video_edit", use_prepend_prompt=False, use_append_prompt=True,
                         prompt="<sv>@组合", prompt_includes=[])
        self.execute()
        values = self.visual.execute.call_args.kwargs
        self.assertEqual((values["source_video"], values["reference_video"]), (None, "render.mp4"))

    def test_conflicting_and_invalid_video_markers(self):
        self.clip["videos"] = [dict(kind="video", file="a.mp4"), dict(kind="video", file="b.mp4")]
        self.clip["prompt"] = "<sv>@a.mp4 <SV> @b.mp4"
        with self.assertRaisesRegex(ValueError, "Only one video"):
            self.execute()
        self.clip["prompt"] = "<rv> @missing"
        with self.assertRaisesRegex(ValueError, "<rv>"):
            self.execute()

    def test_audio_mix_and_second_speaker_timing(self):
        self.clip["audios"] = [dict(source_end_ms=500), dict(source_end_ms=300, clip_offset_ms=750)]
        self.execute()
        self.loader.execute.assert_called_once_with("wav2vec2_large_english_fp16.safetensors")
        self.encoder.encode_audio.assert_called_once_with("mixed", 44100)
        values = self.speech.execute.call_args.kwargs
        self.assertTrue(values["mask_1"].all())
        self.assertNotIn("audio_2", values)
        self.execute(audio_encoder=self.encoder, mask_1="left", mask_2="right")
        self.loader.execute.assert_called_once()
        values = self.speech.execute.call_args.kwargs
        self.assertEqual((values["mask_1"], values["mask_2"], values["speaker_2_start_frame"]), ("left", "right", 18))
        self.assertEqual(self.editor._mix_audio_rows.call_args.args[0][0]["clip_offset_ms"], 0)

    def test_invalid_index(self):
        for index in (-1, 2):
            with self.assertRaisesRegex(ValueError, "out of range"):
                self.node.execute("CLIP", "vae", json.dumps(self.data), index)
