import copy
import ast
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from test_h3_context_media import media
from test_h3_timing import h3

spec = importlib.util.spec_from_file_location('h3_keyframe_runs', Path(__file__).resolve().parents[1] / 'backend/h3_keyframe_runs.py')
module = importlib.util.module_from_spec(spec)
tree = ast.parse(Path(spec.origin).read_text(encoding='utf-8'))
tree.body = [node for node in tree.body if not isinstance(node, ast.ImportFrom)]
module.reference_context_media = media.reference_context_media
module.timing_from_filename = h3.timing_from_filename
module.plan_h3_clips = h3.plan_h3_clips
exec(compile(tree, spec.origin, 'exec'), module.__dict__)


class KeyframeRunTests(unittest.TestCase):
    def data(self):
        return dict(fps=24, materials=[dict(id='ref', file='trim.mp4', video_trim=dict(file='original.mp4'))],
                    clips=[dict(id='a', source_clip_id='a', clip_role='video_ref', start_ms=1000, end_ms=26000, output_video='run.mp4',
                                prompt='base', images=[dict(id='ref')], audios=[])])

    def test_each_interval_uses_its_own_mentioned_images_and_audio(self):
        data = self.data()
        data['clips'][0].update(keyframe_track_audios=[], keyframe_inputs=[
            dict(images=[dict(id='first')], audios=[], anchor_image_ids=['first'], last_frame_media_id=''),
            dict(images=[dict(id='last')], audios=[dict(id='music', source_start_ms=0, source_end_ms=25000, clip_offset_ms=0)],
                 anchor_image_ids=['last'], last_frame_media_id='last'),
        ])
        data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24,
            reference=dict(id='ref', start=0, rate=1), intervals=[
                dict(start_frame=0, end_frame=120, prompt='<ff>@first'),
                dict(start_frame=120, end_frame=240, prompt='<ef>@last @music')])])
        module.expand_keyframe_runs(data)
        first, last = data['clips']
        self.assertEqual(first['images'], [dict(id='first')])
        self.assertEqual(last['images'], [dict(id='last')])
        self.assertEqual(last['last_frame_media_id'], 'last')
        self.assertEqual(first['audios'], [])
        self.assertEqual(last['audios'][0]['id'], 'music')
        self.assertNotIn('keyframe_inputs', last)

    def test_long_clip_continues_and_keeps_tail_trim(self):
        data = self.data()
        data['clips'][0]['h3_drafts'] = [{'id': 'saved-preview'}]
        self.assertTrue(module.expand_keyframe_runs(data))
        self.assertTrue(all(row['h3_drafts'] == [{'id': 'saved-preview'}] for row in data['clips']))
        self.assertEqual(len(data['clips']), 2)
        self.assertEqual(sum(row['h3_timing']['play_frames'] for row in data['clips']), 600)
        self.assertEqual([row['save_latent'] for row in data['clips']], [True, False])
        self.assertEqual(data['clips'][1]['h3_timing']['previous_source_clip_id'], data['clips'][0]['source_clip_id'])
        for row in data['clips']:
            timing = row['h3_timing']
            self.assertLessEqual(timing['play_frames'], 360)
            self.assertEqual(timing['raw_frames'] - timing['context_frames'] + timing['context_carry_frames'] - timing['tail_frames'], timing['play_frames'])

    def test_long_clip_first_pass_retains_incoming_reference_context(self):
        data = self.data()
        data['clips'][0].update(reference_previous=True,
            h3_timing=dict(context_frames=22, previous_source_clip_id='previous'),
            previous_reference_media=dict(videos=[dict(file='prior.mp4', start=3, duration=5, rate=1)], audios=[]))
        module.expand_keyframe_runs(data)
        first, following = data['clips']
        self.assertEqual(first['h3_timing']['context_frames'], 22)
        self.assertEqual(first['previous_reference_media']['videos'][0]['file'], 'prior.mp4')
        self.assertEqual(following['h3_timing']['previous_source_clip_id'], first['source_clip_id'])
        self.assertNotIn('previous_reference_media', following)

    def test_manual_segment_limit(self):
        data = self.data()
        module.expand_keyframe_runs(data, 10)
        self.assertEqual(len(data['clips']), 3)
        self.assertTrue(all(row['h3_timing']['play_frames'] <= 240 for row in data['clips']))
        data = self.data()
        data['clips'][0]['end_ms'] = 16000
        self.assertFalse(module.expand_keyframe_runs(data))
        self.assertEqual(len(data['clips']), 1)

    def test_long_clip_preserves_preview_and_incoming_context(self):
        data = self.data()
        data['clips'][0].update(h3_drafts=[{'id': 'saved-preview'}], reference_previous=True,
            h3_timing=dict(context_frames=22, previous_source_clip_id='previous'),
            previous_reference_media=dict(videos=[dict(file='prior.mp4', start=3, duration=5, rate=1)], audios=[]))
        original = copy.deepcopy(data)
        self.assertFalse(module.expand_keyframe_runs(data, None))
        self.assertEqual(data, original)

    def test_independent_settings_audio_and_saved_tail(self):
        data = self.data()
        clip = data['clips'][0]
        clip.update(auto_prompt=True, save_latent=True, seed=999, use_audio_track_audio=True,
                    keyframe_track_audios=[dict(id='track', source_end_ms=25000)],
                    keyframe_reference_audios=[dict(id='ref-audio', source_end_ms=25000)])
        data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24,
            intervals=[dict(start_frame=0, end_frame=120), dict(start_frame=120, end_frame=240,
            generation=dict(saveLatent=True, autoPrompt=True, useAudioTrackAudio=True, seed=123))])])
        module.expand_keyframe_runs(data)
        first, last = data['clips']
        self.assertFalse(first['auto_prompt'])
        self.assertFalse(first['save_latent'])
        self.assertEqual(first['seed'], -1)
        self.assertEqual([a['id'] for a in first['audios']], ['ref-audio'])
        self.assertTrue(last['save_latent'])
        self.assertTrue(last['auto_prompt'])
        self.assertEqual(last['seed'], 123)
        self.assertEqual([a['id'] for a in last['audios']], ['ref-audio', 'track'])
        self.assertEqual(last['audios'][1]['source_start_ms'], 5000)

    def test_previous_interval_and_external_result(self):
        for external in (False, True):
            data = self.data()
            intervals = [] if external else [dict(start_frame=0, end_frame=120)]
            intervals.append(dict(start_frame=120, end_frame=240, generation=dict(referencePrevious=True),
                                  previous_output_video='previous.mp4' if external else ''))
            data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24, intervals=intervals)])
            module.expand_keyframe_runs(data)
            last = data['clips'][-1]
            self.assertEqual(last['h3_timing']['context_frames'], 22)
            if external:
                self.assertEqual(last['previous_output_video'], 'previous.mp4')
            else:
                self.assertTrue(data['clips'][0]['save_latent'])
                self.assertEqual(last['h3_timing']['previous_source_clip_id'], data['clips'][0]['source_clip_id'])

    def test_missing_previous_generates_independently(self):
        data = self.data()
        data['clips'][0]['images'] = []
        data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24,
            intervals=[dict(start_frame=120, end_frame=240, generation=dict(referencePrevious=True))])])
        module.expand_keyframe_runs(data)
        row = data['clips'][0]
        self.assertFalse(row['reference_previous'])
        self.assertEqual(row['h3_timing']['context_frames'], 0)
        self.assertEqual(row['h3_timing']['play_frames'], 120)
        self.assertIsNone(row['h3_timing']['previous_source_clip_id'])
        self.assertNotIn('previous_output_video', row)
        self.assertTrue(data['h3_generation']['keyframe_runs'][0]['intervals'][0]['generation']['referencePrevious'])

    def test_selected_keyframe_falls_back_to_previous_reference_interval(self):
        data = self.data()
        data['materials'][0]['video_trim'].update(start=7, rate=2, duration=50)
        data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24,
            intervals=[dict(start_frame=120, end_frame=240, previous_clip_id='a', previous_end_frame=120,
                            generation=dict(referencePrevious=True))])])
        module.expand_keyframe_runs(data)
        row = data['clips'][0]
        self.assertTrue(row['reference_previous'])
        self.assertEqual(row['h3_timing']['context_frames'], 22)
        self.assertEqual(row['previous_reference_media']['videos'][0]['start'], 7)
        self.assertEqual(row['previous_reference_media']['videos'][0]['duration'], 10)

    def test_first_keyframe_uses_previous_clip_reference_audio(self):
        data = self.data()
        data['composition_clips'] = [dict(source_clip_id='previous', start_ms=0, end_ms=1000,
            audios=[dict(file='voice.wav', source_start_ms=4000, source_end_ms=5000)])]
        data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24,
            intervals=[dict(start_frame=0, end_frame=120, previous_clip_id='previous', previous_end_frame=24,
                            generation=dict(referencePrevious=True))])])
        module.expand_keyframe_runs(data)
        self.assertEqual(data['clips'][0]['previous_reference_media']['audios'][0]['file'], 'voice.wav')

    def test_long_whole_clip_continues_from_previous_selected_interval(self):
        data = self.data()
        data['clips'].append(dict(id='b', clip_role='video_ref', start_ms=26000, end_ms=51000,
            reference_previous=True, h3_timing=dict(context_frames=22, previous_source_clip_id='a')))
        data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24,
            intervals=[dict(start_frame=0, end_frame=600)])])
        module.expand_keyframe_runs(data, None)
        first, following = data['clips']
        self.assertTrue(first['save_latent'])
        self.assertEqual(following['id'], 'b')
        self.assertEqual(following['h3_timing']['play_frames'], 600)
        self.assertEqual(following['h3_timing']['previous_source_clip_id'], first['source_clip_id'])

    def test_previous_clip_length_does_not_change_current_interval_order(self):
        data = self.data()
        data['composition_clips'] = [dict(source_clip_id='previous', start_ms=0, end_ms=30000,
            audios=[dict(file='voice.wav', source_start_ms=0, source_end_ms=30000)])]
        data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24,
            intervals=[dict(start_frame=0, end_frame=120, previous_clip_id='previous', previous_end_frame=720,
                            generation=dict(referencePrevious=True)), dict(start_frame=120, end_frame=240)])])
        module.expand_keyframe_runs(data)
        self.assertEqual(len(data['clips']), 2)

    def test_output_names_use_zero_for_clip_and_one_based_keyframes(self):
        data = self.data()
        data['clips'][0]['output_video'] = 'folder/stamp_a_kf0.mp4'
        module.expand_keyframe_runs(data, None)
        self.assertEqual([r['output_video'] for r in data['clips']],
                         ['folder/stamp_a_kf0.mp4'])
        data = self.data()
        data['clips'][0]['output_video'] = 'folder/stamp_a_kf0.mp4'
        data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24,
            intervals=[dict(start_frame=0, end_frame=120, number=1), dict(start_frame=120, end_frame=600, number=2)])])
        module.expand_keyframe_runs(data, None)
        self.assertEqual([r['output_video'] for r in data['clips']],
                         ['folder/stamp_a_kf1.mp4', 'folder/stamp_a_kf2.mp4'])

    def test_selection_reference_slice_and_prompt(self):
        data = self.data()
        data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24,
            reference=dict(id='ref', start=7, rate=2), intervals=[dict(start_frame=120, end_frame=600, prompt='turn')])])
        original = copy.deepcopy(data['clips'][0])
        module.expand_keyframe_runs(data, None)
        row, = data['clips']
        segment = row['keyframe_segment']
        self.assertEqual((segment['start_frame'], segment['end_frame'], segment['parts']), (120, 600, 1))
        self.assertEqual((row['prompt'], segment['prompt']), ('turn', 'turn'))
        self.assertEqual(row['h3_timing']['play_frames'], 480)
        self.assertEqual(data['materials'][1]['video_trim'], dict(file='original.mp4', start=17, duration=40, rate=2))
        self.assertEqual(original['images'], [dict(id='ref')])

    def test_blank_keyframe_prompts_fall_back_per_interval(self):
        data = self.data()
        prompts = ['first shot', '', ' \n\t ', None]
        data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24,
            intervals=[dict(start_frame=i * 120, end_frame=(i + 1) * 120, prompt=prompt)
                       for i, prompt in enumerate(prompts)])])
        original = data['clips'][0]
        module.expand_keyframe_runs(data)
        expected = ['first shot', 'base', 'base', 'base']
        self.assertEqual([row['prompt'] for row in data['clips']], expected)
        self.assertEqual([row['keyframe_segment']['prompt'] for row in data['clips']], expected)
        self.assertEqual(original['prompt'], 'base')

    def test_segment_prompts_preserve_auto_prompt_and_global_selections(self):
        data = self.data()
        data['clips'][0].update(auto_prompt=True, h3_generated_prompt='stale automatic text',
                                prompt_includes=['clip'], use_prepend_prompt=True, use_append_prompt=False)
        original = copy.deepcopy(data['clips'][0])
        data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24,
            intervals=[dict(start_frame=0, end_frame=120, prompt='keyframe text', generation=dict(autoPrompt=True)),
                       dict(start_frame=120, end_frame=240, prompt=' \n ')])])
        module.expand_keyframe_runs(data)
        tree = ast.parse((Path(__file__).resolve().parents[1] / 'backend/cap_data_json_parser.py').read_text(encoding='utf-8'))
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'CAP_DataJsonClipParser')
        methods = [node for node in cls.body if isinstance(node, ast.FunctionDef)
                   and node.name in {'_compose_prompt', '_timeline_prompt_includes', '_ref_id'}]
        scope = {}
        exec(compile(ast.Module(body=methods, type_ignores=[]), '<prompt>', 'exec'), scope)
        parser = SimpleNamespace(_clip_prompt_includes=lambda row: row['prompt_includes'],
                                 _normalize_prompt_concat_order=lambda value: ['global', 'clip'],
                                 _strip_comment_lines=lambda text: text,
                                 _ref_list=lambda value: [],
                                 _timeline_prompt_includes=lambda row: scope['_timeline_prompt_includes'](None, row))
        for row, expected in zip(data['clips'], ['keyframe text', 'base']):
            self.assertEqual(row['auto_prompt'], expected == 'keyframe text')
            self.assertNotIn('h3_generated_prompt', row)
            compose = lambda: scope['_compose_prompt'](parser, row, '', prepend_prompt='selected global', append_prompt='unselected global')
            self.assertEqual(compose(), 'selected global\n\n' + expected)
            row.update(use_prepend_prompt=False, use_append_prompt=True)
            self.assertEqual(compose(), expected + '\n\nunselected global')
        self.assertTrue(original['auto_prompt'])
        self.assertEqual(original['h3_generated_prompt'], 'stale automatic text')

    def test_unsegmented_clip_keeps_its_prompt(self):
        for role in ['video_ref', 't2v']:
            with self.subTest(role=role):
                data = self.data()
                data['clips'][0].update(clip_role=role, end_ms=6000)
                self.assertFalse(module.expand_keyframe_runs(data))
                self.assertEqual(data['clips'][0]['prompt'], 'base')

    def test_no_end_only_interval_and_no_empty_run(self):
        data = self.data()
        data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24, intervals=[])])
        with self.assertRaises(ValueError): module.expand_keyframe_runs(data)

    def test_local_keyframes_slice_direct_video_references(self):
        for trim in [None, dict(file='original.mp4', start=7, rate=2)]:
            with self.subTest(trim=trim):
                data = self.data()
                data['materials'][0] = dict(id='ref', kind='video', file='direct.mp4')
                if trim:
                    data['materials'][0]['video_trim'] = trim
                data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24,
                    intervals=[dict(start_frame=364, end_frame=485, prompt='')])])
                original = copy.deepcopy(data['materials'][0])
                module.expand_keyframe_runs(data)
                row = data['clips'][0]
                material = next(item for item in data['materials'] if item['id'] == row['images'][0]['id'])
                rate = 2 if trim else 1
                self.assertAlmostEqual(material['video_trim']['start'], (7 if trim else 0) + 364 / 24 * rate)
                self.assertAlmostEqual(material['video_trim']['duration'], 121 / 24 * rate)
                self.assertEqual(data['materials'][0], original)

    def test_non_video_keyframes_slice_composed_reference(self):
        data = self.data()
        data['clips'][0].update(clip_role='multi_ref', end_ms=6000)
        data['materials'][0].update(reference_timeline=True, video_trim=dict(file='mixed.mp4', start=0, duration=5, rate=1))
        data['h3_generation'] = dict(keyframe_runs=[dict(clip_id='a', clip_start_ms=1000, fps=24,
            intervals=[dict(start_frame=48, end_frame=120, prompt='Turn around')])])
        self.assertTrue(module.expand_keyframe_runs(data))
        row = data['clips'][0]
        self.assertEqual(row['prompt'], 'Turn around')
        material = next(item for item in data['materials'] if item['id'] == row['images'][0]['id'])
        self.assertEqual(material['video_trim']['start'], 2)
        self.assertEqual(material['video_trim']['duration'], 3)


if __name__ == '__main__': unittest.main()
