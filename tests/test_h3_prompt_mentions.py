import ast
import copy
import importlib.util
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock
import sys
import types
from test_prompt_import import timeline_prompt_includes

path = Path(__file__).parents[1] / 'backend/h3_prompt_mentions.py'
package = types.ModuleType('mention_test_backend')
package.__path__ = [str(path.parent)]
sys.modules[package.__name__] = package
spec = importlib.util.spec_from_file_location('mention_test_backend.h3_prompt_mentions', path)
h3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h3)

class MentionTests(unittest.TestCase):
    def test_description_languages_and_dialogue(self):
        row = {'name': 'Hero'}
        read = Mock(return_value='[lang:ja] 主人公\n[lang::en] Hero\nin blue\n[lang:en] Second')
        prompt = '@Hero <desc> <DESC:EN> <desc:fr> <d>Hi <desc:en></d> <d>'
        self.assertEqual(h3.expand_description_markers(prompt, [row], description_for=read),
                         '@Hero 主人公 Hero in blue 主人公 <d>Hi <desc:en></d> 主人公')
        read.assert_called_once_with(row)
        self.assertEqual(h3.expand_description_markers('@Hero <desc:en>', [row], description_for=lambda _: 'A\nB'), '@Hero A B')

    def make_parser(self, read_metadata=None):
        tree = ast.parse((path.parent / 'cap_data_json_parser.py').read_text(encoding='utf-8'))
        parser = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'CAP_DataJsonClipParser')
        methods = {'_compose_prompt', '_compose_legacy_prompt', '_strip_comment_lines',
                   '_ref_list', '_ref_id', '_resolved_material_path', '_resolve_prompt_mentions',
                   '_build_clip_json', '_visual_ref_entry', '_ref_file', '_infer_kind'}
        parser.body = [n for n in parser.body if isinstance(n, ast.FunctionDef) and n.name in methods]
        scope = dict(os=os, copy=copy, json=json, read_asset_metadata=read_metadata, strip_comment_lines=h3.strip_comment_lines,
                     _timeline_prompt_includes=timeline_prompt_includes,
                     expand_description_markers=h3.expand_description_markers,
                     strip_frame_markers=h3.strip_frame_markers,
                     strip_video_markers=h3.strip_video_markers,
                     compile_bernini_mentions=h3.compile_bernini_mentions)
        exec(compile(ast.Module(body=[parser], type_ignores=[]), '<parser>', 'exec'), scope)
        return scope['CAP_DataJsonClipParser']()

    def test_bernini_clip_json_keeps_separate_video_inputs_and_their_materials(self):
        parser = self.make_parser()
        parser._resolve_file_path = lambda file, location: file
        materials = {
            'a': dict(id='a', name='人物', kind='image', file='hero.png'),
            's': dict(id='s', name='原片', kind='video', file='source.mp4'),
            'v': dict(id='v', name='动作', kind='video', file='dance.mp4', setting_description='挥手'),
        }
        clip = dict(agent='Bernini', images=['a', 's'], videos=[dict(id='s', enabled=False), 'v'],
                    prompt='@人物 @原片 @动作 <d>')
        result = json.loads(parser._build_clip_json(clip, materials, prepend_prompt=''))
        self.assertEqual([row['id'] for row in result['images']], ['a'])
        self.assertEqual([row['id'] for row in result['videos']], ['s', 'v'])
        self.assertEqual([row['id'] for row in result['materials']], ['a', 's', 'v'])
        self.assertEqual(result['prompt'], 'image0 @原片 @动作 挥手')

    def test_frame_markers_are_case_insensitive_and_local_to_first_last(self):
        assets = {'start':dict(name='开场', kind='image'), 'end':dict(name='这是尾帧', kind='image'),
                  'hero':dict(name='人物', kind='image', setting_description='蓝衣。')}
        parser = self.make_parser()
        for marker in ('ff', 'FF', 'fF', 'Ff', 'ef', 'Ef', 'eF', 'EF'):
            tail = marker.lower() == 'ef'
            image = 'end' if tail else 'start'
            name = assets[image]['name']
            gap = '' if marker.islower() else '  \t　'
            text = f'<{marker}>{gap}@{name}.\n<Subject 1>: @人物.<d>\n// <ff>@人物'
            clip = dict(clip_role='first_last', images=list(assets), prompt=text,
                        anchor_image_ids=['hero'], last_frame_media_id='hero')
            resolved = h3.resolve_frame_mentions(clip, assets)
            self.assertEqual(resolved['anchor_image_ids'], [image])
            self.assertEqual(resolved['last_frame_media_id'], 'end' if tail else '')
            self.assertEqual(parser._compose_prompt(resolved, '', assets, prepend_prompt=''),
                             f'@{name}.\n<Subject 1>: @人物.蓝衣。')
            self.assertEqual(clip['prompt'], text)
        plain = dict(clip_role='multi_ref', images=list(assets), prompt='<FF>@开场')
        self.assertEqual(parser._compose_prompt(plain, '', assets, prepend_prompt=''), '<FF>@开场')
        plain['prompt'] = '<f>@开场 <e>@这是尾帧'
        self.assertIs(h3.resolve_frame_mentions(plain, assets), plain)

    def test_video_markers_are_only_removed_from_bernini_model_text(self):
        compose = self.make_parser()._compose_prompt
        assets = {'i': dict(name='人物'), 's': dict(kind='video', name='原片'), 'r': dict(kind='video', name='动作')}
        clip = dict(agent='Bernini', images=list(assets), prompt='<sV>　@原片，@人物 跳舞。')
        self.assertEqual(compose(clip, '', assets, prepend_prompt='<RV> @动作。'), '@动作。\n\n@原片，image0 跳舞。')
        self.assertEqual(clip['prompt'], '<sV>　@原片，@人物 跳舞。')
        clip['agent'] = 'MiniMaxH3'
        self.assertEqual(compose(clip, '', assets, prepend_prompt=''), clip['prompt'])

    def test_bernini_numbers_images_in_clip_order_across_prompt_parts(self):
        compose = self.make_parser()._compose_prompt
        assets = {'a': dict(name='柳云舒'), 'b': dict(file='refs/纸灯(2).png'),
                  'v': dict(name='动作', kind='video')}
        raw = '跟随@柳云舒，望向@纸灯(2).png。@柳云舒 回头。@未知 image3'
        clip = dict(agent='Bernini', prompt=raw, images=[dict(id='b', use_prompt=False), 'v', 'a'])
        full = compose(clip, '', assets, prepend_prompt='开场@柳云舒。', append_prompt='结尾@纸灯(2).png。')
        self.assertEqual(full, '开场image1。\n\n跟随image1，望向image0。image1 回头。@未知 image3\n\n结尾image0。')
        self.assertEqual(clip['prompt'], raw)
        clip['images'] = ['a', 'b']
        self.assertEqual(compose(clip, '', assets, prepend_prompt=''), '跟随image0，望向image1。image0 回头。@未知 image3')
        for agent in ('MiniMaxH3', 'LTX', 'Wan', 'other'):
            clip['agent'] = agent
            self.assertEqual(compose(clip, '', assets, prepend_prompt=''), raw)

    def test_old_resource_flag_does_not_append_subject_descriptions(self):
        compose = self.make_parser()._compose_prompt
        assets = {
            'a': dict(name='若曦', kind='image', setting_description='黑发。\r\n // hidden\n白衣。'),
            'b': dict(name='若曦 A', kind='image', setting_description='短发。'),
            'c': dict(file='refs/背景(2).png', kind='image', setting_description='球场。'),
            'd': dict(name='禁用', kind='image', setting_description='hidden'),
            'e': dict(name='舞蹈', kind='video', setting_description='video'),
            'f': dict(name='未引用', kind='image', setting_description='unused'),
        }
        raw = ('subject_definitions:\n<Subject 1>: @若曦.\n- <Subject 2>：@若曦 A、@背景(2).png。\n'
               '<Subject 3>: @禁用 @舞蹈 @未找到\n<Subject 4>: @若曦 A. 短发。\nsummary: @若曦')
        clip = dict(prompt=raw, prompt_includes=['resource', 'clip'],
                    images=['a', 'b', 'c', dict(id='d', use_prompt=False), 'f'], videos=['e'])
        full = compose(clip, '', assets, prepend_prompt='Style\n// ignore', append_prompt='Sound')
        self.assertEqual(full, 'Style\n\n' + raw + '\n\nSound')
        compiled = h3.compile_h3_mentions(full, [(assets['b'], '<Picture 1>'), (assets['a'], '<Picture 2>')])
        self.assertIn('<Subject 1>: <Picture 2>.\n', compiled)
        self.assertEqual(clip['prompt'], raw)
        clip['prompt_includes'] = ['clip']
        self.assertEqual(compose(clip, '', assets, prepend_prompt=''), raw)
        clip['prompt_includes'] = ['resource']
        self.assertEqual(compose(clip, '', assets, prepend_prompt='<Subject 1>: @若曦.'), '<Subject 1>: @若曦.')
        clip.update(auto_prompt=True, h3_generated_prompt='<Subject 1>: @若曦. 黑发。 白衣。')
        self.assertEqual(compose(clip, '', assets, prepend_prompt='Style'), clip['h3_generated_prompt'])

    def test_subject_positions_are_local_to_each_mention(self):
        compose = self.make_parser()._compose_prompt
        assets = {'a': dict(name='若曦', setting_description='黑发。'), 'b': dict(name='音沐', setting_description='红发。')}
        raw = '<Subject 1>: @若曦.<d> aaa bb cccc。 @音沐. @若曦.<D> 右侧。\nsummary: @若曦.<d>'
        expected = '<Subject 1>: @若曦.黑发。 aaa bb cccc。 @音沐. @若曦.黑发。 右侧。\nsummary: @若曦.黑发。'
        for includes in (['clip'], ['clip', 'resource'], ['media', 'clip']):
            clip = dict(prompt=raw, images=['a', 'b'], prompt_includes=includes)
            full = compose(clip, '', assets, prepend_prompt='')
            self.assertEqual(full, expected)
            self.assertEqual(clip['prompt'], raw)
            compiled = h3.compile_h3_mentions(full, [(assets['a'], '<Picture 2>'), (assets['b'], '<Picture 1>')])
            self.assertEqual(compiled, expected.replace('@若曦', '<Picture 2>').replace('@音沐', '<Picture 1>'))
        clip.update(prompt='<Subject 2>: @若曦<D> <描述> <description> <desc> <d>[Chinese]你好</d> @不存在.<d>', prompt_includes=['clip'])
        self.assertEqual(compose(clip, '', assets, prepend_prompt=''), '<Subject 2>: @若曦 黑发。 <描述> <description> 黑发。 <d>[Chinese]你好</d> @不存在.<d>')

    def test_plain_text_uses_only_the_nearest_asset_on_the_same_line(self):
        compose = self.make_parser()._compose_prompt
        assets = {'a': dict(name='若曦', setting_description='黑发'),
                  'b': dict(name='音沐', setting_description='红发'),
                  'v': dict(kind='video', name='动作', setting_description='挥手'),
                  's': dict(kind='audio', name='音乐', setting_description='弦乐')}
        raw = '@若曦 看向 @音沐，<d>，<D>。@动作 <d> @音乐 <d>\n<d> @若曦<d> @未知 <d>\n@若曦 说 <d>[Chinese]你好</d>'
        expected = '@若曦 看向 @音沐，红发，红发。@动作 挥手 @音乐 弦乐\n<d> @若曦 黑发 @未知 <d>\n@若曦 说 <d>[Chinese]你好</d>'
        clip = dict(prompt=raw, images=['a', dict(id='b', use_prompt=False)], videos=['v'], audios=[dict(id='s')])
        for agent in ('MiniMaxH3', 'Bernini', 'LTX'):
            clip['agent'] = agent
            actual = compose(clip, '', assets, prepend_prompt='@音沐 <d>', append_prompt='<d>')
            full = '@音沐 红发\n\n' + expected + '\n\n<d>'
            if agent == 'Bernini':
                full = full.replace('@若曦', 'image0').replace('@音沐', 'image1')
            self.assertEqual(actual, full)
            self.assertEqual(clip['prompt'], raw)
        clip['prompt'] = '@若曦 <d> 说 <d>[Chinese]你好\n@音沐，早上好</d>。@动作 <D>'
        self.assertEqual(compose(clip, '', assets, prepend_prompt=''),
                         '@若曦 黑发 说 <d>[Chinese]你好\n@音沐，早上好</d>。@动作 挥手')

    def test_background_prefers_edited_description_and_only_reads_missing_image_once(self):
        read = Mock(return_value={'description': '图片描述。'})
        parser = self.make_parser(read)
        parser._clip_prompt_includes = lambda clip: ['clip']
        parser._normalize_prompt_concat_order = lambda order: ['clip']
        image = dict(id='a', name='老鬼', kind='image', file=str(path.resolve()), setting_description='手写描述。')
        clip = dict(prompt='<Subject 1>: @老鬼.<d> @老鬼.<D>', images=['a'])
        self.assertEqual(parser._compose_prompt(clip, '', {'a': image}), '<Subject 1>: @老鬼.手写描述。 @老鬼.手写描述。')
        read.assert_not_called()
        image['setting_description'] = ' '
        self.assertEqual(parser._compose_prompt(clip, '', {'a': image}), '<Subject 1>: @老鬼.图片描述。 @老鬼.图片描述。')
        read.assert_called_once_with(image['file'], 'image')
        self.assertEqual(image['setting_description'], ' ')
        clip['prompt'] = '<Subject 1>: @老鬼.'
        self.assertEqual(parser._compose_prompt(clip, '', {'a': image}), clip['prompt'])
        read.assert_called_once()
        clip.update(images=[image], prompt_includes=['clip', 'resource'])
        self.assertEqual(parser._compose_prompt(clip, '', {}), clip['prompt'])
        read.assert_called_once()
        clip['prompt'] += ' <d>'
        self.assertEqual(parser._compose_prompt(clip, '', {}), '<Subject 1>: @老鬼. 图片描述。')
        self.assertEqual(parser._compose_prompt(clip, '', None), clip['prompt'], 'text-only runs skip inline attachments')
        self.assertEqual(read.call_count, 2)

    def test_pasted_keyframe_mentions_only_load_for_the_requested_clip(self):
        run = dict(clip_id='a', intervals=[dict(prompt='<Subject 1>: @人物.')])
        project = dict(media=[dict(id='hero', name='人物')], settings=dict(h3_generation=dict(keyframe_runs=[run])))
        self.assertEqual(h3.prompt_reference_rows(project, dict(id='a')), project['media'])
        self.assertEqual(h3.prompt_reference_rows(project, dict(id='b')), [])

    def test_commented_refmods_do_not_load_but_explicit_bindings_remain(self):
        refs = [{'path':'短剧/半身'}, {'path':'打斗/回旋踢'}]
        self.assertEqual(h3.refmod_reference_rows(refs, '// @短剧/半身\n动作 @打斗/回旋踢'), refs[1:])
        self.assertEqual(h3.refmod_reference_rows(refs, '// @短剧/半身\n保留 @短剧/半身'), refs)
        self.assertEqual(h3.refmod_reference_rows(refs, 'Action without named references'), refs)
    def test_final_model_prompt_removes_comments_before_resolving_mentions(self):
        text = "// @missing disabled\r\n  // hidden\rAction @hero\nhttps://example.com\ntext // inline"
        refs = [({'name': 'hero'}, '<Picture 1>'), ({'name': 'missing'}, None)]
        self.assertEqual(h3.compile_h3_mentions(text, refs),
                         "Action <Picture 1>\nhttps://example.com\ntext // inline")
        self.assertEqual(h3.compile_h3_mentions("// hidden\nAction", []), "Action")
        self.assertEqual(h3.compile_h3_mentions("// hidden", []), "")

    def test_composed_video_retains_source_filename_mention(self):
        name = '20261004-232525_clip_1_muse9kgj__kf1_1__h3v2_c0_r124_h0_t3_f24000_s0_n0.mp4'
        refs = [({'name': 'Reference timeline', 'prompt_aliases': [name]}, '<Video 1>')]
        self.assertEqual(h3.compile_h3_mentions('subject_definitions:@' + name + ' : 动作参考视频。', refs),
                         'subject_definitions:<Video 1> : 动作参考视频。')

    def test_commented_mentions_do_not_load_selected_assets(self):
        project = {'media': [{'id': 'hero', 'name': '流川枫长发', 'kind': 'image'}]}
        clip = {'prompt': '//@流川枫长发 个', 'prompt_media_ids': ['hero']}
        self.assertEqual(h3.prompt_reference_rows(project, clip), [])
        clip['prompt'] += '\n@流川枫长发 扣篮'
        self.assertEqual([row['id'] for row in h3.prompt_reference_rows(project, clip)], ['hero'])
    def test_chinese_prose_before_mentions_in_all_sections(self):
        refs = [({'name': '樱木花道'}, '<Picture 1>'), ({'name': '球场'}, '<Picture 2>')]
        text = 'summary: 一名运动员@樱木花道 在室内篮球场@球场 完成扣篮。\ndetailed_description: 跟随@樱木花道，动作参考<Video 1>。'
        self.assertEqual(h3.compile_h3_mentions(text, refs),
            'summary: 一名运动员<Picture 1> 在室内篮球场<Picture 2> 完成扣篮。\ndetailed_description: 跟随<Picture 1>，动作参考<Video 1>。')
        project = {'media': [{'id': 'hero', 'name': '樱木花道'}, {'id': 'court', 'name': '球场'}]}
        self.assertEqual([row['id'] for row in h3.prompt_reference_rows(project, {'prompt': text})], ['hero', 'court'])

    def test_actual_reference_order_and_names(self):
        refs = [({'name':'角色'}, '<Picture 2>'), ({'name':'角色 A'}, '<Picture 1>'),
                ({'name':'动作'}, '<Video 1>'), ({'name':'声音'}, '<Audio 2>')]
        self.assertEqual(h3.compile_h3_mentions('@角色 A follows @动作 with @声音. @角色', refs),
                         '<Picture 1> follows <Video 1> with <Audio 2>. <Picture 2>')
        self.assertEqual(h3.compile_h3_mentions('a@角色 @角色ABC @unknown <Picture 1>', refs),
                         'a@角色 @角色ABC @unknown <Picture 1>')
    def test_invalid_reference_is_not_silently_misbound(self):
        with self.assertRaisesRegex(ValueError, 'Ambiguous'):
            h3.compile_h3_mentions('@hero', [({'name':'hero'},'<Picture 1>'),({'name':'hero'},'<Picture 2>')])
        with self.assertRaisesRegex(ValueError, 'not loaded'):
            h3.compile_h3_mentions('@hero', [({'name':'hero'},None)])
    def test_prompt_only_references_do_not_modify_visible_media(self):
        project = {'media':[{'id':'v','name':'motion','kind':'video','video_shots':{'points':[{'description':'@hero'}]}},
                            {'id':'i','name':'hero','kind':'image'}, {'id':'a','name':'voice','kind':'audio'}],
                   'settings':{'prepend_prompt':'@voice'}}
        clip = {'media_ids':['v'],'prompt_media_ids':['i'],'prompt':'@hero'}
        refs = h3.prompt_reference_rows(project,clip)
        self.assertEqual([r['id'] for r in refs], ['i','a'])
        self.assertEqual(clip['media_ids'],['v'])
        clip['use_prepend_prompt']=False
        self.assertEqual([r['id'] for r in h3.prompt_reference_rows(project,clip)], ['i'])
    def test_builtin_skill_preserves_user_structure(self):
        text=h3.h3_prompt_skill({'agent':'MiniMaxH3','skill':'USER STYLE'})
        self.assertIn('do not force a six-section',text)
        self.assertIn('after loading the files',text)
        self.assertTrue(text.endswith('USER STYLE'))
        self.assertEqual(h3.h3_prompt_skill({'agent':'Wan','skill':'USER STYLE'}),'USER STYLE')

if __name__ == '__main__': unittest.main()
