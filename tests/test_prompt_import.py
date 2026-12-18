import ast
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import unittest


source = Path(__file__).resolve().parents[1] / 'backend/cap_timeline_project_io.py'
tree = ast.parse(source.read_text(encoding='utf-8-sig'))
scope = dict(json=json, re=re, hashlib=hashlib, datetime=datetime, SCHEMA_VERSION=5,
             KIND_SUBDIR={'image':'images', 'video':'videos', 'audio':'audios'})
exec(compile(ast.fix_missing_locations(ast.Module(body=[ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0)]
                       + [n for n in tree.body if isinstance(n, ast.FunctionDef)], type_ignores=[])), str(source), 'exec'), scope)
migrate = scope['migrate_project']
timeline_prompt_includes = scope['_timeline_prompt_includes']


class PromptImportTest(unittest.TestCase):
    def project(self):
        def prompt(sound):
            return ('  # keep comment\r\nsubject_definitions:\r\n角色\r\nsummary:\r\n总结\r\n'
                    'retention_analysis:\r\n原样\r\ndetailed_description:\r\n动作\r\n'
                    f'overall_soundscape:\r\n{sound}\r\nnon_diegetic_music:\r\nn/a.\r\ncustom_section:\r\n日本語  \r\n')
        return {'schema_version':4, 'media':[], 'settings':{
            'prepend_prompt':'  风格\n# comment\n', 'append_prompt':'non_diegetic_music:\nn/a.',
            'negative_prompt':'stale alias'}, 'tracks':[{'type':'director','clips':[
                {'id':'a','prompt':prompt('雨声')}, {'id':'b','prompt':prompt('鸟鸣')}]}]}

    def test_manual_references_migrate_once_in_original_slot_order(self):
        project = self.project()
        project['media'] = [dict(id=k, name=name, kind='video' if k == 'v' else 'image', file=k + '.png')
                            for k, name in [('a','若曦'), ('b','音沐'), ('v','动作'), ('c','夜景'), ('d','夜景')]]
        project['tracks'][0]['clips'] = [
            dict(media_ids=['b','a','v'], prompt='<Picture 2>转身\n// @音沐\n<Video 1>',
                 keyframes=dict(points=[dict(description='看向 <Picture 2>'), dict(description='')])),
            dict(agent='Bernini', media_ids=['a','b'], media_enabled=[False,True], prompt='image0转身'),
            dict(media_ids=['a','a','c'], prompt='缓慢推近'),
        ]
        project['tracks'].append(dict(type='media', clips=[dict(media_ids=['a'],prompt='原文')]))
        result = migrate(project)
        shot, bernini, plain = result['tracks'][0]['clips']
        self.assertEqual(shot['prompt'], '@若曦 转身\n// @音沐\n@动作')
        self.assertEqual(shot['keyframes']['points'], [dict(description='看向 @若曦\n@动作'), dict(description='')])
        self.assertEqual(bernini['prompt'], '@音沐 转身')
        self.assertEqual(plain['prompt'], '缓慢推近\n@若曦')
        self.assertEqual(result['tracks'][1]['clips'][0]['prompt'], '原文')
        plain['prompt'] = '缓慢推近'
        self.assertEqual(migrate(result)['tracks'][0]['clips'][2]['prompt'], '缓慢推近')

    def test_old_description_flags_are_discarded_without_enabling_clip_text(self):
        project = self.project()
        clips = project['tracks'][0]['clips']
        clips[0]['prompt_includes'] = ['resource', 'clip']
        clips[1]['prompt_includes'] = ['media']
        migrated = migrate(project)['tracks'][0]['clips']
        self.assertEqual([c['prompt_includes'] for c in migrated], [['clip'], []])

    def test_named_references_can_share_a_file(self):
        project = self.project()
        project['media'] = [dict(id=key, kind='image', name=name, file='room.png')
                            for key, name in [('a', '入室'), ('b', '回首')]]
        project['tracks'][0]['clips'][0].update(media_ids=['b'], prompt='Picture 1', clip_role='first_last')
        result = migrate(project)
        self.assertEqual(result['tracks'][0]['clips'][0]['prompt'], '@回首')
        self.assertEqual([row['id'] for row in result['media']], ['a', 'b'])

    def test_repeated_import_and_export_preserve_text(self):
        project = self.project()
        project['tracks'][0]['clips'].append(dict(id='c', agent='Bernini',
            prompt='<sV> @原片 <RV>@动作\r\n<FF>　@开场 <ef>  @结尾'))
        before = json.loads(json.dumps(project))
        result = project
        for _ in range(3):
            result = migrate(json.loads(json.dumps(result)))
            self.assertEqual([c['prompt'] for c in result['tracks'][0]['clips']],
                             [c['prompt'] for c in project['tracks'][0]['clips']])
            for key in ('prepend_prompt','append_prompt'):
                self.assertEqual(result['settings'][key],project['settings'][key])
        self.assertEqual(project,before)

    def test_explicit_blank_and_stale_fields(self):
        project = self.project()
        project['settings']['append_prompt'] = ''
        project['tracks'][0]['clips'][0]['ai_prompt'] = 'stale'
        project['tracks'][0]['clips'][0]['detailed_description'] = 'stale'
        result = migrate(project)
        self.assertEqual(result['settings']['append_prompt'],'')
        self.assertEqual(result['tracks'][0]['clips'][0]['prompt'],project['tracks'][0]['clips'][0]['prompt'])

    def test_legacy_fields_stay_in_clip(self):
        project = self.project()
        project['schema_version'] = 2
        project['tracks'][0]['clips'][0] = {'id':'a','ai_prompt':'动作\noverall_soundscape:\n雨声'}
        result = migrate(project)
        self.assertEqual(result['tracks'][0]['clips'][0]['prompt'],'动作\noverall_soundscape:\n雨声')
        self.assertEqual(result['settings']['append_prompt'],project['settings']['append_prompt'])


if __name__ == '__main__':
    unittest.main()
