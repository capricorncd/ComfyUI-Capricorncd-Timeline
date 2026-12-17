import copy
import json
import math
from pathlib import Path
import re
import secrets
import sys
from datetime import datetime
import tempfile
from types import SimpleNamespace
import unittest

import torch
from safetensors.torch import load_file, save_file

from test_h3_video_generator import load_definitions

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from comfy.nested_tensor import NestedTensor


class DraftStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.scope = load_definitions('cap_h3_drafts.py', dict(
            copy=copy, json=json, math=math, Path=Path, re=re, secrets=secrets, datetime=datetime,
            folder_paths=SimpleNamespace(get_output_directory=lambda: self.temp.name),
            NestedTensor=NestedTensor, save_file=save_file, load_file=load_file))
        self.row = dict(id='clip-1', seed=17, prompt='Original prompt', start_ms=0, end_ms=5000, output_video='out.mp4')
        self.data = dict(width=1376, height=768, fps=24, clips=[self.row])

    def test_roundtrip_preserves_av_dtype_masks_and_input_snapshot(self):
        video = torch.arange(24, dtype=torch.float16).reshape(1, 2, 3, 2, 2)
        audio = torch.ones(1, 4, 7, dtype=torch.float32)
        latent = dict(samples=NestedTensor([video, audio]), noise_mask=NestedTensor([torch.ones_like(video), torch.zeros_like(audio)]))
        manifest = self.scope['save_draft'](latent, self.data, 0, 608, 352, 124, 'Original prompt', 8)
        self.assertRegex(manifest['id'], r'^\d{8}(?:[01]\d|2[0-3])-[0-9a-f]{8}$')
        self.assertTrue((self.scope['draft_directory'](manifest['id']) / 'latent.safetensors').is_file())
        self.row.update(prompt='Changed', seed=999)
        self.scope['finish_draft'](manifest, 'preview.mp4')
        read = self.scope['read_draft'](manifest['id'])
        loaded = self.scope['load_draft_latent'](read)
        for original, restored in zip(latent['samples'].unbind(), loaded['samples'].unbind()):
            self.assertEqual(original.dtype, restored.dtype)
            self.assertTrue(torch.equal(original, restored))
        self.assertEqual(loaded['noise_mask'].unbind()[1].sum(), 0)
        restored, _ = self.scope['restore_draft'](self.data, manifest['id'])
        self.assertEqual(restored['clips'][0]['prompt'], 'Original prompt')
        self.assertEqual(restored['clips'][0]['seed'], 17)
        self.assertEqual(restored['clips'][0]['output_video'], 'out.mp4')
        self.data['fps'] = 30
        with self.assertRaisesRegex(ValueError, 'fps changed'):
            self.scope['restore_draft'](self.data, manifest['id'])

    def test_restore_accepts_one_ms_rounding_after_timeline_rebase(self):
        self.row.update(start_ms=4917, end_ms=9583)
        manifest = self.scope['save_draft']({'samples': torch.zeros(1, 2, 3)},
                                          self.data, 0, 608, 352, 124, 'candidate', 8)
        self.row.update(start_ms=45500, end_ms=50167)
        restored, _ = self.scope['restore_draft'](self.data, manifest['id'])
        self.assertEqual(restored['clips'][0]['end_ms'] - restored['clips'][0]['start_ms'], 4666)
        self.assertEqual(self.scope['read_draft'](manifest['id'])['data']['clips'][0]['end_ms'], 9583)
        for end_ms in (50168, 50208):
            self.row['end_ms'] = end_ms
            with self.subTest(end_ms=end_ms), self.assertRaisesRegex(ValueError, 'duration or project fps changed'):
                self.scope['restore_draft'](self.data, manifest['id'])

    def test_restore_rejects_one_ms_difference_that_changes_frame_count(self):
        self.row.update(start_ms=0, end_ms=20)
        manifest = self.scope['save_draft']({'samples': torch.zeros(1, 2, 3)},
                                          self.data, 0, 608, 352, 5, 'candidate', 8)
        self.row['end_ms'] = 21
        with self.assertRaisesRegex(ValueError, 'duration or project fps changed'):
            self.scope['restore_draft'](self.data, manifest['id'])

    def test_dated_id_retries_existing_directory(self):
        self.scope['datetime'] = SimpleNamespace(now=lambda: datetime(2026, 10, 28, 23))
        candidates = iter(('deadbeef', 'cafebabe'))
        self.scope['secrets'] = SimpleNamespace(token_hex=lambda count: next(candidates) if count == 4 else None)
        existing = self.scope['draft_directory']('2026102823-deadbeef')
        existing.mkdir(parents=True)
        manifest = self.scope['save_draft']({'samples': torch.zeros(1, 2, 3)},
                                            self.data, 0, 608, 352, 124, 'candidate', 8)
        self.assertEqual(manifest['id'], '2026102823-cafebabe')
        self.assertEqual(list(existing.iterdir()), [])
        self.assertEqual(self.scope['read_draft'](manifest['id'])['id'], manifest['id'])

    def test_restore_continuation_keeps_predecessor_video_from_snapshot(self):
        self.row.update(h3_timing=dict(context_frames=22, previous_source_clip_id='previous'))
        previous = dict(id='runtime-1', source_clip_id='previous', output_video='draft/previous.mp4')
        unrelated = dict(id='other', output_video='other.mp4')
        saved = {**self.data, 'clips': [previous, unrelated, self.row]}
        manifest = self.scope['save_draft']({'samples': torch.zeros(1, 2, 3)}, saved, 2, 608, 352, 158, 'continuation', 8)
        restored, _ = self.scope['restore_draft'](self.data, manifest['id'])
        self.assertEqual(len(restored['clips']), 1)
        self.assertEqual(restored['clips'][0]['previous_output_video'], 'draft/previous.mp4')
        self.assertEqual(restored['clips'][0]['h3_timing'], self.row['h3_timing'])
        self.assertNotIn('previous_output_video', self.row)

    def test_restore_single_clip_keeps_explicit_context_video(self):
        self.row.update(h3_timing=dict(context_frames=22, previous_source_clip_id='previous'),
                        previous_output_video='draft/previous.mp4')
        manifest = self.scope['save_draft']({'samples': torch.zeros(1, 2, 3)}, self.data, 0, 608, 352, 158, 'continuation', 8)
        restored, _ = self.scope['restore_draft'](self.data, manifest['id'])
        self.assertEqual(restored['clips'][0]['previous_output_video'], 'draft/previous.mp4')

    def test_unlinked_preview_stays_on_disk_but_cannot_supply_continuation(self):
        manifest = self.scope['save_draft']({'samples': torch.zeros(1, 2, 3)}, self.data, 0, 608, 352, 124, 'test', 8)
        self.scope['finish_draft'](manifest, 'preview.mp4')
        latest = self.scope['latest_draft_for_clip']
        self.assertEqual(latest('clip-1', self.row)['id'], manifest['id'])
        self.row['h3_draft_removed'] = [manifest['id']]
        self.assertIsNone(latest('clip-1', self.row))
        self.assertTrue((self.scope['draft_directory'](manifest['id']) / 'latent.safetensors').is_file())
        self.assertEqual(latest('clip-1', {})['id'], manifest['id'])

    def test_latest_preview_skips_disabled_missing_and_incompatible_versions(self):
        latent = {"samples": torch.zeros(1, 2, 3)}
        older = self.scope['save_draft'](latent, self.data, 0, 608, 352, 124, 'older', 8)
        newer = self.scope['save_draft'](latent, self.data, 0, 608, 352, 124, 'newer', 8)
        self.row['h3_drafts'] = [{'id': newer['id']}, {'id': older['id']}]
        self.assertEqual(self.scope['latest_draft'](self.data, self.row)[1]['id'], newer['id'])
        self.row['h3_drafts'][0]['enabled'] = False
        self.row['h3_drafts'].insert(0, {'id': 'f' * 32})
        self.assertEqual(self.scope['latest_draft'](self.data, self.row)[1]['id'], older['id'])
        self.data['fps'] = 30
        self.assertIsNone(self.scope['latest_draft'](self.data, self.row))

    def test_segments_preserve_parent_timing_and_match_latent_by_range(self):
        self.row.update(id='clip-1__kf1_2', source_clip_id='clip-1__kf1_2',
            keyframe_segment=dict(clip_id='clip-1', start_frame=120, end_frame=240, fps=24, interval=1, part=2, parts=2),
            h3_timing=dict(context_frames=22, context_carry_frames=3, raw_frames=141))
        manifest = self.scope['save_draft']({'samples': torch.zeros(1, 2, 3)}, self.data, 0, 608, 352, 141, 'segment', 8)
        version = self.scope['finish_draft'](manifest, 'preview.mp4')
        self.assertEqual(version['clip_id'], 'clip-1')
        self.assertEqual(version['keyframe_segment']['start_frame'], 120)
        self.assertEqual(version['keyframe_segment']['trim_frames'], 19)
        self.row['h3_drafts'] = [version]
        self.assertEqual(self.scope['latest_draft'](self.data, self.row)[1]['id'], version['id'])
        self.row['keyframe_segment'].update(start_frame=240, end_frame=360)
        self.assertIsNone(self.scope['latest_draft'](self.data, self.row))

    def test_bad_ids_and_missing_versions_fail_explicitly(self):
        for version in ('../outside', '/tmp/file', 'C:\\file', '', None,
                        '20261028-deadbeeff', '20261028-XYZ12345', '2026102824-deadbeef'):
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.scope['read_draft'](version)
        with self.assertRaisesRegex(ValueError, 'missing'):
            self.scope['read_draft']('a' * 32)


if __name__ == '__main__':
    unittest.main()
