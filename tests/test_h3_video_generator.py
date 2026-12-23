import ast
import copy
import json
import logging
import math
import os
import re
from pathlib import Path
import secrets
import tempfile
from fractions import Fraction
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
import torch
import torchaudio
from test_h3_timing import h3
from test_h3_context_media import media

BACKEND = Path(__file__).resolve().parents[1] / "backend"


def load_definitions(name, scope):
    if name == "cap_h3_video_generator.py":
        scope.setdefault("sampling_strategy", sampling_scope["sampling_strategy"])
    path = BACKEND / name
    tree = ast.parse(path.read_text(encoding="utf-8"))
    tree.body = [n for n in tree.body if not isinstance(n, (ast.Import, ast.ImportFrom))]
    exec(compile(tree, str(path), "exec"), scope)
    return scope


sampling_scope = load_definitions("h3_sampling.py", dict(math=math, io=SimpleNamespace(ComfyNode=object)))


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.prepared = []
        self.saved = []
        self.events = []
        self.composed = []
        owner = self

        class Prepare:
            @staticmethod
            def INPUT_TYPES():
                return {"optional": {"strict_keyframes": (None, {"tooltip": "strict"})}}

            def execute(self, clip, vae, audio_vae, width, height, ref_size, data_json, index, **kw):
                data = json.loads(data_json)
                row = data["clips"][index]
                owner.prepared.append((width, height, row, kw))
                latent = owner.digital_latent if row.get("clip_role") == "digital_human" else "empty"
                audio = owner.digital_audio if row.get("clip_role") == "digital_human" else None
                frames = round((row["end_ms"] - row["start_ms"]) * data["fps"] / 1000)
                frames = (row.get("h3_timing") or {}).get("raw_frames", frames + (5 - frames) % 17)
                return ([["positive", {}]], latent, frames, row.get("h3_generated_prompt", row.get("prompt", "clip prompt")), None, None, audio, "",
                        (row.get("h3_timing") or {}).get("context_frames", 0), row.get("save_latent", False), row["seed"])

        class Save:
            def execute(self, frames_dir, fps, output, **kw):
                owner.saved.append((output, kw))
                return {"result": (output,), "ui": {"video": [{"filename": output, "type": "output"}]}}

        class Compose:
            def execute(self, data_json, **kw):
                owner.composed.append((json.loads(data_json), kw))
                return {"result": ("compose/final.mp4",), "ui": {"video": [{"filename": "final.mp4", "subfolder": "compose", "type": "output"}]}}

        scope = dict(copy=copy, json=json, math=math, secrets=secrets, Path=Path, H3_FPS=24,
                     os=SimpleNamespace(path=os.path, replace=Mock()),
                     expand_keyframe_runs=load_definitions("h3_keyframe_runs.py", dict(copy=copy, math=math, reference_context_media=media.reference_context_media, timing_from_filename=h3.timing_from_filename, plan_h3_clips=h3.plan_h3_clips))["expand_keyframe_runs"],
                     plan_h3_clips=h3.plan_h3_clips, timing_from_filename=h3.timing_from_filename,
                     _prev_clip_output_video_path=Mock(return_value=""),
                     _previous_reference_media=Mock(return_value=dict(videos=[], audios=[], duration_ms=0)),
                     folder_paths=SimpleNamespace(get_full_path_or_raise=lambda *a: "valid", get_output_directory=tempfile.gettempdir),
                     nodes=SimpleNamespace(MAX_RESOLUTION=16384), comfy=SimpleNamespace(model_management=SimpleNamespace(throw_exception_if_processing_interrupted=lambda: None)),
                     CAP_MiniMaxH3ReferenceToVideo=Prepare, CAP_SeqToVideo=Save, CAP_ComposeClipVideos=Compose,
                     CAP_SizeFromMegapixels=lambda: SimpleNamespace(execute=lambda *a: (608, 352, .2, 32)),
                     CAP_H3MotionContextRefine=lambda: SimpleNamespace(apply=lambda *a: (a[0],)),
                     EVENT_CLIP_RUNNING="running", notify_timeline=lambda event, **k: owner.events.append((event, k, len(owner.prepared))),
                     execution_graph=lambda *a: {}, timing_filename=lambda path, timing: path)
        config_scope = load_definitions("cap_h3_interpolation.py", {})
        scope["validate_interpolation_config"] = config_scope["validate_interpolation_config"]
        window_scope = load_definitions("h3_reference_windows.py", dict(
            io=SimpleNamespace(ComfyNode=object, NodeOutput=lambda value: (value,))))
        self.window_config = lambda **options: window_scope["CAP_H3OverlapWindowConfig"].execute(**options)[0]
        self.interpolation_node = config_scope["CAP_H3InterpolationConfig"]()
        scope["generate_h3_prompts"] = Mock()
        self.scope = load_definitions("cap_h3_video_generator.py", scope)
        scope["match_context_exposure"] = Mock(return_value=0)
        scope["_node_class"] = lambda name: object
        scope["latest_draft_for_clip"] = Mock(return_value=None)

        def call(name, records, **kw):
            owner.calls.append((name, kw))
            records[str(len(records))] = {"class_type": name, "inputs": {k: v for k, v in kw.items() if isinstance(v, (str, int, float, bool))}}
            if name == "SamplerCustomAdvanced":
                return "sampled", "denoised"
            if name == "LTXVSeparateAVLatent":
                return "video", "audio"
            if name == "MiniMaxH3MotionContextSaveLatent":
                return (kw["filename_prefix"] + ".safetensors",)
            if name == "MiniMaxH3MotionContextLoadLatent":
                return ({"samples": kw["latent_path"]},)
            return (name + "_output",)
        scope["_call"] = call
        self.node = scope["CAP_H3VideoGenerator"]()

    def run_node(self, rows=None, **kw):
        rows = rows or [{"id": "a", "start_ms": 0, "end_ms": 5000, "seed": -1}]
        rows = [{"output_video": f"project/{row['id']}.mp4", **row} for row in rows]
        data = {"width": 1376, "height": 768, "fps": kw.pop("fps", 24), "clips": rows}
        data["h3_generation"] = kw.pop("h3_generation", {})
        data["composition_clips"] = kw.pop("composition_clips", [])
        kw.setdefault("sampling_preview", False)
        kw.setdefault("base_model", "base")
        return self.node.generate("base", "clip", "vae", "audio_vae", json.dumps(data), **kw)

    def test_single_run_composes_existing_continuation_chain(self):
        catalog = [dict(id=cid, source_clip_id=cid, start_ms=i * 5000, end_ms=(i + 1) * 5000,
                        reference_previous=i > 0, output_video=__file__,
                        h3_timing={"previous_source_clip_id": "abc"[i - 1] if i else None})
                   for i, cid in enumerate("abc")]
        catalog.append(dict(id="unrelated", start_ms=20000, end_ms=25000, output_video="missing.mp4"))
        self.scope["folder_paths"].get_output_directory = lambda: "."
        result = self.run_node([dict(id="b", start_ms=5000, end_ms=10000)], composition_clips=catalog)
        self.assertEqual(len(self.prepared), 1)
        rows = self.composed[0][0]["clips"]
        self.assertEqual([self.scope["_clip_id"](row) for row in rows], list("abc"))
        self.assertEqual(rows[0]["output_video"], __file__)
        self.assertEqual(rows[1]["output_video"], result["result"][0][0])
        self.assertEqual(rows[2]["output_video"], __file__)
        self.assertEqual(result["result"][2], "compose/final.mp4")

    def test_missing_chain_video_does_not_export_partial_final(self):
        self.scope["folder_paths"].get_output_directory = lambda: "."
        catalog = [dict(id="a", output_video="missing.mp4"),
                   dict(id="b", reference_previous=True, h3_timing={"previous_source_clip_id": "a"})]
        result = self.run_node([dict(id="b", start_ms=5000, end_ms=10000)], composition_clips=catalog)
        self.assertEqual(len(self.prepared), 1)
        self.assertFalse(self.composed)
        self.assertEqual(result["result"][2], "")
        self.assertEqual(result["ui"]["h3_progress"][0]["warnings"][-1],
                         dict(code="missing_composition_video", clip_ids=["a"]))

    def test_chain_all_overrides_disabled_clips_across_tracks_and_gaps(self):
        rows = [{"id": "a", "start_ms": 0, "end_ms": 5000, "reference_previous": False},
                {"id": "b", "start_ms": 9000, "end_ms": 14000, "z_index": 2, "reference_previous": False},
                {"id": "c", "start_ms": 20000, "end_ms": 25000, "reference_previous": False}]
        result = self.run_node(rows, chain_all_clips=True)
        planned = json.loads(result["result"][1])["clips"]
        self.assertEqual([r["reference_previous"] for r in planned], [False, True, True])
        self.assertEqual([r["save_latent"] for r in planned], [True, True, False])
        self.assertEqual([r["h3_timing"]["previous_source_clip_id"] for r in planned], [None, "a", "b"])
        self.assertEqual([r["start_ms"] for r in planned], [0, 9000, 20000])
        self.assertIsNone(self.prepared[0][3]["context_latent"])
        self.assertIsNotNone(self.prepared[1][3]["context_latent"])
        self.assertIsNotNone(self.prepared[2][3]["context_latent"])
        self.assertEqual([v["clip_id"] for v in result["ui"]["clip_videos"]], ["a", "b", "c"])
        self.assertFalse(any(n == "NormalizeAudioLoudness" for n, _ in self.calls))
        self.assertFalse(rows[1]["reference_previous"], "only mutate execution data")

    def test_chain_all_regenerates_cached_previews_and_matches_two_pass_context(self):
        self.scope["latest_draft"] = Mock(side_effect=AssertionError("must resample the chain"))
        self.run_node([dict(id="a", start_ms=0, end_ms=5000, h3_drafts=[{"id": "old"}]),
                       dict(id="b", start_ms=5000, end_ms=10000)],
                      chain_all_clips=True, second_sampling=True, upscaler_model="up.safetensors")
        self.scope["latest_draft"].assert_not_called()
        loads = [kw["latent_path"] for name, kw in self.calls if name == "MiniMaxH3MotionContextLoadLatent"]
        self.assertEqual(len(loads), 2)
        self.assertEqual(os.path.basename(loads[0]), os.path.splitext(os.path.basename(self.saved[0][0]))[0] + "_low.safetensors")
        self.assertEqual(os.path.basename(loads[1]), os.path.splitext(os.path.basename(self.saved[0][0]))[0] + "_high.safetensors")

    def test_chain_all_draft_batches_start_independently(self):
        self.enable_drafts()
        lookup = self.scope["_node_class"] = Mock(return_value=object)
        self.run_node([dict(id="a", start_ms=0, end_ms=20000), dict(id="b", start_ms=20000, end_ms=40000)],
                      chain_all_clips=True, h3_generation={"action": "draft"}, preview_sampling_batch=2,
                      overlap_window_config=self.window_config())
        self.assertEqual([p[3]["context_latent"] for p in self.prepared], [None, "latent-0", None, "latent-2"])
        self.assertEqual(self.scope["save_draft"].call_count, 4)
        self.assertEqual(sum(n == "MiniMaxH3ContextWindows" for n, _ in self.calls), 4)
        for name in ("MiniMaxH3MotionContextSaveLatent", "MiniMaxH3MotionContextLoadLatent"):
            self.assertNotIn(name, [c.args[0] for c in lookup.call_args_list])
            self.assertNotIn(name, [n for n, _ in self.calls])

    def test_chain_all_preview_honors_manual_saves_and_existing_runtime_flags(self):
        self.enable_drafts()
        self.run_node([dict(id="a", start_ms=0, end_ms=5000, save_latent=True, save_latent_manual=False),
                       dict(id="b", start_ms=5000, end_ms=10000, save_latent=True)],
                      chain_all_clips=True, h3_generation={"action": "draft"}, overlap_window_config=self.window_config())
        self.assertEqual(self.prepared[1][3]["context_latent"], "latent-0")
        exports = [kw["filename_prefix"] for n, kw in self.calls if n == "MiniMaxH3MotionContextSaveLatent"]
        self.assertEqual(exports, [os.path.splitext(self.saved[1][0])[0]])

    def test_keyframe_preview_uses_interval_save_choice(self):
        self.enable_drafts()
        run = [dict(clip_id="a", fps=24, clip_start_ms=0, intervals=[
            dict(start_frame=0, end_frame=124),
            dict(start_frame=124, end_frame=240, generation=dict(referencePrevious=True, saveLatent=True))])]
        self.run_node([dict(id="a", start_ms=0, end_ms=10000, save_latent=True)],
                      h3_generation={"action": "draft", "keyframe_runs": run}, overlap_window_config=self.window_config())
        self.assertEqual(self.prepared[1][3]["context_latent"], "latent-0")
        exports = [kw["filename_prefix"] for n, kw in self.calls if n == "MiniMaxH3MotionContextSaveLatent"]
        self.assertEqual(exports, [self.scope["DRAFT_ROOT"] + "/1/a_kf2"])

    def test_saved_latent_does_not_make_next_clip_load_context(self):
        rows = [dict(id="a", start_ms=0, end_ms=5000, save_latent=True),
                dict(id="b", start_ms=5000, end_ms=10000, reference_previous=False)]
        for row in rows:
            row.update(source_clip_id=row["id"], preview_start_ms=row["start_ms"], preview_end_ms=row["end_ms"])
        self.scope["plan_h3_clips"](rows, 24)
        self.run_node(rows)
        self.assertTrue(any(name == "MiniMaxH3MotionContextSaveLatent" for name, _ in self.calls))
        self.assertFalse(any(name == "MiniMaxH3MotionContextLoadLatent" for name, _ in self.calls))
        self.assertTrue(all(p[3]["context_latent"] is None for p in self.prepared))
        self.assertNotIn("previous_output_video", self.prepared[1][2])

    def test_chain_all_off_preserves_clip_switches(self):
        self.run_node([{"id": "a", "start_ms": 0, "end_ms": 5000, "reference_previous": False},
                       {"id": "b", "start_ms": 5000, "end_ms": 10000, "reference_previous": False}])
        self.assertTrue(all(p[3]["context_latent"] is None for p in self.prepared))
        self.assertFalse(any(n == "MiniMaxH3MotionContextSaveLatent" for n, _ in self.calls))

    def test_auto_prompt_runs_inside_generator_before_prepare(self):
        config = {"skill": "camera"}
        def generate(clip, data, settings, progress=None):
            self.assertEqual(clip, "clip")
            self.assertIs(settings, config)
            self.assertEqual(self.prepared, [])
            progress('prompt_generate', 1, 1)
            data['clips'][0]['h3_generated_prompt'] = 'generated camera prompt'
        self.scope['generate_h3_prompts'].side_effect = generate
        result = self.run_node(auto_prompt_config=config)
        self.assertEqual(json.loads(result['result'][1])['clips'][0]['h3_generated_prompt'], 'generated camera prompt')

    def test_prompt_output_lists_actual_prompts_in_clip_order(self):
        result = self.run_node(rows=[dict(id='a', start_ms=0, end_ms=5000, prompt='manual text'),
                                    dict(id='b', start_ms=5000, end_ms=10000, prompt='draft text', h3_generated_prompt='generated text')])
        output = result['result'][3]
        self.assertEqual(output, f"// Clip a · {result['result'][0][0]}\nmanual text\n\n// Clip b · {result['result'][0][1]}\ngenerated text")
        self.assertNotIn('draft text', output)

    def enable_drafts(self):
        self.scope["DRAFT_ROOT"] = "capricorncd-timeline/h3_drafts"
        self.scope["read_draft"] = lambda version: {"id": version}
        self.scope["load_draft_latent"] = lambda manifest: "latent-" + manifest["id"]
        self.scope["save_draft"] = Mock(side_effect=lambda latent, data, index, *args: {
            "id": str(index), "clip_id": data["clips"][index]["id"], "seed": data["clips"][index]["seed"]})
        self.scope["finish_draft"] = lambda manifest, file: {**manifest, "file": file}

    def test_candidates_are_sequential_distinct_and_never_composed(self):
        self.enable_drafts()
        result = self.run_node(rows=[{"id": "a", "start_ms": 0, "end_ms": 5000, "seed": 42}],
            h3_generation={"action": "draft"}, preview_sampling_batch=3, first_pass_megapixels=.2,
            second_sampling=True, upscaler_model="none")
        self.assertEqual([kw["noise_seed"] for name, kw in self.calls if name == "RandomNoise"], [42, 43, 44])
        self.assertEqual(len(self.saved), 3)
        self.assertTrue(all(item[:2] == (608, 352) for item in self.prepared))
        self.assertEqual([call.args[0] for call in self.scope["save_draft"].call_args_list], ["denoised"] * 3)
        self.assertEqual(len({path for path, _ in self.saved}), 3)
        self.assertFalse(self.composed)
        self.assertEqual(len(json.loads(result["result"][1])["clips"]), 1)
        self.assertEqual(len(json.loads(result["result"][1])["clips"][0]["h3_drafts"]), 3)
        self.assertEqual(len(result["ui"]["clip_videos"]), 3)
        self.assertTrue(all("h3_draft" in item for item in result["ui"]["clip_videos"]))
        self.assertNotIn("MinimaxH3LatentUpscaler3D", [name for name, _ in self.calls])

    def test_normal_run_refines_preview_and_generates_other_clips(self):
        rows = [dict(id="a", start_ms=0, end_ms=5000, seed=42, h3_drafts=[{"id": "saved"}]),
                dict(id="b", start_ms=5000, end_ms=10000, seed=43)]
        def latest(data, row):
            saved = {**row, "seed": 91, "prompt": "saved prompt", "h3_refine_version": "saved"}
            return {**data, "clips": [saved]}, {"id": "saved", "width": 608, "height": 352}
        self.scope["latest_draft"] = latest
        self.scope["load_draft_latent"] = Mock(return_value="persisted-av-latent")
        self.run_node(rows=rows, upscaler_model="up.safetensors")
        samples = [kw for name, kw in self.calls if name == "SamplerCustomAdvanced"]
        self.assertEqual(len(samples), 2)
        self.assertEqual(samples[0]["sigmas"], "ManualSigmas_output")
        self.assertEqual([kw["noise_seed"] for name, kw in self.calls if name == "RandomNoise"], [91, 43])
        self.assertEqual(len(self.saved), 2)
        self.assertEqual(len(self.composed), 1)

    def test_invalid_previews_fall_back_to_normal_sampling(self):
        self.scope["latest_draft"] = Mock(return_value=None)
        self.run_node(rows=[dict(id="a", start_ms=0, end_ms=5000, h3_drafts=[{"id": "missing"}])])
        self.assertNotIn("ManualSigmas", [name for name, _ in self.calls])
        self.assertEqual(len(self.saved), 1)

    def test_keyframe_long_interval_saves_continuations_without_composing(self):
        result = self.run_node([dict(id="a", clip_role="video_ref", start_ms=0, end_ms=25000)])
        self.assertEqual(len(self.saved), 2)
        self.assertFalse(self.composed)
        self.assertEqual(sum(name == "MiniMaxH3MotionContextSaveLatent" for name, _ in self.calls), 1)
        self.assertEqual(sum(name == "MiniMaxH3MotionContextLoadLatent" for name, _ in self.calls), 1)
        videos = result["ui"]["clip_videos"]
        self.assertEqual([video["clip_id"] for video in videos], ["a"] * 2)
        self.assertEqual([video["keyframe_segment"]["start_frame"] for video in videos], [0, 300])
        self.assertEqual(videos[-1]["keyframe_segment"]["end_frame"], 600)
        for video in videos:
            segment = video["keyframe_segment"]
            self.assertGreaterEqual(segment["raw_frames"] - segment["trim_frames"], segment["end_frame"] - segment["start_frame"])

    def test_window_config_disabled_uses_duration_limit_for_keyframes(self):
        run = [dict(clip_id="a", fps=24, clip_start_ms=0, intervals=[dict(start_frame=120, end_frame=600)])]
        result = self.run_node([dict(id="a", clip_role="video_ref", start_ms=0, end_ms=25000)],
                               h3_generation={"keyframe_runs": run, "context_windows": self.window_config()},
                               overlap_window_config=self.window_config(enabled=False))
        segments = [v["keyframe_segment"] for v in result["ui"]["clip_videos"]]
        self.assertEqual([(s["start_frame"], s["end_frame"]) for s in segments], [(120, 360), (360, 600)])
        self.assertTrue(all(not p[3]["full_length_video_refs"] for p in self.prepared))
        self.assertNotIn("MiniMaxH3ContextWindows", [name for name, _ in self.calls])

    def test_keyframe_composition_uses_tail_only_without_changing_run_data(self):
        request = dict(keyframe_runs=[dict(clip_id="a", fps=24, clip_start_ms=0,
            intervals=[dict(start_frame=0, end_frame=120), dict(start_frame=120, end_frame=240)])])
        result = self.run_node([dict(id="a", start_ms=0, end_ms=10000)], h3_generation=request)
        self.assertEqual(result["result"][2], "compose/final.mp4")
        data, options = self.composed[0]
        self.assertTrue(options["trim_extends"])
        self.assertTrue(options["keep_final_tail"])
        self.assertEqual(len(data["clips"]), 2)
        self.assertTrue(all(r["compose_keyframe_tail_only"] for r in data["clips"]))
        self.assertTrue(all("compose_keyframe_tail_only" not in r for r in json.loads(result["result"][1])["clips"]))

    def test_single_keyframe_composes_existing_previous_video(self):
        with tempfile.TemporaryDirectory() as directory:
            filename = "first__h3v2_c0_r124_h0_t4_f24000_s1_n0.mp4"
            Path(directory, filename).touch()
            self.scope["folder_paths"].get_output_directory = lambda: directory
            self.scope["_prev_clip_output_video_path"].return_value = str(Path(directory, filename))
            request = dict(keyframe_runs=[dict(clip_id="a", fps=24, clip_start_ms=0,
                intervals=[dict(start_frame=120, end_frame=240, number=2,
                                generation=dict(referencePrevious=True), previous_output_video=filename)])])
            result = self.run_node([dict(id="a", start_ms=0, end_ms=10000)], h3_generation=request)
            self.assertEqual(len(self.prepared), 1)
            self.assertEqual(len(result["result"][0]), 1)
            self.assertEqual(result["result"][2], "compose/final.mp4")
            rows = self.composed[0][0]["clips"]
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["output_video"], filename)
            self.assertEqual(rows[0]["compose_keyframe_frames"], 102)
            self.assertEqual(rows[1]["compose_keyframe_frames"], 138)
            self.assertEqual(rows[0]["end_ms"], rows[1]["start_ms"])
            self.assertEqual(len(json.loads(result["result"][1])["clips"]), 1)

    def test_missing_keyframe_source_does_not_return_partial_composition(self):
        self.scope["folder_paths"].get_output_directory = lambda: "."
        self.scope["_prev_clip_output_video_path"].return_value = "removed-after-generation.mp4"
        request = dict(keyframe_runs=[dict(clip_id="a", fps=24, clip_start_ms=0,
            intervals=[dict(start_frame=120, end_frame=240, generation=dict(referencePrevious=True),
                            previous_output_video="missing__h3v2_c0_r124_h0_t4_f24000_s1_n0.mp4")])])
        result = self.run_node([dict(id="a", start_ms=0, end_ms=10000)], h3_generation=request)
        self.assertEqual(result["result"][2], "")
        self.assertFalse(self.composed)

    def test_keyframe_cuts_follow_next_context_start(self):
        plays = [78, 74, 131, 59, 96, 88]
        tails = [12, 6, 11, 3, 9, 6]
        raws = [90, 90, 158, 73, 124, 107]
        rows, start = [], 0
        for i, play in enumerate(plays):
            rows.append(dict(id=str(i), start_ms=round(start * 1000 / 24), end_ms=round((start + play) * 1000 / 24),
                keyframe_segment=dict(start_frame=start, end_frame=start + play),
                h3_timing=dict(play_frames=play, context_frames=22 if i else 0, context_carry_frames=tails[i-1] if i else 0,
                               raw_frames=raws[i], previous_source_clip_id=str(i-1) if i else None)))
            start += play
        original = copy.deepcopy(rows)
        result = self.scope["_keyframe_composition_rows"](rows, 24)
        self.assertEqual([r['compose_keyframe_frames'] for r in result], [68, 68, 136, 51, 102, 101])
        self.assertEqual(sum(r['compose_keyframe_frames'] for r in result[:-1]) + raws[-1], 532)
        self.assertEqual(rows, original)
        # No overlap removal when the next result is not a continuation of this row.
        rows[1]['h3_timing']['previous_source_clip_id'] = 'different'
        self.assertEqual(self.scope['_keyframe_composition_rows'](rows, 24)[0]['compose_keyframe_frames'], 78)
        # Interpolated output uses the same boundaries expressed in output frames.
        for row in original:
            for key in ('play_frames', 'context_frames', 'context_carry_frames', 'raw_frames'):
                row['h3_timing'][key] *= 2
        self.assertEqual([r['compose_keyframe_frames'] for r in self.scope['_keyframe_composition_rows'](original, 48)],
                         [136, 136, 272, 102, 204, 202])

    def test_15_second_boundary_and_window_opt_in(self):
        for duration, config, expected_parts, expected_windows in [
            (15000, None, 1, 0), (15042, None, 2, 0),
            (19435, self.window_config(enabled=False), 2, 0), (19435, self.window_config(), 1, 1),
        ]:
            with self.subTest(duration=duration, config=config):
                self.calls.clear()
                result = self.run_node([dict(id="dance", clip_role="video_ref", start_ms=0, end_ms=duration)],
                    overlap_window_config=config, h3_generation={"context_windows": self.window_config()})
                self.assertEqual(len(result["result"][0]), expected_parts)
                self.assertEqual(sum(n == "MiniMaxH3ContextWindows" for n, _ in self.calls), expected_windows)

    def test_manual_segment_duration_is_used(self):
        result = self.run_node([dict(id="a", clip_role="video_ref", start_ms=0, end_ms=25000)],
                               max_segment_seconds=10)
        videos = result["ui"]["clip_videos"]
        self.assertEqual([video["keyframe_segment"]["start_frame"] for video in videos], [0, 200, 400])

    def test_latent_name_matches_video_and_two_pass_names_do_not_collide(self):
        self.run_node([dict(id="a", start_ms=0, end_ms=5000, save_latent=True)])
        self.assertEqual(self.scope["os"].replace.call_args.args[1], os.path.normpath("project/a.safetensors"))
        self.scope["os"].replace.reset_mock()
        self.run_node([dict(id="b", start_ms=0, end_ms=5000, save_latent=True)], second_sampling=True, upscaler_model="up")
        self.assertEqual([call.args[1] for call in self.scope["os"].replace.call_args_list],
                         [os.path.normpath("project/b_low.safetensors"), os.path.normpath("project/b_high.safetensors")])

    def test_latent_rename_preserves_bytes_and_uses_actual_video_name(self):
        self.scope["os"] = os
        with tempfile.TemporaryDirectory() as folder:
            original = Path(folder) / "clip_low_00001.safetensors"
            original.write_bytes(b"latent-test-bytes")
            target = self.scope["_rename_context_latent"](str(original), "project/clip__h3v2_f48000.mp4", "_low")
            self.assertEqual(Path(target).name, "clip__h3v2_f48000_low.safetensors")
            self.assertEqual(Path(target).read_bytes(), b"latent-test-bytes")
            self.assertFalse(original.exists())

    def test_segmented_preview_batches_keep_continuation_order(self):
        self.enable_drafts()
        result = self.run_node([dict(id="a", start_ms=0, end_ms=25000, seed=10, clip_role="video_ref")],
            h3_generation={"action": "draft"}, preview_sampling_batch=2)
        videos = result["ui"]["clip_videos"]
        self.assertEqual([v["keyframe_segment"]["start_frame"] for v in videos], [0, 300, 0, 300])
        self.assertEqual([v["clip_id"] for v in videos], ["a"] * 4)
        calls = [name for name, _ in self.calls]
        self.assertEqual(calls.count("MiniMaxH3MotionContextLoadLatent"), 2)
        self.assertEqual(self.scope["save_draft"].call_count, 4)
        self.assertFalse(self.composed)

    def test_long_clip_preview_batches_generate_whole_candidates(self):
        self.enable_drafts()
        result = self.run_node([dict(id="a", start_ms=0, end_ms=25000, seed=10, clip_role="video_ref")],
            h3_generation={"action": "draft"}, preview_sampling_batch=2, overlap_window_config=self.window_config())
        videos = result["ui"]["clip_videos"]
        self.assertEqual([v["clip_id"] for v in videos], ["a", "a"])
        self.assertTrue(all(not v.get("keyframe_segment") for v in videos))
        self.assertEqual([call.args[5] for call in self.scope["save_draft"].call_args_list], [600, 600])
        self.assertNotIn("MiniMaxH3MotionContextLoadLatent", [name for name, _ in self.calls])
        self.assertFalse(self.composed)

    def test_long_clip_uses_one_output_and_windowed_models_for_both_passes_and_audio(self):
        self.scope["_node_class"] = lambda name: SimpleNamespace(INPUT_TYPES=lambda: {"optional": {"sequential_steps": ()}})
        result = self.run_node([dict(id="dance", clip_role="video_ref", start_ms=0, end_ms=19435)],
            overlap_window_config=self.window_config(long_video_mode="sequential", carry_frames=22), second_sampling=True, upscaler_model="up", audio_refine=True)
        self.assertEqual(len(result["result"][0]), 1)
        self.assertTrue(self.prepared[0][3]["full_length_video_refs"])
        windows = [kw for name, kw in self.calls if name == "MiniMaxH3ContextWindows"]
        self.assertEqual(len(windows), 2)
        self.assertEqual((windows[0]["context_length"], windows[0]["context_overlap"], windows[0]["sequential_steps"], windows[0]["carry_frames"]), (124, 39, 2, 22))
        self.assertEqual([kw["model"] for name, kw in self.calls if name in ("BasicGuider", "H3FrozenVideoCache")],
                         ["MiniMaxH3ContextWindows_output"] * 3)
        self.assertEqual(next(kw["model"] for name, kw in self.calls if name == "H3AudioRefineSampler"), "H3FrozenVideoCache_output")
        self.assertEqual(json.loads(self.saved[0][1]["metadata"])["context_windows"]["carry_frames"], 22)

    def test_refine_uses_current_wiring_even_when_the_draft_saved_window_settings(self):
        self.enable_drafts()
        rows = [dict(id="a", start_ms=0, end_ms=12000)]
        run = [dict(clip_id="a", fps=24, clip_start_ms=0, intervals=[dict(start_frame=0, end_frame=288)])]
        self.run_node(rows, h3_generation={"action": "draft", "keyframe_runs": run},
                      overlap_window_config=self.window_config(context_length=158))
        _, snapshot, _, _, _, _, *_ = self.scope["save_draft"].call_args.args
        self.assertEqual(snapshot["clips"][0]["keyframe_segment"]["parts"], 1)
        self.assertEqual(snapshot["h3_generation"]["context_windows"]["context_length"], 158)
        self.scope["restore_draft"] = self.scope["latest_draft"] = Mock(return_value=(snapshot, {"width": 608, "height": 352}))
        self.scope["load_draft_latent"] = Mock(return_value="saved-preview")
        rows[0]["h3_drafts"] = [{"id": "v1"}]
        for config, expected in ((None, []), (self.window_config(enabled=False), []), (self.window_config(), [124])):
            for action in ("normal", "refine"):
                with self.subTest(action=action, expected=expected):
                    self.calls.clear()
                    self.run_node(rows, h3_generation={"action": action, "version_id": "v1", "keyframe_runs": run},
                                  upscaler_model="up", overlap_window_config=config)
                    self.assertEqual([kw["context_length"] for name, kw in self.calls if name == "MiniMaxH3ContextWindows"], expected)
                    self.assertEqual(sum(name == "SamplerCustomAdvanced" for name, _ in self.calls), 1)

    def test_enabled_joint_starts_above_one_window(self):
        self.scope["folder_paths"] = SimpleNamespace(folder_names_and_paths={}, get_filename_list=lambda _: [])
        self.assertEqual(self.node.INPUT_TYPES()["optional"]["max_segment_seconds"][1]["default"], 15)
        self.assertNotIn("long_video_mode", self.node.INPUT_TYPES()["optional"])
        for frames, expected in ((124, []), (125, [(124, 39, True)])):
            with self.subTest(frames=frames):
                self.calls.clear()
                self.run_node([dict(id="a", start_ms=0, end_ms=round(frames * 1000 / 24))], overlap_window_config=self.window_config())
                self.assertEqual([(kw["context_length"], kw["context_overlap"], kw["freenoise"])
                                  for name, kw in self.calls if name == "MiniMaxH3ContextWindows"], expected)

    def test_preview_batch_defaults_to_one(self):
        self.enable_drafts()
        self.run_node(h3_generation={"action": "draft"})
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(self.scope["save_draft"].call_count, 1)

    def test_preview_batch_does_not_repeat_normal_generation(self):
        self.run_node(preview_sampling_batch=3)
        self.assertEqual(len(self.saved), 1)

    def test_refine_uses_saved_latent_seed_prompt_and_skips_first_sampling(self):
        manifest = {"id": "saved", "width": 608, "height": 352}
        def restore(data, version):
            self.assertEqual(version, "saved")
            data["clips"][0].update(seed=91, prompt="saved prompt", h3_refine_version=version)
            return data, manifest
        self.scope["restore_draft"] = restore
        self.scope["load_draft_latent"] = Mock(return_value="persisted-av-latent")
        result = self.run_node(h3_generation={"action": "refine", "version_id": "saved"}, upscaler_model="up.safetensors")
        self.assertTrue(result["result"][3].endswith("\nsaved prompt"))
        self.scope["generate_h3_prompts"].assert_not_called()
        samples = [kw for name, kw in self.calls if name == "SamplerCustomAdvanced"]
        self.assertEqual(len(samples), 1)
        self.assertEqual(samples[0]["sigmas"], "ManualSigmas_output")
        separate = next(kw for name, kw in self.calls if name == "LTXVSeparateAVLatent")
        self.assertEqual(separate["av_latent"], "persisted-av-latent")
        self.assertEqual(self.prepared[0][2]["prompt"], "saved prompt")
        self.assertEqual([kw["noise_seed"] for name, kw in self.calls if name == "RandomNoise"], [91])
        self.assertEqual(json.loads(self.saved[0][1]["metadata"])["h3_refine_version"], "saved")
        self.assertFalse(self.composed)

    def enable_interpolation(self, frames=124):
        self.scope["torch"] = torch
        self.scope["_node_class"] = lambda name: SimpleNamespace(INPUT_TYPES=lambda: {
            "required": {"ckpt_name": (self.interpolation_node.INPUT_TYPES()["required"]["rife_model"][0],)}})
        call = self.scope["_call"]
        def interpolate(name, records, **kw):
            result = call(name, records, **kw)
            if name == "VAEDecode":
                return (torch.arange(frames, dtype=torch.float32).reshape(frames, 1, 1, 1),)
            if name == "RIFE VFI":
                return (torch.arange((kw["frames"].shape[0] - 1) * kw["multiplier"] + 1,
                                    dtype=torch.float32).reshape(-1, 1, 1, 1),)
            return result
        self.scope["_call"] = interpolate
        self.saved_fps = []
        save = self.scope["CAP_SeqToVideo"].execute
        owner = self
        def save_with_fps(instance, frames_dir, fps, output, **kw):
            owner.saved_fps.append(fps)
            return save(instance, frames_dir, fps, output, **kw)
        self.scope["CAP_SeqToVideo"].execute = save_with_fps

    def test_interpolation_preserves_duration_audio_and_composition_timing(self):
        for multiplier in (2, 3, 4):
            with self.subTest(multiplier=multiplier):
                self.setUp()
                self.enable_interpolation()
                timing_scope = load_definitions("h3_timing.py", dict(re=re))
                self.scope["timing_filename"] = timing_scope["timing_filename"]
                timing = dict(version=2, fps=24, raw_frames=124, context_frames=0, context_carry_frames=0,
                              head_frames=0, tail_frames=4, play_frames=120, save_latent=False)
                rows = [dict(id="a", source_clip_id="a", start_ms=0, end_ms=5000, h3_timing=timing,
                             playback_spans=[dict(source_clip_id="a", start_frame=0, frame_count=120)])]
                rows.append(dict(id="b", start_ms=5000, end_ms=10000))
                result = self.run_node(rows, interpolation_config=self.interpolation_node.configure(interpolation_multiplier=multiplier)[0])
                self.assertEqual(self.saved_fps, [24 * multiplier, 24 * multiplier])
                images = self.saved[0][1]["images"]
                self.assertEqual(images.shape[0], 124 * multiplier)
                self.assertTrue((images[-multiplier:] == images[-1]).all())
                self.assertEqual(self.saved[0][1]["audio"], "VAEDecodeAudio_output")
                data = json.loads(result["result"][1])
                self.assertEqual(data["fps"], 24 * multiplier)
                self.assertEqual(data["clips"][0]["h3_timing"]["raw_frames"], 124 * multiplier)
                self.assertEqual(data["clips"][0]["playback_spans"][0]["frame_count"], 120 * multiplier)
                self.assertEqual(self.composed[0][0]["fps"], 24 * multiplier)
                saved_timing = timing_scope["timing_from_filename"](self.saved[0][0])
                self.assertEqual(timing_scope["trim_h3_video"](saved_timing, 124 * multiplier, 24 * multiplier), (0, 5))
                self.assertEqual(timing["raw_frames"], 124)
                phases = [d["phase"] for n, d, _ in self.events if n == "cat_h3_progress"]
                self.assertLess(phases.index("interpolate"), phases.index("save"))

    def test_generated_audio_uses_project_speed_before_interpolation(self):
        resample = load_definitions("cap_minimax_h3.py", dict(
            Fraction=Fraction, logging=logging, torch=torch, torchaudio=torchaudio,
            CAP_DataJsonClipParser=object))["_resample_audio_speed"]
        for fps, multiplier in ((16, 2), (16, 1), (30, 3), (23.976, 2)):
            with self.subTest(fps=fps, multiplier=multiplier):
                self.setUp()
                self.enable_interpolation(frames=73)
                self.scope["_resample_audio_speed"] = resample
                call = self.scope["_call"]
                # The 40 Hz audio latent rounds 73 H3 frames to 122 audio steps.
                sample_rate = 32000
                waveform = torch.zeros(1, 2, 122 * sample_rate // 40)
                waveform[..., sample_rate] = 1
                decoded = dict(waveform=waveform, sample_rate=sample_rate)
                self.scope["_call"] = lambda name, *args, **kw: (decoded,) if name == "VAEDecodeAudio" else call(name, *args, **kw)
                config = self.interpolation_node.configure(interpolation_multiplier=multiplier)[0] if multiplier > 1 else None
                self.run_node([dict(id="a", start_ms=0, end_ms=round(72 * 1000 / fps))],
                              fps=fps, interpolation_config=config)
                saved = self.saved[0][1]
                self.assertEqual(self.saved_fps[0], fps * multiplier)
                self.assertEqual(len(saved["images"]), 73 * multiplier)
                self.assertEqual(saved["audio"]["sample_rate"], sample_rate)
                audio = saved["audio"]["waveform"]
                self.assertEqual(audio.shape, (1, 2, round(73 * sample_rate / fps)))
                self.assertAlmostEqual(audio[0, 0].argmax().item(), 24 * sample_rate / fps, delta=1)

    def test_interpolation_keeps_latent_context_at_original_rate(self):
        self.enable_interpolation()
        rows = [dict(id="a", start_ms=0, end_ms=5000, save_latent=True),
                dict(id="b", start_ms=5000, end_ms=10000,
                     h3_timing=dict(version=2, fps=24, raw_frames=124, context_frames=22,
                                    context_carry_frames=0, head_frames=0, tail_frames=0,
                                    play_frames=102, save_latent=False, previous_source_clip_id="a"))]
        self.run_node(rows, interpolation_config=self.interpolation_node.configure()[0])
        loaded = [kw for name, kw in self.calls if name == "MiniMaxH3MotionContextLoadLatent"]
        self.assertEqual(len(loaded), 1)
        self.assertEqual(self.prepared[1][2]["h3_timing"]["context_frames"], 22)
        self.assertEqual(self.composed[0][0]["clips"][1]["h3_timing"]["context_frames"], 44)
        self.assertEqual(self.saved_fps, [48, 48])

    def test_interpolation_silent_output_and_disabled_interpolation(self):
        self.enable_interpolation()
        self.run_node(interpolation_config=self.interpolation_node.configure()[0],
                      generate_audio=False, compose_final=False)
        self.assertEqual(self.saved_fps, [48])
        self.assertIsNone(self.saved[0][1]["audio"])
        self.assertEqual(json.loads(self.saved[0][1]["metadata"])["h3_timing"]["raw_frames"], 248)
        self.calls.clear()
        self.run_node(interpolation_config=self.interpolation_node.configure(enabled=False)[0])
        self.assertNotIn("RIFE VFI", [name for name, _ in self.calls])

    def test_interpolation_rejects_invalid_config_and_exposes_only_socket(self):
        with self.assertRaisesRegex(ValueError, "connected H3 Interpolation Config"):
            self.run_node(interpolation_config={})
        self.assertEqual(self.calls, [])
        self.scope["folder_paths"].folder_names_and_paths = {}
        self.scope["folder_paths"].get_filename_list = lambda name: []
        inputs = self.node.INPUT_TYPES()["optional"]
        self.assertNotIn("frame_interpolation", inputs)
        self.assertEqual(inputs["interpolation_config"][0], "CAP_H3_INTERPOLATION_CONFIG")
        self.assertNotIn("rife_model", inputs)
        self.assertNotIn("interpolation_multiplier", inputs)
        with self.assertRaises(ValueError):
            self.interpolation_node.configure(rife_model="../invalid")

    def test_interpolation_rejects_invalid_parameters_before_sampling(self):
        for kw in ({"rife_model": "../outside.pth"}, {"interpolation_multiplier": 1},
                   {"interpolation_multiplier": 2.5}, {"rife_scale_factor": 0},
                   {"rife_clear_cache_after_n_frames": 0}):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.run_node(interpolation_config={**self.interpolation_node.configure()[0], **kw})
        self.assertEqual(self.calls, [])

    def test_digital_human_locks_both_passes_and_saves_source_audio(self):
        self.enable_interpolation()
        source = {"waveform": "original", "sample_rate": 44100}
        self.digital_audio = source
        self.digital_latent = {"samples": SimpleNamespace(unbind=lambda: ("video", "encoded_source"))}
        self.scope["_lock_audio"] = Mock(return_value="locked_refine")
        self.run_node(rows=[{"id": "a", "start_ms": 0, "end_ms": 5000, "seed": 1,
                             "clip_role": "digital_human"}], second_sampling=True, upscaler_model="upscaler",
                      audio_refine=True, face_refine_config={"configured": True},
                      fps=16, interpolation_config=self.interpolation_node.configure()[0])
        self.assertEqual(self.saved_fps, [32])
        sampled = [kw["latent_image"] for name, kw in self.calls if name == "SamplerCustomAdvanced"]
        self.assertEqual(sampled, [self.digital_latent, "locked_refine"])
        self.assertIs(self.saved[0][1]["audio"], source)
        names = [name for name, _ in self.calls]
        self.assertNotIn("VAEDecodeAudio", names)
        self.assertNotIn("H3AudioRefineSampler", names)


    def test_lora_is_external_and_audio_repair_uses_separate_base(self):
        data = {"width": 1376, "height": 768, "fps": 24,
                "clips": [{"id": "a", "start_ms": 0, "end_ms": 5000, "output_video": "project/a.mp4"}]}
        self.node.generate("with-lora", "clip", "vae", "audio_vae", json.dumps(data),
                           base_model="unpatched", sampling_preview=False, audio_refine=True,
                           second_sampling=True, upscaler_model="up")
        shifts = [kw["model"] for name, kw in self.calls if name == "MiniMaxH3SigmaShift"]
        self.assertEqual(shifts, ["with-lora", "unpatched"])
        self.assertEqual(next(kw["model"] for name, kw in self.calls if name == "BasicScheduler"), "unpatched")
        self.assertFalse(any(name == "LoraLoaderModelOnly" for name, _ in self.calls))

    def test_audio_repair_defaults_to_incoming_lora_model(self):
        data = {"width": 1376, "height": 768, "fps": 24,
                "clips": [{"id": "a", "start_ms": 0, "end_ms": 5000, "output_video": "project/a.mp4"}]}
        self.node.generate("with-lora", "clip", "vae", "audio_vae", json.dumps(data),
                           sampling_preview=False, audio_refine=True,
                           second_sampling=True, upscaler_model="up")
        shifts = [kw["model"] for name, kw in self.calls if name == "MiniMaxH3SigmaShift"]
        self.assertEqual(shifts, ["with-lora", "with-lora"])
        self.assertEqual(next(kw["model"] for name, kw in self.calls if name == "BasicScheduler"), "with-lora")
        self.assertTrue(any(name == "H3AudioRefineSampler" for name, _ in self.calls))

    def test_audio_config_without_cache_preserves_repair(self):
        config = dict(steps=5, audio_denoise=0.3, cache_mode="off")
        self.run_node(audio_refine_config=config)
        self.assertNotIn("H3FrozenVideoCache", [name for name, _ in self.calls])
        repair = next(kw for name, kw in self.calls if name == "H3AudioRefineSampler")
        self.assertEqual(repair["steps"], 5)
        self.assertEqual(repair["audio_denoise"], 0.3)

    def test_audio_config_selects_cache_backend(self):
        self.run_node(audio_refine_config=dict(steps=3, audio_denoise=0.5, cache_mode="ram"))
        cache = next(kw for name, kw in self.calls if name == "H3FrozenVideoCache")
        self.assertEqual(cache["backend"], "ram")

    def test_silent_mode_ignores_audio_config(self):
        self.run_node(generate_audio=False, audio_refine_config=dict(steps=3, audio_denoise=0.5, cache_mode="off"))
        self.assertNotIn("H3AudioRefineSampler", [name for name, _ in self.calls])

    def test_silent_mode_still_skips_repair_without_base(self):
        self.run_node(audio_refine=True, generate_audio=False, base_model=None)
        self.assertFalse(any(name == "H3AudioRefineSampler" for name, _ in self.calls))
        self.assertEqual(next(kw["model"] for name, kw in self.calls if name == "BasicScheduler"), "base")

    def test_schema_has_no_internal_lora_controls(self):
        self.scope["folder_paths"] = SimpleNamespace(folder_names_and_paths={}, get_filename_list=lambda _: [])
        schema = self.node.INPUT_TYPES()
        self.assertNotIn("lora_name", schema["required"])
        self.assertNotIn("lora_strength", schema["required"])
        self.assertNotIn("filename_prefix", schema["required"])
        self.assertNotIn("first_pass_steps", schema["required"])
        self.assertEqual(schema["optional"]["base_model"][0], "MODEL")
        self.assertNotIn("motion_deblur", schema["optional"])
        self.assertNotIn("selflift_config", schema["optional"])
        self.assertNotIn("face_refine", schema["optional"])
        self.assertNotIn("sampling_mode", schema["optional"])

    def enable_face_refine(self):
        self.scope["FACE_NODES"] = ("H3FaceTrackCrop", "H3PerFrameDenoise", "H3FaceStitch")
        self.scope["nodes"].NODE_CLASS_MAPPINGS = dict.fromkeys(self.scope["FACE_NODES"], object)
        self.scope["validate_face_config"] = lambda config: config or (_ for _ in ()).throw(ValueError("config required"))
        self.node._refine_faces = Mock(return_value="face-images")

    def test_face_without_config_is_disabled(self):
        self.scope["validate_face_config"] = Mock(side_effect=AssertionError("must not validate"))
        self.run_node(face_refine_config=None)
        self.scope["validate_face_config"].assert_not_called()
        self.assertFalse(json.loads(self.saved[0][1]["metadata"])["face_refine"])

    def test_face_invalid_config_or_missing_plugin_fails_before_sampling(self):
        self.enable_face_refine()
        with self.assertRaisesRegex(ValueError, "config"):
            self.run_node(face_refine_config={})
        self.scope["nodes"].NODE_CLASS_MAPPINGS = {}
        with self.assertRaisesRegex(RuntimeError, "H3-FaceRefine"):
            self.run_node(face_refine_config={"configured": True})
        self.assertEqual(self.calls, [])

    def test_face_uses_repaired_audio_and_final_context_pixels(self):
        self.enable_face_refine()
        self.run_node([{"id": "a", "start_ms": 0, "end_ms": 5000, "save_latent": True}],
                      face_refine_config={"configured": True}, audio_refine=True)
        self.assertEqual(self.node._refine_faces.call_args.args[2], "H3AudioRefineSampler_output")
        self.assertEqual([kw["pixels"] for n, kw in self.calls if n == "VAEEncode"], ["face-images"])
        self.assertEqual(self.saved[0][1]["images"], "face-images")
        self.assertEqual(self.saved[0][1]["audio"], "VAEDecodeAudio_output")
        self.assertTrue(json.loads(self.saved[0][1]["metadata"])["face_refine"])

    def test_face_silent_two_size_context(self):
        self.enable_face_refine()
        self.run_node([{"id": "a", "start_ms": 0, "end_ms": 5000, "save_latent": True}],
                      face_refine_config={"configured": True},
                      generate_audio=False, second_sampling=True, upscaler_model="up")
        self.assertEqual(self.node._refine_faces.call_args.args[3], "VAEDecode_output")
        self.assertEqual([kw["pixels"] for n, kw in self.calls if n == "VAEEncode"], ["face-images", "ImageScale_output"])
        self.assertFalse(any(n == "VAEDecodeAudio" for n, _ in self.calls))

    def test_output_path_is_required_before_any_clip_is_sampled(self):
        for path in (None, "", "   ", 123):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "Clip b.*output_video"):
                self.run_node([{"id": "a", "start_ms": 0, "end_ms": 5000},
                               {"id": "b", "start_ms": 5000, "end_ms": 10000, "output_video": path}])
        self.assertEqual(self.prepared, [])
        self.assertEqual(self.saved, [])

    def test_uses_data_json_output_path_without_a_fallback(self):
        result = self.run_node([{"id": "a", "start_ms": 0, "end_ms": 5000,
                                 "output_video": "项目/指定片段.mp4"}])
        self.assertEqual(self.saved[0][0], "项目/指定片段.mp4")
        self.assertEqual(result["result"][0], ["项目/指定片段.mp4"])

    def test_internal_preview_uses_current_frames_and_same_clone_for_both_passes(self):
        preview = Mock()
        preview.patch.side_effect = lambda model, *a, **kw: (model,)
        models = []
        class Model:
            def clone(self):
                clone = SimpleNamespace(remove_wrappers_with_key=Mock())
                models.append(clone)
                return clone
        model = Model()
        windowed_model = Model()
        call = self.scope["_call"]
        def call_with_models(name, records, **kw):
            if name == "MiniMaxH3SigmaShift":
                return (model,)
            if name == "MiniMaxH3ContextWindows":
                return (windowed_model,)
            return call(name, records, **kw)
        self.scope["_call"] = call_with_models
        self.scope["CAP_ModelPreviewOverride"] = lambda: preview
        self.scope["WrappersMP"] = SimpleNamespace(OUTER_SAMPLE="outer")
        prepare = self.scope["CAP_MiniMaxH3ReferenceToVideo"].execute
        def varying_frames(*args, **kw):
            result = list(prepare(*args, **kw))
            result[2] = 124 + args[8] * 17
            return tuple(result)
        self.scope["CAP_MiniMaxH3ReferenceToVideo"].execute = varying_frames
        rows = [{"id": "a", "start_ms": 0, "end_ms": 5000}, {"id": "b", "start_ms": 5000, "end_ms": 11000}]
        self.run_node(rows, sampling_preview=True, preview_tiny_vae="taeh3.safetensors", unique_id="execution", overlap_window_config=self.window_config(),
                      dynprompt=SimpleNamespace(get_display_node_id=lambda _: "12:34"),
                      second_sampling=True, upscaler_model="up", audio_refine=True)
        self.assertEqual([c.args[4] for c in preview.patch.call_args_list], [124, 141])
        self.assertEqual([c.args[5] for c in preview.patch.call_args_list], [24, 24])
        ids = [c.kwargs["unique_id"] for c in preview.patch.call_args_list]
        self.assertNotEqual(ids[0], ids[1])
        self.assertTrue(all(i.startswith("12:34::h3:") for i in ids))
        self.assertTrue(all(c.kwargs["tiny_vae"] == "taeh3.safetensors" for c in preview.patch.call_args_list))
        for clone in models:
            clone.remove_wrappers_with_key.assert_called_once_with("outer", "kj_preview_override")
        guiders = [kw["model"] for name, kw in self.calls if name == "BasicGuider"]
        self.assertEqual(guiders, [models[0], models[0], models[1], models[1]])
        self.assertEqual([kw["model"] for name, kw in self.calls if name == "H3FrozenVideoCache"], [model, windowed_model])
        starts = [e for e in self.events if e[0] == "cat_h3_preview_started"]
        self.assertEqual([e[1]["preview_id"] for e in starts], ids)
        self.assertEqual([e[1]["node_id"] for e in starts], ["12:34", "12:34"])
        self.assertEqual([e[1]["clip_id"] for e in starts], ["a", "b"])

    def test_preview_off_does_not_require_kj(self):
        lookup = Mock(return_value=object)
        self.scope["_node_class"] = lookup
        self.run_node(sampling_preview=False)
        self.assertNotIn("ModelPreviewOverrideKJ", [c.args[0] for c in lookup.call_args_list])
        self.assertFalse(any(e[0] == "cat_h3_preview_started" for e in self.events))

    def test_single_pass_seed_and_output_contract(self):
        result = self.run_node(steps="4")
        row = json.loads(result["result"][1])["clips"][0]
        self.assertEqual((row["start_ms"], row["end_ms"]), (0, 5000))
        self.assertGreaterEqual(row["seed"], 0)
        self.assertEqual(self.saved[0][1]["seed"], row["seed"])
        self.assertEqual(result["result"][0], [row["output_video"]])
        self.assertEqual(self.node.OUTPUT_IS_LIST, (True, False, False, False))
        self.assertFalse(any(n == "MinimaxH3LatentUpscaler3D" for n, _ in self.calls))
        self.assertEqual(next(k["steps"] for n, k in self.calls if n == "BasicScheduler"), 4)

    def test_two_pass_reuses_noise_and_full_schedule_denoised_output(self):
        self.run_node(second_sampling=True, steps="8", upscaler_model="up.safetensors",
                      audio_refine=True)
        samples = [kw for n, kw in self.calls if n == "SamplerCustomAdvanced"]
        self.assertEqual(len(samples), 2)
        self.assertEqual(samples[0]["noise"], samples[1]["noise"])
        self.assertEqual(next(k["av_latent"] for n, k in self.calls if n == "LTXVSeparateAVLatent"), "denoised")
        self.assertEqual(next(k["steps"] for n, k in self.calls if n == "BasicScheduler"), 8)
        self.assertEqual(samples[0]["sigmas"], "BasicScheduler_output")
        self.assertFalse(any(n == "SplitSigmas" for n, _ in self.calls))
        seed = self.saved[0][1]["seed"]
        self.assertEqual(next(k["seed"] for n, k in self.calls if n == "H3AudioRefineSampler"), seed)

    def test_single_pass_ignores_first_pass_megapixels(self):
        size = Mock()
        self.scope["CAP_SizeFromMegapixels"] = size
        self.run_node(second_sampling=False, steps="4", first_pass_megapixels=0.01)
        size.assert_not_called()
        self.assertEqual([(w, h) for w, h, _, _ in self.prepared], [(1376, 768)])
        self.assertEqual(next(k["steps"] for n, k in self.calls if n == "BasicScheduler"), 4)
        self.assertEqual(sum(n == "SamplerCustomAdvanced" for n, _ in self.calls), 1)

    def test_two_pass_uses_low_resolution_then_project_dimensions(self):
        size = Mock(return_value=SimpleNamespace(execute=Mock(return_value=(608, 352, .2, 32))))
        self.scope["CAP_SizeFromMegapixels"] = size
        self.run_node(second_sampling=True, upscaler_model="up", first_pass_megapixels=0.2, steps="4")
        size.return_value.execute.assert_called_once_with(1376, 768, 0.2, 32)
        self.assertEqual([(w, h) for w, h, _, _ in self.prepared], [(608, 352)])
        upscale = next(k for n, k in self.calls if n == "MinimaxH3LatentUpscaler3D")
        self.assertEqual((upscale["mode"]["width"], upscale["mode"]["height"]), (1376, 768))
        self.assertEqual(next(k["steps"] for n, k in self.calls if n == "BasicScheduler"), 4)

    def test_silent_video_skips_audio_work_and_dependencies(self):
        lookup = Mock(return_value=object)
        self.scope["_node_class"] = lookup
        rows = [{"id": "a", "start_ms": 0, "end_ms": 5000, "save_latent": True},
                {"id": "b", "start_ms": 5000, "end_ms": 10000,
                 "h3_timing": {"context_frames": 22, "previous_source_clip_id": "a"}}]
        result = self.run_node(rows, generate_audio=False, audio_refine=True,
                               second_sampling=True, upscaler_model="up")
        skipped = {"H3FrozenVideoCache", "H3AudioRefineSampler", "VAEDecodeAudio", "NormalizeAudioLoudness"}
        self.assertTrue(skipped.isdisjoint(name for name, _ in self.calls))
        self.assertTrue(skipped.isdisjoint(c.args[0] for c in lookup.call_args_list))
        self.assertTrue(all(kw["audio"] is None for _, kw in self.saved))
        self.assertFalse(self.composed[0][1]["use_original_audio"])
        for _, kw in self.saved:
            metadata = json.loads(kw["metadata"])
            self.assertFalse(metadata["generate_audio"])
            self.assertFalse(metadata["audio_refine"])
            self.assertNotIn("normalize_audio", metadata)
        self.assertEqual(sum(n == "SamplerCustomAdvanced" for n, _ in self.calls), 4)
        self.assertEqual(sum(n == "MiniMaxH3MotionContextLoadLatent" for n, _ in self.calls), 2)
        self.assertEqual(sum(n == "LTXVConcatAVLatent" for n, _ in self.calls), 2)
        self.assertFalse(any(n == "cat_h3_progress" and d["phase"] == "audio" for n, d, _ in self.events))
        self.assertEqual(result["ui"]["h3_progress"][0]["percent"], 100)

    def test_saves_videos_without_sidecar(self):
        self.run_node()
        self.assertTrue(self.saved)
        self.assertTrue(all(not options["save_sidecar"] for _, options in self.saved))
        self.assertTrue(all(not options["save_sidecar"] for _, options in self.composed))

    def test_audio_generation_without_repair(self):
        self.run_node([{"id": "a", "start_ms": 0, "end_ms": 5000},
                       {"id": "b", "start_ms": 5000, "end_ms": 10000}], generate_audio=True, audio_refine=False)
        self.assertTrue(any(n == "VAEDecodeAudio" for n, _ in self.calls))
        self.assertFalse(any(n in ("H3AudioRefineSampler", "H3FrozenVideoCache") for n, _ in self.calls))
        self.assertEqual(self.saved[0][1]["audio"], "VAEDecodeAudio_output")
        self.assertTrue(self.composed[0][1]["use_original_audio"])

    def test_silent_single_pass_without_compose(self):
        self.run_node(generate_audio=False, compose_final=False, audio_refine=True)
        self.assertIsNone(self.saved[0][1]["audio"])
        self.assertEqual(self.composed, [])
        self.assertEqual(sum(n == "SamplerCustomAdvanced" for n, _ in self.calls), 1)

    def test_exact_context_owner_even_with_interleaved_track(self):
        rows = [
            {"id": "a", "start_ms": 0, "end_ms": 5000, "save_latent": True},
            {"id": "other", "start_ms": 0, "end_ms": 5000, "save_latent": True, "z_index": 1},
            {"id": "b", "start_ms": 5000, "end_ms": 10000,
             "h3_timing": {"context_frames": 22, "previous_source_clip_id": "a"}},
        ]
        self.run_node(rows, second_sampling=True, upscaler_model="up.safetensors")
        saves = [k["filename_prefix"] for n, k in self.calls if n == "MiniMaxH3MotionContextSaveLatent"]
        loads = [k["latent_path"] for n, k in self.calls if n == "MiniMaxH3MotionContextLoadLatent"]
        self.assertEqual(loads, [os.path.normpath(path + ".safetensors") for path in saves[:2]])
        self.assertNotIn(saves[2] + ".safetensors", loads)

    def test_linked_clip_regenerates_instead_of_reusing_old_preview(self):
        self.scope["latest_draft"] = Mock()
        rows = [{"id": "a", "start_ms": 0, "end_ms": 6000, "save_latent": True},
                {"id": "b", "start_ms": 6000, "end_ms": 13000, "reference_previous": True,
                 "h3_timing": {"context_frames": 22, "previous_source_clip_id": "a"},
                 "h3_drafts": [{"id": "old-preview"}]}]
        self.run_node(rows, compose_final=False)
        self.scope["latest_draft"].assert_not_called()
        self.assertEqual(len(self.saved), 2)
        self.assertEqual([row["id"] for _, _, row, _ in self.prepared], ["a", "b"])

    def test_continuation_uses_video_just_saved_by_predecessor(self):
        with tempfile.TemporaryDirectory() as directory:
            actual = Path(directory, "clip_6_saved.mp4")
            save = self.scope["CAP_SeqToVideo"]().execute
            def save_video(frames_dir, fps, output, **kwargs):
                if kwargs["clip_id_or_json"] == "clip_6":
                    actual.touch()
                    output = str(actual)
                return save(frames_dir, fps, output, **kwargs)
            self.scope["CAP_SeqToVideo"] = lambda: SimpleNamespace(execute=save_video)
            self.scope["_prev_clip_output_video_path"].side_effect = (
                lambda data, index, path: path if Path(path).is_file() else "")
            rows = [dict(id="clip_6", start_ms=0, end_ms=5000),
                    dict(id="other_track", start_ms=0, end_ms=5000, z_index=1),
                    dict(id="clip_5", start_ms=5000, end_ms=10000, reference_previous=True,
                         previous_output_video="stale.mp4",
                         h3_timing=dict(context_frames=22, previous_source_clip_id="clip_6"))]
            result = self.run_node(rows)
            successor = self.prepared[-1][2]
            self.assertEqual(successor["h3_timing"]["context_frames"], 22)
            self.assertEqual(successor["previous_output_video"], str(actual))
            self.assertEqual(result["ui"]["h3_progress"][0]["warnings"], [])
            self.scope["latest_draft_for_clip"].assert_not_called()

    def test_legacy_continuation_can_use_previous_video_without_save_latent(self):
        earlier = [dict(id="clip_6", start_ms=0, end_ms=5000, save_latent=False)]
        row = dict(id="clip_5", start_ms=5000, end_ms=10000, h3_motion_context_length=22)
        self.assertEqual(self.scope["_context_source"](row, earlier), "clip_6")
        row["reference_previous"] = False
        self.assertEqual(self.scope["_context_source"](row, earlier), "")

    def test_draft_continuation_uses_its_own_candidates_saved_preview(self):
        self.enable_drafts()
        rows = [dict(id="clip_6", start_ms=0, end_ms=5000, save_latent=True),
                dict(id="clip_5", start_ms=5000, end_ms=10000, reference_previous=True,
                     h3_timing=dict(context_frames=22, previous_source_clip_id="clip_6"))]
        result = self.run_node(rows, h3_generation={"action": "draft"}, preview_sampling_batch=2)
        self.assertEqual([p[3]["context_latent"] for p in self.prepared], [None, "latent-0", None, "latent-2"])
        paths = result["result"][0]
        self.assertEqual([self.prepared[i][2]["previous_output_video"] for i in (1, 3)], [paths[0], paths[2]])
        self.assertEqual(result["ui"]["h3_progress"][0]["warnings"], [])

    def test_continuation_across_whole_clip_and_keyframe_boundaries(self):
        rows = [dict(id=cid, source_clip_id=cid, start_ms=i*5000, end_ms=(i+1)*5000,
                     preview_start_ms=i*5000, preview_end_ms=(i+1)*5000, reference_previous=i >= 2)
                for i, cid in enumerate(("first", "clip_6", "clip_5", "last"))]
        h3.plan_h3_clips(rows, 24)
        request = dict(keyframe_runs=[dict(clip_id="clip_6", clip_start_ms=5000, fps=24, intervals=[
            dict(start_frame=0, end_frame=60, previous_clip_id="first", previous_end_frame=120,
                 generation=dict(referencePrevious=True)),
            dict(start_frame=60, end_frame=120, generation=dict(referencePrevious=True))])])
        result = self.run_node(rows, h3_generation=request, compose_final=False)
        prepared = [r for _, _, r, _ in self.prepared]
        for prev, current in zip(prepared, prepared[1:]):
            self.assertEqual(current["h3_timing"]["previous_source_clip_id"], prev["source_clip_id"])
            self.assertEqual(current["h3_timing"]["context_carry_frames"], prev["h3_timing"]["tail_frames"])
        self.assertTrue(all(p[3]["context_latent"] is not None for p in self.prepared[1:]))
        self.assertEqual(result["ui"]["h3_progress"][0]["warnings"], [])

    def test_missing_chain_generates_independently_with_persistent_warning(self):
        self.run_node([{"id": "b", "reference_previous": True, "start_ms": 5000, "end_ms": 10000,
                        "h3_timing": {"context_frames": 22, "previous_source_clip_id": "a"}}])
        row = self.prepared[0][2]
        self.assertEqual(row["h3_timing"]["context_frames"], 0)
        self.assertEqual(row["h3_timing"]["context_carry_frames"], 0)
        self.assertEqual(row["h3_timing"]["play_frames"], 120)
        self.assertEqual(row["playback_spans"][0]["start_frame"], 0)
        self.assertEqual(row["h3_motion_context_length"], 0)
        self.assertTrue(self.saved)
        updates = [data for name, data, _ in self.events if name == "cat_h3_progress"]
        self.assertEqual(updates[-1]["phase"], "done")
        self.assertTrue(all(data["warnings"] == [dict(code="missing_context", clip_id="b", previous_clip_id="a")]
                            for data in updates))

    def test_missing_keyframe_context_file_generates_independently(self):
        self.run_node([dict(id='b', reference_previous=True, start_ms=5000, end_ms=10000,
            previous_output_video='missing.mp4', keyframe_segment=dict(clip_id='parent', start_frame=120, end_frame=240, fps=24),
            h3_timing=dict(context_frames=22, previous_source_clip_id='a'))])
        row = self.prepared[0][2]
        self.assertEqual(row['h3_timing']['context_frames'], 0)
        self.assertEqual(row['h3_timing']['play_frames'], 120)
        self.assertNotIn('previous_output_video', row)
        self.assertTrue(self.saved)

    def test_missing_context_replans_following_chain(self):
        self.run_node([{"id": "b", "reference_previous": True, "start_ms": 5000, "end_ms": 10000, "save_latent": True,
                        "h3_timing": {"context_frames": 22, "previous_source_clip_id": "a"}},
                       {"id": "c", "reference_previous": True, "start_ms": 10000, "end_ms": 15000, "h3_motion_context_length": 22,
                        "h3_timing": {"context_frames": 22, "previous_source_clip_id": "b"}}])
        self.assertEqual(self.prepared[0][2]["h3_timing"]["context_frames"], 0)
        self.assertEqual(self.prepared[1][2]["h3_timing"]["previous_source_clip_id"], "b")
        self.assertTrue(any(name == "MiniMaxH3MotionContextLoadLatent" for name, _ in self.calls))

    def test_single_clip_uses_existing_previous_video_in_both_passes(self):
        self.scope["_prev_clip_output_video_path"].return_value = "previous.mp4"
        row = {"id": "b", "start_ms": 5000, "end_ms": 10000,
               "previous_output_video": "previous.mp4",
               "h3_timing": {"context_frames": 22, "previous_source_clip_id": "a"}}
        self.run_node([row], second_sampling=True, upscaler_model="up.safetensors")
        self.assertEqual([(w, h) for w, h, _, _ in self.prepared], [(608, 352), (1376, 768)])
        self.assertTrue(all(r["previous_output_video"] == "previous.mp4" for _, _, r, _ in self.prepared))
        self.scope["match_context_exposure"].assert_called_once_with("VAEDecode_output", "previous.mp4", 22, 24)
        self.assertFalse(any(n == "MiniMaxH3MotionContextLoadLatent" for n, _ in self.calls))
        self.assertTrue(self.saved)

    def test_separate_run_reuses_selected_videos_matching_latents_per_pass(self):
        import numpy as np
        from safetensors import safe_open
        from safetensors.numpy import save_file

        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory).resolve()
            self.scope["folder_paths"].get_output_directory = lambda: str(folder)
            self.scope["safe_open"] = safe_open
            video = folder / "selected-045.mp4"
            video.touch()
            self.scope["_prev_clip_output_video_path"].return_value = str(video)
            row = dict(id="046", start_ms=5000, end_ms=10000, previous_output_video=str(video),
                       h3_timing=dict(context_frames=22, previous_source_clip_id="045"))
            def save_context(name, size):
                width, height = size
                save_file({"audio": np.zeros((1, 32, 2, 1), np.float32),
                           "video": np.zeros((1, 24, 1, height // 16, width // 16), np.float32)},
                          str(folder / (name + ".safetensors")))

            save_context("another-045_low", (608, 352))
            save_context("another-045_high", (1376, 768))
            refine = Mock(side_effect=lambda *args: (args[0],))
            self.scope["CAP_H3MotionContextRefine"] = lambda: SimpleNamespace(apply=refine)
            for low, high in ((True, True), (False, True), (True, False), (False, False)):
                with self.subTest(low=low, high=high):
                    # A previous run may have sampled at different low or final dimensions.
                    save_context("selected-045_low", (608, 352) if low else (512, 320))
                    save_context("selected-045_high", (1376, 768) if high else (1024, 576))
                    self.calls.clear()
                    self.prepared.clear()
                    refine.reset_mock()
                    self.run_node([row], second_sampling=True, upscaler_model="up", compose_final=False)
                    loads = [kw["latent_path"] for name, kw in self.calls if name == "MiniMaxH3MotionContextLoadLatent"]
                    expected = [str(folder / f"selected-045_{name}.safetensors")
                                for name, enabled in (("low", low), ("high", high)) if enabled]
                    self.assertEqual(loads, expected)
                    self.assertEqual(self.prepared[0][3]["context_latent"], {"samples": loads[0]} if low else None)
                    if high:
                        self.assertEqual(refine.call_args.args[-1], {"samples": loads[-1]})
                    else:
                        self.assertEqual(self.prepared[-1][:2], (1376, 768))

            single = video.with_suffix(".safetensors")
            save_context(single.stem, (1376, 768))
            self.calls.clear()
            self.run_node([row], compose_final=False)
            self.assertEqual([kw["latent_path"] for name, kw in self.calls if name == "MiniMaxH3MotionContextLoadLatent"],
                             [str(single)])

    def test_missing_generated_video_uses_reference_video_without_disabling_context(self):
        self.scope['_previous_reference_media'].return_value = dict(videos=[dict(file='reference.mp4', start=7, duration=10, rate=2)], audios=[], duration_ms=5000)
        self.run_node([dict(id='b', reference_previous=True, start_ms=5000, end_ms=10000,
            h3_timing=dict(context_frames=22, previous_source_clip_id='a'))])
        row = self.prepared[0][2]
        self.assertEqual(row['h3_timing']['context_frames'], 22)
        self.assertEqual(row['previous_reference_media']['videos'][0]['start'], 7)
        self.assertFalse(any(data.get('warnings') for name, data, _ in self.events))

    def test_audio_only_fallback_preserves_reference_and_removes_video_context_trim(self):
        self.scope['_previous_reference_media'].return_value = dict(videos=[], audios=[dict(file='voice.wav', source_start_ms=0, source_end_ms=5000)], duration_ms=5000)
        self.run_node([dict(id='b', reference_previous=True, start_ms=5000, end_ms=10000,
            h3_timing=dict(context_frames=22, previous_source_clip_id='a'))])
        row = self.prepared[0][2]
        self.assertEqual(row['h3_timing']['context_frames'], 0)
        self.assertEqual(row['h3_timing']['context_carry_frames'], 0)
        self.assertEqual(row['previous_reference_media']['audios'][0]['file'], 'voice.wav')
        self.assertFalse(any(data.get('warnings') for name, data, _ in self.events))

    def test_strict_second_pass_reencodes_high_resolution_anchors(self):
        self.run_node([{"id": "a", "start_ms": 0, "end_ms": 5000, "clip_role": "first_last"}],
                      second_sampling=True, upscaler_model="up.safetensors")
        self.assertEqual([(w, h) for w, h, _, _ in self.prepared], [(608, 352), (1376, 768)])
        self.assertTrue(all(kw["strict_keyframes"] for _, _, _, kw in self.prepared))

    def test_frame_mode_is_selected_per_clip(self):
        self.assertNotIn("strict_keyframes", self.node.generate.__code__.co_varnames[:self.node.generate.__code__.co_argcount])
        self.run_node([{"id": "a", "start_ms": 0, "end_ms": 5000, "clip_role": "first_last"},
                       {"id": "b", "start_ms": 5000, "end_ms": 10000, "clip_role": "multi_ref"}])
        self.assertEqual([kw["strict_keyframes"] for _, _, _, kw in self.prepared], [True, False])

    def test_first_last_clip_rejects_motion_context(self):
        with self.assertRaisesRegex(ValueError, "Motion Context"):
            self.run_node([{"id": "a", "start_ms": 0, "end_ms": 5000, "clip_role": "first_last",
                            "h3_motion_context_length": 22}])
        self.assertEqual(self.calls, [])

    def test_validation(self):
        for kw in ({"steps": "6"}, {"second_sampling": True},
                   {"second_sampling": True, "upscaler_model": "up", "refine_sigmas": "0.3,0.8,0"}):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.run_node(**kw)
        with self.assertRaisesRegex(ValueError, "director"):
            self.run_node([{"id": "a", "clip_type": "video", "start_ms": 0, "end_ms": 5000}])

    def test_pika_flex_uses_lcm_and_fixed_schedule(self):
        original_call = self.scope["_call"]

        def call(name, records, **kw):
            result = original_call(name, records, **kw)
            return (list(map(float, kw["sigmas"].split(","))),) if name == "ManualSigmas" else result

        self.scope["_call"] = call
        self.run_node(pika_flex=True, second_sampling=True, upscaler_model="up", refine_sigmas="ignored")
        schedule = [1, .972973, .923077, .8, .571429, .333333, 0]
        self.assertEqual([kw["sampler_name"] for name, kw in self.calls if name == "KSamplerSelect"], ["lcm"])
        sampled = [kw for name, kw in self.calls if name == "SamplerCustomAdvanced"]
        self.assertEqual([kw["sigmas"] for kw in sampled], [schedule, schedule[2:]])
        self.assertTrue(all(kw["guider"] == "BasicGuider_output" for kw in sampled))
        metadata = json.loads(self.saved[0][1]["metadata"])["sampling_config"]
        self.assertEqual((metadata["steps"], metadata["cfg"]), (6, 1.0))

    def test_pika_flex_conflicts_with_enabled_hyperflow(self):
        with self.assertRaisesRegex(ValueError, "Disable HyperFlow"):
            self.run_node(pika_flex=True, sampling_config=dict(kind="hyperflow", steps=6, refine_start_step=2))

    def test_hyperflow_overrides_legacy_steps_and_uses_sampling_model(self):
        self.run_node(sampling_config=dict(kind="hyperflow", steps=6, refine_start_step=2))
        self.assertFalse(any(name in ("BasicScheduler", "ManualSigmas") for name, _ in self.calls))
        schedule = next(kw for name, kw in self.calls if name == "HyperFlowSigmas")
        self.assertEqual(schedule, dict(model="MiniMaxH3SigmaShift_output", steps=6))
        sampled = next(kw for name, kw in self.calls if name == "SamplerCustomAdvanced")
        self.assertEqual(sampled["sigmas"], "HyperFlowSigmas_output")
        metadata = json.loads(self.saved[0][1]["metadata"])
        self.assertEqual(metadata["sampling_config"], dict(kind="hyperflow", steps=6, refine_start_step=2))

    def test_hyperflow_second_pass_uses_schedule_tail(self):
        original_call = self.scope["_call"]
        schedule = [1, .98, .91, .67, .38, .16, 0]

        def call(name, records, **kw):
            result = original_call(name, records, **kw)
            return (schedule,) if name == "HyperFlowSigmas" else result

        self.scope["_call"] = call
        self.run_node(second_sampling=True, upscaler_model="up", refine_sigmas="ignored",
                      sampling_config=dict(kind="hyperflow", steps=6, refine_start_step=2))
        sampled = [kw for name, kw in self.calls if name == "SamplerCustomAdvanced"]
        self.assertEqual([kw["sigmas"] for kw in sampled], [schedule, schedule[2:]])
        self.assertFalse(any(name in ("BasicScheduler", "ManualSigmas") for name, _ in self.calls))

    def test_standard_h3_preserves_base_model_schedule(self):
        self.run_node(base_model="separate-base")
        self.assertEqual(next(kw["model"] for name, kw in self.calls if name == "BasicScheduler"), "separate-base")

    def test_hyperflow_validates_before_preparing_clips(self):
        for config in (dict(kind="unknown", steps=6, refine_start_step=2),
                       dict(kind="hyperflow", steps=5, refine_start_step=2),
                       dict(kind="hyperflow", steps=4, refine_start_step=4)):
            with self.subTest(config=config), self.assertRaises(ValueError):
                self.run_node(sampling_config=config)
        self.assertFalse(self.prepared)

    def test_hyperflow_missing_dependency_fails_before_sampling(self):
        def node_class(name):
            if name == "HyperFlowSigmas":
                raise RuntimeError("Install ComfyUI-HyperFlow-Flash: HyperFlowSigmas")
            return object

        self.scope["_node_class"] = node_class
        with self.assertRaisesRegex(RuntimeError, "HyperFlow"):
            self.run_node(sampling_config=dict(kind="hyperflow", steps=6, refine_start_step=2))
        self.assertFalse(self.prepared)
        self.assertFalse(self.calls)

    def test_hyperflow_audio_repair_requires_explicit_standard_base(self):
        config = dict(kind="hyperflow", steps=6, refine_start_step=2)
        audio_config = dict(steps=3, audio_denoise=.5, cache_mode="off")
        with self.assertRaisesRegex(ValueError, "standard H3 base_model"):
            self.run_node(base_model=None, sampling_config=config, audio_refine_config=audio_config)
        self.assertFalse(self.prepared)
        self.run_node(base_model="standard-h3", sampling_config=config, audio_refine_config=audio_config)
        repair_shift = [kw for name, kw in self.calls if name == "MiniMaxH3SigmaShift"][-1]
        self.assertEqual(repair_shift["model"], "standard-h3")

    def test_each_video_is_sent_before_next_clip_and_final_compose_is_default(self):
        rows = [{"id": "a", "start_ms": 0, "end_ms": 5000}, {"id": "b", "start_ms": 5000, "end_ms": 10000}]
        dynamic = SimpleNamespace(get_display_node_id=lambda uid: "12:34")
        result = self.run_node(rows, unique_id="execution-id", dynprompt=dynamic)
        ready = [e for e in self.events if e[0] == "cat_h3_video_ready"]
        self.assertEqual([e[2] for e in ready], [1, 2, 2])
        self.assertEqual([e[1]["video"].get("clip_id") for e in ready], ["a", "b", None])
        self.assertTrue(ready[-1][1]["video"]["composition"])
        self.assertEqual(ready[-1][1]["video"]["source_clip_ids"], ["a", "b"])
        self.assertTrue(all(e[1]["node_id"] == "12:34" for e in ready))
        self.assertEqual(result["result"][2], "compose/final.mp4")
        self.assertEqual(result["ui"]["video"], [ready[-1][1]["video"]])
        self.assertEqual(len(result["result"][0]), 2, "composition does not replace the per-clip filename list")
        self.assertEqual(len(self.composed), 1, "compose once for the entire data_json, not once per Clip")
        data, options = self.composed[0]
        self.assertTrue(options["trim_extends"])
        self.assertTrue(options["keep_final_tail"])
        self.assertTrue(options["use_original_audio"])
        self.assertEqual([r["output_video"] for r in data["clips"]], result["result"][0])

    def test_full_video_concat_skips_timeline_trimming(self):
        rows = [{"id": "a", "start_ms": 0, "end_ms": 5000,
                 "h3_timing": {"raw_frames": 124, "tail_frames": 4},
                 "playback_spans": [{"source_clip_id": "a", "start_frame": 0, "frame_count": 120}]},
                {"id": "b", "start_ms": 5000, "end_ms": 10000}]
        result = self.run_node(rows, concat_full_videos=True)
        data, options = self.composed[0]
        self.assertFalse(options["trim_extends"])
        self.assertTrue(options["use_original_audio"])
        self.assertEqual([row["output_video"] for row in data["clips"]], result["result"][0])
        self.assertEqual(result["result"][2], "compose/final.mp4")

    def test_full_concat_still_obeys_compose_switch(self):
        self.run_node([{"id": "a", "start_ms": 0, "end_ms": 5000},
                       {"id": "b", "start_ms": 5000, "end_ms": 10000}],
                      concat_full_videos=True, compose_final=False)
        self.assertEqual(self.composed, [])

    def test_full_concat_single_video_reuses_file(self):
        result = self.run_node(concat_full_videos=True)
        self.assertEqual(self.composed, [])
        self.assertEqual(result["result"][2], result["result"][0][0])

    def test_single_video_returns_saved_output_without_composition(self):
        result = self.run_node()
        self.assertEqual(self.composed, [])
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(result["result"][2], result["result"][0][0])
        ready = [event for event in self.events if event[0] == "cat_h3_video_ready"]
        self.assertEqual(len(ready), 2)
        self.assertTrue(ready[-1][1]["video"]["composition"])
        self.assertEqual(result["ui"]["video"], [ready[-1][1]["video"]])
        self.assertFalse(any(name == "cat_h3_progress" and data["phase"] == "compose" for name, data, _ in self.events))
        self.assertEqual(result["ui"]["h3_progress"][0]["percent"], 100)

    def test_compose_off_keeps_latest_clip_and_stable_completion_preview(self):
        result = self.run_node(compose_final=False)
        ready = [e for e in self.events if e[0] == "cat_h3_video_ready"]
        self.assertEqual(len(ready), 1)
        self.assertEqual(result["ui"]["video"], [ready[0][1]["video"]])
        self.assertEqual(result["result"][2], "")
        self.assertEqual(self.composed, [])

    def test_progress_counts_actual_clips_and_enabled_stages(self):
        rows = [{"id": "a", "start_ms": 0, "end_ms": 5000}, {"id": "b", "start_ms": 5000, "end_ms": 10000}]
        result = self.run_node(rows, second_sampling=True, upscaler_model="up", audio_refine=True,
                               unique_id="execution", dynprompt=SimpleNamespace(get_display_node_id=lambda _: "12:34"))
        updates = [data for name, data, _ in self.events if name == "cat_h3_progress"]
        phases = ["prepare", "sample", "upscale", "refine", "audio", "decode", "save"]
        self.assertEqual([u["phase"] for u in updates], phases * 2 + ["compose", "done"])
        self.assertEqual([u["clip_index"] for u in updates], [1] * 7 + [2] * 9)
        self.assertTrue(all(u["clip_total"] == 2 and u["node_id"] == "12:34" for u in updates))
        percentages = [u["percent"] for u in updates]
        self.assertEqual(percentages, sorted(percentages))
        self.assertEqual(percentages[0], 0)
        self.assertTrue(all(p < 100 for p in percentages[:-1]))
        self.assertEqual(percentages[-1], 100)
        self.assertEqual(result["ui"]["h3_progress"], [updates[-1]])

    def test_progress_without_preview_or_compose_still_completes(self):
        self.run_node(sampling_preview=False, compose_final=False)
        updates = [data for name, data, _ in self.events if name == "cat_h3_progress"]
        self.assertEqual([u["phase"] for u in updates], ["prepare", "sample", "decode", "save", "done"])
        self.assertEqual([u["percent"] for u in updates], [0, 25, 50, 75, 100])

    def test_generator_events_include_workflow_identity(self):
        self.run_node(extra_pnginfo={"workflow": {"id": "workflow-a"}})
        updates = [data for name, data, _ in self.events if name in ("cat_h3_progress", "cat_h3_video_ready")]
        self.assertTrue(updates)
        self.assertTrue(all(data["workflow_id"] == "workflow-a" for data in updates))

    def test_compose_preserves_timing_and_explicit_disabled_run_scope(self):
        row = {"id": "a", "start_ms": 0, "end_ms": 5000, "enabled": False,
               "h3_timing": {"context_frames": 0, "raw_frames": 124, "tail_frames": 4},
               "playback_spans": [{"source_clip_id": "a", "start_frame": 0, "frame_count": 120}]}
        result = self.run_node([row, {"id": "b", "start_ms": 5000, "end_ms": 10000}])
        rendered = self.composed[0][0]["clips"][0]
        self.assertTrue(rendered["enabled"])
        self.assertEqual(rendered["h3_timing"], row["h3_timing"])
        self.assertEqual(rendered["playback_spans"][0]["frame_count"], 120)
        self.assertFalse(json.loads(result["result"][1])["clips"][0]["enabled"])

    def test_second_clip_failure_leaves_first_preview_without_composing(self):
        generate = self.node._generate_clip
        def fail_second(*args, **kwargs):
            if args[6] == 1:
                raise RuntimeError("sampling interrupted")
            return generate(*args, **kwargs)
        self.node._generate_clip = fail_second
        with self.assertRaisesRegex(RuntimeError, "sampling interrupted"):
            self.run_node([{"id": "a", "start_ms": 0, "end_ms": 5000}, {"id": "b", "start_ms": 5000, "end_ms": 10000}])
        self.assertEqual(len([e for e in self.events if e[0] == "cat_h3_video_ready"]), 1)
        self.assertEqual(self.composed, [])

        self.assertFalse(any(name == "cat_h3_progress" and data["phase"] == "done"
                             for name, data, _ in self.events))


class StrictKeyframeTests(unittest.TestCase):
    def setUp(self):
        from test_h3_prompt_mentions import h3 as mentions
        path = BACKEND / "cap_minimax_h3.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        tree.body = [n for n in tree.body if isinstance(n, (ast.ClassDef, ast.FunctionDef)) and n.name in ("CAP_MiniMaxH3ReferenceToVideo", "_snap_h3_grid", "_h3_audio_clip", "_h3_keyframe_reference_audio")]
        self.native = Mock(return_value=SimpleNamespace(args=("positive", "latent")))
        self.reference = Mock(return_value=SimpleNamespace(args=("positive", "latent")))
        self.guide = Mock(return_value=SimpleNamespace(args=("guided",)))
        self.scope = dict(compile_h3_mentions=mentions.compile_h3_mentions, playback_rate=lambda value: float(value or 1), nodes=SimpleNamespace(MAX_RESOLUTION=16384), H3_FPS=24, align_frame_count=lambda x: x,
                          resolve_frame_mentions=mentions.resolve_frame_mentions,
                          os=SimpleNamespace(path=SimpleNamespace(isfile=lambda p: True)),
                          CAP_DataJsonClipParser=object, torch=SimpleNamespace(Tensor=object, zeros=lambda *a: "blank"), MAX_REF_IMAGES=9, MAX_REF_VIDEOS=3, MAX_REF_AUDIOS=3, REF_VIDEO_MAX_SEC=15, REF_VIDEO_FPS=24,
                          _kind_of=lambda row, path: row.get("kind", "image"),
                          MiniMaxH3AddGuide=SimpleNamespace(execute=self.guide),
                          MiniMaxH3ImageToVideo=SimpleNamespace(execute=self.native),
                          MiniMaxH3ReferenceToVideo=SimpleNamespace(execute=self.reference))
        exec(compile(tree, str(path), "exec"), self.scope)
        self.node = self.scope["CAP_MiniMaxH3ReferenceToVideo"]()
        self.node._stack_frames = lambda frames, blank: frames
        self.node._visual_refs = lambda row, parser: row.get("images", [])
        self.node._material_for_ref = lambda ref, materials, parser: (ref["file"], ref)
        self.parser = SimpleNamespace(_ref_id=lambda ref: ref.get("id", ""), _load_image=lambda path: path, _compose_prompt=lambda *a, **kw: "prompt",
                                      _uses_master_audio=lambda *a: False, _clip_audio_from_audios=lambda *a, **kw: None)

    def prepare(self, images, strict=True, **extra):
        row = {"start_ms": 0, "end_ms": 5000, "images": images, **extra}
        self.node._parse_clip = lambda *a: ({"fps": 24}, row, {}, self.parser)
        return self.node.execute("clip", "vae", "audio_vae", 864, 480, "match", "{}", 0, strict_keyframes=strict)

    def test_ordered_anchors_and_default_reference_mode(self):
        images = [{"file": "first"}, {"file": "last"}]
        self.prepare(images)
        self.assertEqual(self.native.call_args.kwargs, {"first_frame": "first", "last_frame": "last"})
        self.reference.assert_not_called()
        self.prepare(images, strict=False)
        self.assertEqual(self.reference.call_count, 1)

    def test_named_references_follow_loaded_order(self):
        self.parser._compose_prompt = lambda *a, **kw: "@Hero walks"
        self.parser._load_image = lambda path: None if path == "missing" else path
        self.prepare([{"file": "missing", "name": "Unused"}, {"file": "hero", "name": "Hero"}], strict=False)
        self.assertEqual(self.reference.call_args.kwargs["prompt"], "<Picture 1> walks")
        self.prepare([{"file": "hero", "name": "Hero"}])
        self.assertEqual(self.native.call_args.args[2], "the subject in the first frame walks")

    def test_assigned_last_frame_ignores_resource_order(self):
        images = [{"id": "end", "file": "last", "name": "End"}, {"id": "start", "file": "first", "name": "Start"}]
        self.parser._compose_prompt = lambda *a, **kw: "@Start reaches @End"
        for refs in (images, list(reversed(images))):
            self.prepare(refs, last_frame_media_id="end")
            self.assertEqual(self.native.call_args.kwargs, {"first_frame": "first", "last_frame": "last"})
            self.assertEqual(self.native.call_args.args[2], "the subject in the first frame reaches the subject in the last frame")

    def test_last_frame_with_character_and_prop_references(self):
        self.parser._compose_prompt = lambda *a, **kw: "@Hero uses @Prop, ending at @End"
        images = [{"id": "hero", "file": "hero", "name": "Hero"},
                  {"id": "end", "file": "last", "name": "End"},
                  {"id": "prop", "file": "prop", "name": "Prop"}]
        result = self.prepare(images, last_frame_media_id="end", anchor_image_ids=["end"])
        self.native.assert_not_called()
        self.assertEqual(self.reference.call_args.kwargs["prompt"],
                         "<Picture 1> uses <Picture 3>, ending at <Picture 2>")
        self.assertEqual(list(self.reference.call_args.kwargs["ref_images"].values()), ["hero", "last", "prop"])
        self.guide.assert_called_once_with(positive="positive", latent="latent", frame_idx=-1, vae="vae", image="last")
        self.assertEqual(result[0], "guided")

    def test_first_last_with_extra_reference_pins_both_endpoints(self):
        self.prepare([{"id": "start", "file": "first"}, {"id": "hero", "file": "hero"},
                      {"id": "end", "file": "last"}],
                     last_frame_media_id="end", anchor_image_ids=["start", "end"])
        self.assertEqual([(c.kwargs["frame_idx"], c.kwargs["image"]) for c in self.guide.call_args_list],
                         [(0, "first"), (-1, "last")])

    def test_prompt_only_images_cannot_replace_missing_anchor(self):
        with self.assertRaisesRegex(ValueError, "enabled frame anchor"):
            self.prepare([{"id": "hero", "file": "hero"}], anchor_image_ids=[])
        self.reference.assert_not_called()

    def test_explicit_prompt_anchors_are_not_inferred_from_mention_order(self):
        images = [dict(id="end", file="last", name="尾帧"), dict(id="hero", file="hero", name="人物"),
                  dict(id="start", file="first", name="首帧")]
        self.prepare(images, anchor_image_ids=[], prompt="<eF>@尾帧. @人物. <FF>@首帧.")
        self.assertEqual([(c.kwargs["frame_idx"], c.kwargs["image"]) for c in self.guide.call_args_list],
                         [(0, "first"), (-1, "last")])
        with self.assertRaisesRegex(ValueError, "Clip shot-3"):
            self.prepare(images[1:], source_clip_id="shot-3", anchor_image_ids=["start", "end"], last_frame_media_id="end")

    def test_loop_uses_one_reference_for_both_frames(self):
        self.prepare([dict(id="a", file="loop", name="画面")], anchor_image_ids=[], prompt="<Ff>@画面. <EF>@画面.")
        self.assertEqual(self.native.call_args.kwargs, {"first_frame": "loop", "last_frame": "loop"})

    def test_assigned_last_frame_only(self):
        self.prepare([{"id": "end", "file": "last"}], last_frame_media_id="end")
        self.assertEqual(self.native.call_args.kwargs, {"first_frame": None, "last_frame": "last"})

    def test_windowed_last_frame_also_anchors_the_last_visible_frame_before_grid_padding(self):
        self.scope["align_frame_count"] = lambda frames: frames + (5 - frames) % 17
        row = dict(start_ms=0, end_ms=19435, images=[dict(id="end", file="last")], last_frame_media_id="end")
        self.node._parse_clip = lambda *args: ({"fps": 24}, row, {}, self.parser)
        result = self.node.execute("clip", "vae", "audio_vae", 864, 480, "match", "{}", 0,
                                   strict_keyframes=True, joint_windows=dict(context_length=124, context_overlap=39))
        self.assertEqual(result[2], 481)
        self.assertEqual(self.native.call_args.kwargs["last_frame"], "last")
        self.guide.assert_called_once_with(positive="positive", latent="latent", frame_idx=465, vae="vae", image="last")

    def test_disabled_last_frame_is_not_replaced_by_first(self):
        self.prepare([{"id": "start", "file": "first"}], last_frame_media_id="disabled")
        self.assertEqual(self.native.call_args.kwargs, {"first_frame": "first", "last_frame": None})

    def test_single_first_frame(self):
        self.prepare([{"file": "first"}])
        self.assertIsNone(self.native.call_args.kwargs["last_frame"])

    def test_standalone_digital_human_returns_locked_latent_and_aligned_audio(self):
        self.parser._uses_master_audio = lambda *a: True
        self.parser._clip_audio_from_master = lambda *a: "source_audio"
        lock = Mock(return_value=("locked_latent", "aligned_source", "encoded"))
        self.scope["_digital_human_audio"] = lock
        result = self.prepare([{"file": "portrait"}], strict=False, clip_role="digital_human")
        self.assertEqual(result[1], "locked_latent")
        self.assertEqual(result[6], "aligned_source")
        lock.assert_called_once_with("latent", "source_audio", "audio_vae", result[2], 0, 24)
        self.assertIn("vocal pauses", result[3])

    def test_digital_human_continuation_aligns_audio_with_visible_frames(self):
        row = {"start_ms": 106000, "end_ms": 113000, "clip_role": "digital_human",
               "images": [{"file": "portrait"}], "audios": [{"file": "voice.wav", "id": "voice",
               "source_start_ms": 106000, "source_end_ms": 113000, "clip_offset_ms": 0,
               "host_local_start_ms": 106000}],
               "h3_timing": {"fps": 24, "context_frames": 22, "context_carry_frames": 14,
                             "raw_frames": 192}}
        self.node._parse_clip = lambda *a: ({"fps": 24}, row, {}, self.parser)
        self.parser._clip_audio_from_audios = Mock(return_value="source_audio")
        self.node._load_audio_ref = Mock(return_value="reference_audio")
        lock = Mock(return_value=("locked_latent", "aligned_source", "encoded"))
        self.scope["_digital_human_audio"] = lock
        self.scope["_context_latent_usable"] = lambda *a: True
        self.scope["_motion_context_cls"] = lambda: lambda: SimpleNamespace(apply=Mock(return_value=("positive", 22)))
        result = self.node.execute("clip", "vae", "audio_vae", 864, 480, "match", "{}", 0,
                                   context_latent={"samples": "previous"})
        lock.assert_called_once_with("latent", "source_audio", "audio_vae", 192, 0, 24)
        reference = self.node._load_audio_ref.call_args.args[0]
        self.assertEqual(reference["clip_offset_ms"], 0)
        self.assertEqual(reference["source_start_ms"], round(106000 - 8 / 24 * 1000))
        self.assertEqual(reference["reference_frames"], 192)
        audio_source = self.parser._clip_audio_from_audios.call_args.args[0]
        self.assertEqual(audio_source["end_ms"], 8000)
        self.assertEqual(audio_source["audios"], [reference])
        self.assertEqual(self.reference.call_args.kwargs["ref_audios"], {"ref_audio_1": "reference_audio"})
        self.assertEqual(result[6], "aligned_source")

    def test_keyframe_references_use_project_time_before_encoding(self):
        row = dict(start_ms=9375, end_ms=13875, keyframe_segment={"interval": 2},
                   images=[dict(id="dance", file="dance", kind="video")],
                   audios=[dict(file="voice", source_start_ms=9375, source_end_ms=13875)])
        self.node._parse_clip = lambda *args: ({"fps": 16}, row, {}, self.parser)
        self.node._load_video_ref = Mock(return_value=("dance", None))
        self.node._load_audio_ref = Mock(return_value={"waveform": "source", "sample_rate": 32000})
        convert = self.scope["_resample_audio_speed"] = Mock(return_value="model")
        self.node.execute("clip", "vae", "audio_vae", 864, 480, "match", "{}", 0)
        self.assertEqual(self.node._load_video_ref.call_args.kwargs["fps"], 16)
        audio = self.node._load_audio_ref.call_args.args[0]
        self.assertEqual((audio["source_start_ms"], audio["source_end_ms"]), (9375, 13875))
        convert.assert_called_once_with("source", 1.5)
        self.assertEqual(self.reference.call_args.kwargs["ref_audios"]["ref_audio_1"]["waveform"], "model")

    def test_standalone_digital_human_rejects_missing_audio(self):
        with self.assertRaisesRegex(ValueError, "requires an audio clip"):
            self.prepare([{"file": "portrait"}], strict=False, clip_role="digital_human")

    def test_long_digital_human_keeps_all_portraits_and_locks_the_full_voice(self):
        row = dict(start_ms=0, end_ms=19435, clip_role="digital_human",
                   images=[dict(file="front"), dict(file="profile")],
                   audios=[dict(file="voice", source_start_ms=0, source_end_ms=19435)])
        self.node._parse_clip = lambda *args: ({"fps": 24}, row, {}, self.parser)
        self.node._load_audio_ref = Mock(return_value="voice reference")
        self.parser._clip_audio_from_audios = Mock(return_value="full soundtrack")
        encode = self.scope["encode_reference_windows"] = Mock(return_value=("positive", "full latent"))
        lock = self.scope["_digital_human_audio"] = Mock(return_value=("locked", "aligned", 0))
        out = self.node.execute("clip", "vae", "audio_vae", 864, 480, "match", "{}", 0,
                                joint_windows=dict(context_length=124, context_overlap=39))
        self.assertEqual(encode.call_args.kwargs["ref_images"], {"ref_image_1": "front", "ref_image_2": "profile"})
        self.assertEqual(encode.call_args.args[3], {"ref_audio_1"})
        lock.assert_called_once_with("full latent", "full soundtrack", "audio_vae", out[2], 0, 24)
        self.assertEqual((out[1], out[6]), ("locked", "aligned"))

    def test_video_audio_and_character_refs_keep_the_two_frame_anchors(self):
        self.node._load_video_ref = Mock(return_value=("dance", "soundtrack"))
        self.node._load_audio_ref = Mock(return_value="voice")
        images = [dict(id=n, file=n, kind="video" if n == "dance" else "image")
                  for n in ("first", "dance", "face", "last")]
        self.prepare(images, anchor_image_ids=["first", "last"], last_frame_media_id="last",
                     audios=[dict(file="voice", source_start_ms=0, source_end_ms=5000)])
        refs = self.reference.call_args.kwargs
        self.assertEqual(list(refs["ref_images"].values()), ["first", "face", "last"])
        self.assertEqual(refs["ref_videos"], {"ref_video_1": "dance"})
        self.assertEqual(refs["ref_video_audios"], {"ref_video_audio_1": "soundtrack"})
        self.assertEqual(refs["ref_audios"], {"ref_audio_1": "voice"})
        self.assertEqual([(c.kwargs["frame_idx"], c.kwargs["image"]) for c in self.guide.call_args_list],
                         [(0, "first"), (-1, "last")])

    def test_long_clip_routes_timeline_media_and_keeps_prompt_only_media_global(self):
        self.node._load_video_ref = Mock(return_value=("motion", None))
        self.node._load_audio_ref = Mock(return_value="sound")
        encode = self.scope["encode_reference_windows"] = Mock(return_value=("positive", "full latent"))
        row = dict(start_ms=0, end_ms=19435,
                   images=[dict(id="first", file="first"), dict(id="last", file="last"),
                           dict(id="dance", file="dance", kind="video"),
                           dict(id="look", file="look", kind="video", prompt_only=True)],
                   audios=[dict(file="voice", source_start_ms=0, source_end_ms=18000, clip_offset_ms=500),
                           dict(file="ambient", source_start_ms=0, source_end_ms=1000, prompt_only=True)],
                   last_frame_media_id="last", anchor_image_ids=["first", "last"])
        self.node._parse_clip = lambda *a: ({"fps": 24}, row, {}, self.parser)
        out = self.node.execute("clip", "vae", "audio_vae", 864, 480, "match", "{}", 0,
                                strict_keyframes=True, joint_windows=dict(context_length=124, context_overlap=39))
        self.assertEqual(encode.call_args.args[2:], ({"ref_video_1"}, {"ref_audio_1"}))
        self.assertEqual(len(encode.call_args.kwargs["ref_videos"]), 2)
        track, ambient = (c.args[0] for c in self.node._load_audio_ref.call_args_list)
        self.assertEqual(track["clip_offset_ms"], 500)
        self.assertEqual(track["reference_frames"], out[2])
        self.assertNotIn("reference_frames", ambient)
        self.assertEqual([c.kwargs["latent"] for c in self.guide.call_args_list], ["full latent"] * 2)

    def test_rejects_missing_or_excess_anchors_and_context(self):
        self.node._load_video_ref = Mock(return_value=("dance", None))
        for images, extra in (([], {}), ([{"file": "v", "kind": "video"}], {}),
                              ([{"file": str(i)} for i in range(3)], {}),
                              ([{"file": "i"}], {"h3_motion_context_length": 22})):
            with self.subTest(images=images, extra=extra), self.assertRaises(ValueError):
                self.prepare(images, **extra)
        self.native.assert_not_called()

    def test_existing_widget_order_is_preserved(self):
        optional = list(self.node.INPUT_TYPES()["optional"])
        self.assertEqual(optional, ["clip_json", "context_latent", "strict_keyframes"])


class DigitalHumanAudioTests(unittest.TestCase):
    def test_non_native_fps_retimes_vae_input_only(self):
        scope = load_definitions("cap_minimax_h3.py", dict(
            Fraction=Fraction, logging=logging, torch=torch, torchaudio=torchaudio,
            CAP_DataJsonClipParser=object, H3_FPS=24))
        scope["_lock_audio"] = Mock()
        latent = {"samples": SimpleNamespace(unbind=lambda: (None, torch.empty(1, 32, 2, 80)))}
        source = dict(waveform=torch.zeros(1, 2, 44100 * 3), sample_rate=44100)
        source["waveform"][..., 44100] = 1
        vae = SimpleNamespace(audio_sample_rate=32000, encode=Mock(return_value=torch.zeros(1, 32, 2, 80)))
        _, saved, _ = scope["_digital_human_audio"](latent, source, vae, 48, 0, 16)
        self.assertTrue(torch.equal(saved["waveform"], source["waveform"]))
        model_input = vae.encode.call_args.args[0]
        self.assertEqual(model_input.shape, (1, 64000, 2))
        self.assertAlmostEqual(model_input[0, :, 0].argmax().item(), 32000 / 1.5, delta=1)

    def test_editor_export_preserves_digital_human_role(self):
        path = BACKEND / "cap_timeline_editor.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        tree.body = [n for n in tree.body if
                     isinstance(n, ast.FunctionDef) and n.name == "_clip_role_fields" or
                     isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_CLIP_ROLES" for t in n.targets)]
        scope = {}
        exec(compile(tree, str(path), "exec"), scope)
        self.assertEqual(scope["_clip_role_fields"]({"clip_role": "digital_human"}), ("digital_human", ""))

    def test_waveform_padding_and_audio_lock_preserve_pauses(self):
        nested = lambda parts: SimpleNamespace(unbind=lambda: parts)
        scope = load_definitions("cap_minimax_h3.py", {
            "logging": logging, "torch": torch, "H3_FPS": 24, "CAP_DataJsonClipParser": object, "comfy": SimpleNamespace(nested_tensor=SimpleNamespace(NestedTensor=nested)),
        })
        video = torch.zeros(1, 24, 2, 2, 2)
        template = torch.zeros(1, 32, 2, 40)
        source = {"waveform": torch.tensor([[[1., 0., 0., .5]]]), "sample_rate": 8}
        encode = Mock(return_value=torch.full((1, 32, 2, 39), 3.))
        vae = SimpleNamespace(audio_sample_rate=8, encode=encode)
        latent, fitted, encoded = scope["_digital_human_audio"](
            {"samples": nested((video, template))}, source, vae, 24, 6)
        self.assertEqual(fitted["waveform"].tolist(), [[[0., 0., 1., 0., 0., .5, 0., 0.]]])
        self.assertEqual(encoded.shape, template.shape)
        video_mask, audio_mask = latent["noise_mask"].unbind()
        self.assertTrue(torch.all(video_mask == 1))
        self.assertTrue(torch.all(audio_mask == 0))
        self.assertTrue(torch.all(encoded == 3))
        self.assertEqual(source["waveform"].shape[-1], 4)

    def test_missing_audio_fails_before_encoding(self):
        scope = load_definitions("cap_minimax_h3.py", {"logging": logging, "CAP_DataJsonClipParser": object, "torch": SimpleNamespace(Tensor=object)})
        with self.assertRaisesRegex(ValueError, "requires an audio clip"):
            scope["_digital_human_audio"]({}, None, None, 124, 0)



class NodeAdapterTests(unittest.TestCase):
    def test_each_internal_sampling_pass_ends_dynamic_vram_state(self):
        events = []
        output = object()

        class Native:
            @classmethod
            def execute(cls):
                events.append("sample")
                return SimpleNamespace(args=(output,))

        memory = SimpleNamespace(aimdo_enabled=True)
        scope = load_definitions("cap_h3_video_generator.py", {
            "nodes": SimpleNamespace(NODE_CLASS_MAPPINGS={
                "SamplerCustomAdvanced": Native, "BasicGuider": Native}),
            "io": SimpleNamespace(ComfyNode=Native),
            "comfy": SimpleNamespace(
                memory_management=memory,
                model_prefetch=SimpleNamespace(cleanup_prefetch_queues=lambda: events.append("prefetch")),
                model_management=SimpleNamespace(reset_cast_buffers=lambda: events.append("casts"))),
            "comfy_aimdo": SimpleNamespace(model_vbar=SimpleNamespace(
                vbars_reset_watermark_limits=lambda: events.append("watermarks"))),
        })
        for name in ("SamplerCustomAdvanced", "SamplerCustomAdvanced"):
            self.assertEqual(scope["_call"](name, {}), (output,))
        self.assertEqual(events, ["sample", "prefetch", "casts", "watermarks"] * 2)
        events.clear()
        scope["_call"]("BasicGuider", {})
        memory.aimdo_enabled = False
        scope["_call"]("SamplerCustomAdvanced", {})
        self.assertEqual(events, ["sample", "sample"])

    def test_normalizes_native_and_legacy_results_without_recording_tensors(self):
        class Native:
            @classmethod
            def execute(cls, seed, latent):
                return SimpleNamespace(args=(seed, latent))

        class Legacy:
            FUNCTION = "run"

            def run(self, seed, latent):
                return {"result": (seed, latent), "ui": {}}

        scope = load_definitions("cap_h3_video_generator.py", {
            "nodes": SimpleNamespace(NODE_CLASS_MAPPINGS={"native": Native, "legacy": Legacy}),
            "io": SimpleNamespace(ComfyNode=Native),
        })
        records, tensor = {}, object()
        for name in ("native", "legacy"):
            self.assertEqual(scope["_call"](name, records, seed=42, latent=tensor), (42, tensor))
        self.assertTrue(all(r["inputs"] == {"seed": 42} for r in records.values()))
        with self.assertRaisesRegex(RuntimeError, "requires the installed node"):
            scope["_call"]("missing", records)


if __name__ == "__main__":
    unittest.main()
