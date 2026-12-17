import ast
import datetime
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from test_h3_prompt_mentions import h3 as mentions
from test_h3_context_media import media


ROOT = Path(__file__).resolve().parents[1]
tree = ast.parse((ROOT / 'backend/cap_timeline_editor.py').read_text(encoding='utf-8-sig'))
node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'CAP_TimelineEditor')
contract = {n.targets[0].id: ast.literal_eval(n.value) for n in node.body
            if isinstance(n, ast.Assign) and n.targets[0].id in ('RETURN_NAMES', 'RETURN_TYPES')}
execute = next(n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == 'execute')
helpers = [n for n in tree.body if isinstance(n, ast.FunctionDef)
           and n.name in ('_generation_media', '_media_enabled', '_clip_image_refs')]
timeline_execute = compile(ast.Module(body=[*helpers, execute], type_ignores=[]), '<timeline execute>', 'exec')


class TimelineOutputsTests(unittest.TestCase):
    def test_generation_uses_active_mentions_without_changing_saved_bindings(self):
        namespace = dict(prompt_reference_rows=mentions.prompt_reference_rows)
        exec(timeline_execute, namespace)
        project = dict(media=[dict(id=name, name=name, kind=kind) for name, kind in (
            ('hero', 'image'), ('tail', 'image'), ('old', 'image'), ('music', 'audio'), ('motion', 'video'))])
        clip = dict(media_ids=['old', 'tail', 'hero', 'motion'], media_enabled=[True, True, False, True],
                    prompt_media_ids=['old'], reference_timeline=dict(videos=[dict(media_id='motion')]))
        saved = json.dumps(clip)
        entries, audio, timeline = namespace['_generation_media'](project, clip, '@tail @hero @music\n  // @motion @old')
        self.assertEqual([row['id'] for row in entries], ['tail'])
        self.assertEqual([row['id'] for row in audio], ['music'])
        self.assertIsNone(timeline)
        entries, audio, timeline = namespace['_generation_media'](project, clip, '// @motion\n@motion')
        self.assertEqual(timeline['videos'], [{'media_id': 'motion'}])
        self.assertEqual((entries, audio), ([], []))
        self.assertEqual(json.dumps(clip), saved)

    def test_single_clip_keeps_existing_predecessor_video_before_filtering(self):
        from test_h3_timing import h3
        namespace = dict(prompt_reference_rows=mentions.prompt_reference_rows, json=json, datetime=datetime, PROJECT_VERSION='test', SCHEMA_VERSION=4,
                         clear_clip_prompt_vl=lambda: None, _setting_prompt=lambda s, k: s.get(k, ''),
                         _safe_filename_part=lambda name, default: name or default,
                         plan_h3_clips=h3.plan_h3_clips, previous_context_media=media.previous_context_media, _is_subtitle_clip=lambda c: False,
                         _strip_comment_lines=lambda s: s,
                         _clip_role_fields=lambda c: (c.get('clip_role', 'multi_ref'), ''), _clip_agent_fields=lambda c: ('MiniMaxH3', ''),
                         _timeline_prompt_includes=lambda c: ['clip'], _clip_seed=lambda c: 1,
                         _h3_motion_context_length=lambda c: c.get('h3_motion_context_length', 0))
        exec(timeline_execute, namespace)
        first = dict(id='a', prompt='First', save_latent=True, generated_videos=[
            dict(file='b_previous_run.mp4', enabled=True, h3_context_from='b-video'),
            dict(file='disabled.mp4', enabled=False), dict(file='existing.mp4'), dict(file='older.mp4')])
        second = dict(last_frame_media_id='tail-image', id='b', prompt='Second', reference_previous=True, h3_motion_context_length=22, h3_drafts=[{'id': 'preview', 'enabled': True}],
                      head_extend_sec=2, tail_extend_sec=3, generate_preview_video=True)
        instance = SimpleNamespace(
            _project=lambda value: json.loads(value),
            _visual_segments=lambda clips: [(first, 0, 5000, 0), (second, 5000, 10000, 0)],
            _audio_slices=lambda *a: [], _concat_runtime_clips_audio=lambda *a, **kw: None,
            _prepare_frame_seq_dir=lambda: 'frame-dir')
        project = dict(id='20261016-1234abcd', name='Original', settings=dict(runtime_only_clip_ids=['b'], gen_video_stamp='20261016-100000'), tracks=[])
        result = namespace['execute'](instance, 24, 864, 480, 'test', json.dumps(project))
        catalog = json.loads(result[3])['composition_clips']
        self.assertEqual([row['source_clip_id'] for row in catalog], ['a', 'b'])
        self.assertEqual(catalog[0]['output_video'], 'existing.mp4')
        rows = json.loads(result[3])['clips']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['source_clip_id'], 'b')
        self.assertEqual(h3.H3_SUFFIX.sub('', rows[0]['output_video']), 'CapTimelineEditor/20261016-1234abcd/20261016-100000_b_kf0.mp4')
        project['name'] = 'Renamed'
        renamed = json.loads(namespace['execute'](instance, 24, 864, 480, 'test', json.dumps(project))[3])
        self.assertEqual(renamed['clips'][0]['output_video'], rows[0]['output_video'])
        self.assertEqual(rows[0]['last_frame_media_id'], '')
        self.assertEqual(rows[0]['h3_drafts'], second['h3_drafts'])
        self.assertEqual(rows[0]['previous_output_video'], 'existing.mp4')
        self.assertEqual(rows[0]['h3_timing']['context_frames'], 22)
        self.assertEqual((rows[0]['start_ms'], rows[0]['end_ms']), (5000, 10000))
        self.assertEqual(rows[0]['h3_timing']['head_frames'], 0)
        self.assertEqual(rows[0]['h3_timing']['play_frames'], 120)
        for removed in ('head_extend_sec', 'tail_extend_sec', 'generate_preview_video'):
            self.assertNotIn(removed, rows[0])
        second['reference_previous'] = False
        independent = json.loads(namespace['execute'](instance, 24, 864, 480, 'test', json.dumps(project))[3])['clips'][0]
        self.assertNotIn('previous_output_video', independent)
        self.assertNotIn('h3_timing', independent)
        self.assertEqual(independent['h3_motion_context_length'], 0)
        first['save_latent'] = False
        first['reference_previous'] = False
        second['reference_previous'] = True
        second['h3_motion_context_length'] = 0
        project['settings']['runtime_only_clip_ids'] = ['a']
        prior = json.loads(namespace['execute'](instance, 24, 864, 480, 'test', json.dumps(project))[3])['clips'][0]
        self.assertTrue(prior['save_latent'], 'future dependency must survive single-clip filtering')
        self.assertFalse(prior['save_latent_manual'])
        first.update(save_latent=True, save_latent_manual=False)
        prior = json.loads(namespace['execute'](instance, 24, 864, 480, 'test', json.dumps(project))[3])['clips'][0]
        self.assertTrue(prior['save_latent'])
        self.assertFalse(prior['save_latent_manual'], 'automatic saves serialized by the editor are not manual exports')
        project['settings']['runtime_only_clip_ids'] = ['b']
        current = json.loads(namespace['execute'](instance, 24, 864, 480, 'test', json.dumps(project))[3])['clips'][0]
        self.assertEqual(current['h3_timing']['context_frames'], 22)
        project['media'] = [dict(id='ref', name='motion', file='reference.mp4', kind='video', location='input')]
        first.update(prompt='First @motion', media_ids=['ref'])
        namespace['_add_material'] = lambda *args: 'ref'
        namespace['resolve_media_path'] = lambda name, **kwargs: 'input/' + name
        current = json.loads(namespace['execute'](instance, 24, 864, 480, 'test', json.dumps(project))[3])['clips'][0]
        self.assertEqual(current['previous_reference_video'], 'input/reference.mp4')
        first['prompt'] = 'First\n// @motion'
        first['prompt_media_ids'] = ['ref']
        current = json.loads(namespace['execute'](instance, 24, 864, 480, 'test', json.dumps(project))[3])['clips'][0]
        self.assertFalse(current.get('previous_reference_video'))
        self.assertEqual(first['media_ids'], ['ref'])
        original_videos = first['generated_videos']
        first['generated_videos'] = original_videos[:1]
        result = namespace['execute'](instance, 24, 864, 480, 'test', json.dumps(project))
        self.assertNotIn('previous_output_video', json.loads(result[3])['clips'][0])
        first['generated_videos'] = original_videos
        audio_rows = [{'id': 'audio-reference'}]
        calls = []
        instance._audio_slices = lambda *a: calls.append(a) or audio_rows
        for role, option, expected in [('multi_ref', None, False), ('multi_ref', True, True),
                                       ('digital_human', None, True), ('digital_human', False, False)]:
            with self.subTest(role=role, option=option):
                second['clip_role'] = role
                second.pop('use_audio_track_audio', None)
                if option is not None:
                    second['use_audio_track_audio'] = option
                calls.clear()
                result = namespace['execute'](instance, 24, 864, 480, 'test', json.dumps(project))
                row = json.loads(result[3])['clips'][0]
                self.assertEqual(row['use_audio_track_audio'], expected)
                self.assertEqual(row['audios'], audio_rows if expected else [])
                self.assertEqual(len(calls), int(expected), 'disabled clips must not collect or mix track audio')

    def test_reference_composition_respects_selected_clips_and_dependencies(self):
        from test_h3_timing import h3
        calls = []
        def compose(project, clip, resolve):
            calls.append(clip['id'])
            if clip['id'] == 'unrelated':
                raise FileNotFoundError('unrelated missing reference.mp4')
            return [dict(id='ref_' + clip['id'], kind='video', file=clip['id'] + '.mp4')]
        namespace = dict(prompt_reference_rows=mentions.prompt_reference_rows, json=json, datetime=datetime,
            PROJECT_VERSION='test', SCHEMA_VERSION=4, clear_clip_prompt_vl=lambda: None,
            _setting_prompt=lambda s, k: s.get(k, ''), _safe_filename_part=lambda n, d: n or d,
            plan_h3_clips=h3.plan_h3_clips, previous_context_media=media.previous_context_media, _is_subtitle_clip=lambda c: False,
            _strip_comment_lines=lambda s: s,
            _clip_role_fields=lambda c: ('multi_ref', ''), _clip_agent_fields=lambda c: ('MiniMaxH3', ''),
            _timeline_prompt_includes=lambda c: ['clip'], _clip_seed=lambda c: 1,
            _h3_motion_context_length=lambda c: c.get('h3_motion_context_length', 0),
            compose_reference_timeline=compose,
            _add_material=lambda materials, seen, row, resolve: row['id'],
            resolve_media_path=lambda name, **kw: name)
        exec(timeline_execute, namespace)
        unrelated = dict(id='unrelated', prompt='Old clip @motion', reference_timeline={'videos': [{'media_id': 'motion'}]})
        previous = dict(id='previous', prompt='Previous @motion', reference_timeline={'videos': [{'media_id': 'motion'}]},
                        generated_videos=[dict(file='existing.mp4')])
        selected = dict(id='selected', prompt='Run @motion', reference_timeline={'videos': [{'media_id': 'motion'}]}, reference_previous=False)
        instance = SimpleNamespace(_project=json.loads,
            _visual_segments=lambda clips: [(unrelated, 0, 5000, 0), (previous, 5000, 10000, 0), (selected, 10000, 15000, 0)],
            _audio_slices=lambda *a: [], _concat_runtime_clips_audio=lambda *a, **kw: None,
            _prepare_frame_seq_dir=lambda: 'frame-dir')
        project = dict(settings=dict(runtime_only_clip_ids=['selected']), tracks=[],
                       media=[dict(id='motion', name='motion', kind='video', file='motion.mp4')])
        def run():
            return json.loads(namespace['execute'](instance, 24, 864, 480, 'test', json.dumps(project))[3])
        data = run()
        self.assertEqual(calls, ['selected'])
        self.assertEqual([c['source_clip_id'] for c in data['clips']], ['selected'])
        self.assertEqual(len(data['composition_clips']), 3)
        calls.clear()
        selected['reference_previous'] = True
        selected['h3_motion_context_length'] = 22
        data = run()
        self.assertEqual(calls, ['selected', 'previous'])
        self.assertEqual(data['clips'][0]['previous_reference_video'], 'previous.mp4')
        self.assertEqual(data['clips'][0]['previous_output_video'], 'existing.mp4')
        calls.clear()
        selected['reference_previous'] = False
        project['settings']['h3_generation'] = dict(keyframe_runs=[dict(clip_id='selected',
            intervals=[dict(generation=dict(referencePrevious=True), previous_clip_id='previous')])])
        run()
        self.assertEqual(calls, ['previous', 'selected'], 'keyframe-only continuation composes its previous reference timeline')
        project['settings']['runtime_only_clip_ids'] = ['unrelated']
        with self.assertRaises(FileNotFoundError):
            run()
        project['settings'].pop('runtime_only_clip_ids')
        with self.assertRaises(FileNotFoundError):
            run()

    def test_execution_matches_output_contract_and_preserves_prompt_data(self):
        namespace = dict(json=json, datetime=datetime, PROJECT_VERSION='test', SCHEMA_VERSION=4,
                         clear_clip_prompt_vl=lambda: None, _setting_prompt=lambda s, k: s.get(k, ''),
                         _safe_filename_part=lambda name, default: name or default,
                         plan_h3_clips=lambda clips, fps: None)
        exec(timeline_execute, namespace)
        audio = object()
        instance = SimpleNamespace(
            _project=lambda value: json.loads(value), _visual_segments=lambda clips: [],
            _concat_runtime_clips_audio=lambda clips, materials: audio,
            _prepare_frame_seq_dir=lambda: 'frame-dir',
        )
        project = json.dumps(dict(settings=dict(prepend_prompt='Keep style', append_prompt='Keep ending'), tracks=[]))
        result = namespace['execute'](instance, 24, 864, 480, 'test', project)
        self.assertEqual(contract['RETURN_NAMES'], ('fps', 'width', 'height', 'data_json', 'clips_length',
                                                    'total_frame_count', 'clips_audio', 'frame_seq_dir'))
        self.assertEqual(contract['RETURN_TYPES'], ('FLOAT', 'INT', 'INT', 'STRING', 'INT', 'INT', 'AUDIO', 'STRING'))
        self.assertEqual(len(result), len(contract['RETURN_NAMES']))
        self.assertEqual(result[:3], (24.0, 864, 480))
        self.assertEqual(result[4:], (0, 1, audio, 'frame-dir'))
        data = json.loads(result[3])
        self.assertEqual(data['prepend_prompt'], 'Keep style')
        self.assertEqual(data['append_prompt'], 'Keep ending')
        for language in ('en', 'zh', 'ja'):
            locale = json.loads((ROOT / 'locales' / language / 'nodeDefs.json').read_text(encoding='utf-8-sig'))
            self.assertEqual(tuple(locale['CAP_TimelineEditor']['outputs']), contract['RETURN_NAMES'])


class ParserLastFrameTests(unittest.TestCase):
    def test_explicit_assignment_and_disabled_tail(self):
        tree = ast.parse((Path(__file__).parents[1] / 'backend/cap_data_json_parser.py').read_text(encoding='utf-8'))
        parser = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'CAP_DataJsonClipParser')
        execute = next(n for n in parser.body if isinstance(n, ast.FunctionDef) and n.name == 'execute')
        begin = next(i for i, n in enumerate(execute.body) if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Tuple) and n.targets[0].elts[0].id == 'first_refs')
        code = compile(ast.Module(body=execute.body[begin:begin + 4], type_ignores=[]), '<parser frame assignment>', 'exec')
        node = SimpleNamespace(_ref_id=lambda ref: ref['id'], _first_loadable_image=lambda refs, materials: refs[0]['id'] if refs else None)
        for refs, expected in [([{'id':'tail'}, {'id':'head'}], ('head','tail')), ([{'id':'tail'}], (None,'tail')), ([{'id':'head'}], ('head',None))]:
            scope = dict(self=node, clip={'clip_role':'first_last','last_frame_media_id':'tail'}, refs=refs, materials={})
            exec(code, scope)
            self.assertEqual((scope['first_frame'],scope['last_frame']), expected)
        scope = dict(self=node, clip=dict(clip_role='first_last', last_frame_media_id='tail', anchor_image_ids=['tail']),
                     refs=[{'id':'hero'}, {'id':'tail'}], materials={})
        exec(code, scope)
        self.assertEqual((scope['first_frame'], scope['last_frame']), (None, 'tail'))
        scope['clip']['first_frame_media_id'] = 'tail'
        exec(code, scope)
        self.assertEqual((scope['first_frame'], scope['last_frame']), ('tail', 'tail'))
        scope['clip']['last_frame_media_id'] = ''
        exec(code, scope)
        self.assertEqual((scope['first_frame'], scope['last_frame']), ('tail', None))


if __name__ == '__main__':
    unittest.main()
