import importlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = (Path(__file__).resolve().parents[1] / "backend")
package = types.ModuleType("cap_metadata_test")
package.__path__ = [str(ROOT)]
sys.modules[package.__name__] = package
metadata = importlib.import_module("cap_metadata_test.cap_video_metadata")


class GenerationMetadataTests(unittest.TestCase):
    def test_bernini_links_only_the_matching_image_branch(self):
        with patch.dict(sys.modules, {'folder_paths': types.SimpleNamespace()}):
            seq = importlib.import_module('cap_metadata_test.cap_seq_to_video')
        graph = {
            '211:278': dict(class_type='CAP_BerniniS2VConditioning', inputs={'clip_index': ['loop', 1]}),
            'other': dict(class_type='CAP_BerniniS2VConditioning', inputs={}),
            'sampler': dict(class_type='SamplerCustom', inputs={'positive': ['211:278', 0], 'latent_image': ['211:278', 2]}),
            'vfi': dict(class_type='RIFE VFI', inputs={'frames': ['sampler', 0]}),
            'mix': dict(class_type='ImageBatch', inputs={'a': ['vfi', 0], 'b': ['other', 2]}),
        }
        def save(**inputs):
            return dict(class_type='CAP_SeqToVideo', inputs={'images': ['vfi', 0], **inputs})
        graph.update(auto=save(clip_id_or_json='', audio=['other', 0]), manual=save(clip_id_or_json='manual'),
                     linked=save(clip_id_or_json=['custom', 0]), mixed=save(images=['mix', 0]),
                     named=save(filename_prefix='CapTimelineEditor/p/20261218-230640_a_kf0.mp4'),
                     unrelated=save(images=['unknown', 0]))
        seq.link_bernini_clip_json(graph)
        self.assertEqual(graph['auto']['inputs']['clip_id_or_json'], ['211:278', 5])
        self.assertEqual(graph['manual']['inputs']['clip_id_or_json'], 'manual')
        self.assertEqual(graph['linked']['inputs']['clip_id_or_json'], ['custom', 0])
        for key in ('mixed', 'named', 'unrelated'):
            self.assertNotIn('clip_id_or_json', graph[key]['inputs'])
        info = json.dumps(dict(clip_index=1, project_id='p', clip_id='selected'))
        self.assertEqual(seq._resolve_clip(info, 'video/STV.mp4', graph), ('selected', 'p'))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_save_embeds_generation_with_optional_sidecar(self):
        note = json.dumps({'h3_timing': {'context_frames': 22}, 'second_sampling': True})
        graph = {
            '1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'model.safetensors'}},
            '2': {'class_type': 'CLIPTextEncode', 'inputs': {'text': 'A speaking character'}},
            '3': {'class_type': 'KSampler', 'inputs': {'model': ['1', 0], 'positive': ['2', 0], 'seed': 123, 'steps': 8}},
            '4': {'class_type': 'VAEDecode', 'inputs': {'samples': ['3', 0]}},
            '5': {'class_type': 'CAP_SeqToVideo', 'inputs': {'images': ['4', 0]}},
        }
        with tempfile.TemporaryDirectory() as temp, patch.dict(sys.modules, {
            'folder_paths': types.SimpleNamespace(get_output_directory=lambda: temp, get_user_directory=lambda: temp),
        }):
            seq = importlib.import_module('cap_metadata_test.cap_seq_to_video')
            node = seq.CAP_SeqToVideo()
            self.assertFalse(node.INPUT_TYPES()['optional']['save_sidecar'][1]['default'])
            frame = str(Path(temp) / 'frame_0001.png')
            metadata._run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=s=64x48', '-frames:v', '1', frame])
            self.assertIn('clip_id_or_json', node.INPUT_TYPES()['optional'])
            path = 'CapTimelineEditor/project/20261213-210000_clip_opt_06_kf0.mp4'
            for value in ('', '{}', '{broken', '[]'):
                self.assertEqual(seq._resolve_clip(value, path, {}), ('clip_opt_06', ''))
            self.assertEqual(seq._resolve_clip('{"id":"a"}', '', {}), ('a', ''))
            clip = dict(id='runtime_0001', source_clip_id='clip_opt_06', project_id='project')
            segment = dict(clip, keyframe_segment=dict(clip_id='parent'))
            self.assertEqual(seq._resolve_clip(json.dumps(segment), '', {}), ('parent', 'project'))
            project = dict(id='p', tracks=[dict(clips=[dict(id='a')])])
            upstream = {'1': dict(class_type='CAP_TimelineEditor', inputs=dict(project_json=json.dumps(project)))}
            self.assertEqual(seq._resolve_clip('a', '', upstream), ('a', 'p'))
            with patch.object(seq, 'notify_timeline') as notify:
                for options in ({'clip_id': 'clip_opt_06'}, {'clip_id_or_json': 'clip_opt_06'},
                                {'clip_id_or_json': json.dumps(dict(clip_id='clip_opt_06', project_id='project'))},
                                {'clip_id_or_json': json.dumps(clip), 'save_sidecar': True}):
                    result = node.execute('', 24, 'clip.mp4', image_paths=frame, prompt=graph, unique_id='5',
                                 metadata=note, **options)
                    self.assertEqual(notify.call_args.kwargs['clip_id'], 'clip_opt_06')
                    if notify.call_args.kwargs['project_id']:
                        self.assertEqual(notify.call_args.kwargs['project_id'], 'project')
                        self.assertIsNotNone(notify.call_args.kwargs['pending_id'])
                    self.assertEqual(result['ui']['clip_videos'][0]['clip_id'], 'clip_opt_06')
                    record = metadata.read_video_generation(str(Path(temp) / 'clip.mp4'))
                    self.assertEqual(record['models'][0]['file'], 'model.safetensors')
                    self.assertEqual(record['seed'], '123')
                    self.assertEqual(record['sampling'][0]['parameters']['steps'], 8)
                    self.assertEqual(record['prompts'][0]['text'], 'A speaking character')
                    self.assertEqual(record['note'], note)
                    self.assertEqual((record['clip_id'], record['fps'], record['frames']), ('clip_opt_06', 24, 1))
                    sidecar = Path(temp) / 'clip.json'
                    if options.get('save_sidecar'):
                        self.assertEqual(json.loads(sidecar.read_text(encoding='utf-8'))['generation'], record)
                    else:
                        self.assertFalse(sidecar.exists())
            self.assertEqual(record['project_id'], 'project')
            key = notify.call_args.kwargs['pending_id']
            seq.pending_videos(temp, 'other', acknowledged=[key])
            self.assertEqual(seq.pending_videos(temp, 'project'), [
                dict(pending_id=key, project_id='project', clip_id='clip_opt_06', file='clip.mp4')])
            seq.pending_videos(temp, 'project', acknowledged=[key])
            self.assertEqual(seq.pending_videos(temp, 'project'), [])

    def test_scope_and_unknown_linked_seed(self):
        graph = {
            "1": {"class_type": "RandomNoise", "inputs": {"noise_seed": ["2", 10]}},
            "2": {"class_type": "CAP_MiniMaxH3", "inputs": {}},
            "3": {"class_type": "CAP_SeqToVideo", "inputs": {"images": ["1", 0]}},
            "4": {"class_type": "KSampler", "inputs": {"seed": 999}},
        }
        scoped = metadata.execution_graph(graph, unique_id="3")
        self.assertNotIn("4", scoped)
        self.assertIsNone(metadata.generation_record(scoped)["seed"])
        self.assertEqual(metadata.generation_record(scoped, "clip1", 0)["seed"], "0")

    def test_literal_seed_and_parameters(self):
        record = metadata.generation_record({"1": {"class_type": "KSampler", "inputs": {
            "seed": 18446744073709551615, "steps": 4, "cfg": 1.0, "sampler_name": "euler"}}})
        self.assertEqual(record["seed"], "18446744073709551615")
        self.assertEqual(record["sampling"][0]["parameters"]["steps"], 4)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_mp4_roundtrip_preserves_streams_and_tags(self):
        with tempfile.TemporaryDirectory() as temp:
            path = str(Path(temp) / "sample.mp4")
            metadata._run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=64x48:r=24:d=0.5",
                           "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5", "-c:v", "libx264",
                           "-c:a", "aac", "-metadata", "title=Original title", path])
            def packets():
                return json.loads(metadata._run(["ffprobe", "-v", "error", "-show_packets",
                    "-show_data_hash", "sha256", "-show_entries", "packet=stream_index,pts,dts,duration,data_hash",
                    "-of", "json", path]))
            before = packets()
            self.assertIsNone(metadata.read_video_generation(path))
            record = metadata.generation_record({}, "中文#;=\\\n片段", 123)
            record.update(note=json.dumps({'h3_timing': {'context_frames': 22}}),
                          prompts=[{'text': '角色说话\n保持口型同步'}], fps=24, frames=12)
            metadata.embed_video_generation(path, record)
            self.assertEqual(metadata.read_video_generation(path), record)
            self.assertEqual(packets(), before)
            tags = json.loads(metadata._run(["ffprobe", "-v", "error", "-show_entries", "format_tags", "-of", "json", path]))
            self.assertEqual(tags["format"]["tags"]["title"], "Original title")


if __name__ == "__main__":
    unittest.main()
