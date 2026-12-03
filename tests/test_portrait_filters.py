import json
import os
import struct
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_compose_frame_boundaries import portrait, scope, run


class PortraitFilterTests(unittest.TestCase):
    def test_standalone_filters_change_edge_detail_with_strength(self):
        with tempfile.TemporaryDirectory() as directory:
            source = str(Path(directory) / "edge.mkv")
            width = height = 128
            line = bytes([96])*(width//2) + bytes([160])*(width//2)
            run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "128x128",
                 "-r", "24", "-i", "pipe:0", "-c:v", "ffv1", source], input=line*height*24)
            picture = dict(type="director", clips=[dict(start_ms=0, duration_ms=1000, muted=True,
                           generated_videos=[dict(file=source)])])
            for preset in ("blur", "sharpen"):
                clips = [dict(start_ms=i*250, duration_ms=250, filter_strength=strength, filter_preset=preset)
                         for i, strength in enumerate((0, 0.4, 1))]
                project = dict(settings=dict(width=width, height=height, fps=24),
                               tracks=[dict(type="filter", clips=clips), picture])
                output = str(Path(directory) / (preset + ".mp4"))
                with patch.dict(scope, {"write_lut": lambda *_: self.fail("Spatial filter requested a color LUT")}):
                    scope["compose_timeline_project"](project, output)
                frames = run(["ffmpeg", "-v", "error", "-i", output, "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"])
                edge = [frames[(i*height + height//2)*width + width//2] for i in (2, 8, 14, 22)]
                self.assertAlmostEqual(edge[0], edge[3], delta=2)
                compare = self.assertGreater if preset == "blur" else self.assertLess
                compare(edge[0], edge[1])
                compare(edge[1], edge[2])

    def test_existing_filter_cache_upgrades_with_old_project_references(self):
        previous = "xx-123-" + "a"*32
        current = portrait.normalize_preset(previous)
        with tempfile.TemporaryDirectory() as directory, patch.object(portrait, 'FILTER_DIR', Path(directory)):
            old = Path(directory) / "previous"
            old.mkdir()
            spatial = {"sharpen": 1.35, "reference_side": 1000}
            (old / "index.json").write_text(json.dumps([{"id": previous, "spatial": spatial}]))
            (old / (previous + ".rgb")).write_bytes(struct.pack("<24f", *([0.5]*24)))
            (old / (previous + ".webp")).write_bytes(b"thumbnail")
            rows = portrait.collect_filters([{"type":"filter", "clips":[{"filter_preset":previous, "duration_ms":1000}]}], 24)
            self.assertEqual(rows[0]["preset"], current)
            self.assertEqual(rows[0]["spatial"], spatial)
            self.assertTrue((Path(directory) / "local" / (current + ".webp")).is_file())
            cube = Path(portrait.write_lut(previous, 1))
            try:
                self.assertIn("0.5000000 0.5000000 0.5000000", cube.read_text())
            finally:
                cube.unlink()

    def test_only_layers_below_filter_change_color(self):
        with tempfile.TemporaryDirectory(prefix='cap_filter_stack_') as directory:
            folder = Path(directory)
            source = str(folder / 'skin.mkv')
            caption_png = str(folder / 'caption.png')
            color = bytes([190, 135, 105])
            for size, path in [(32, source), (8, caption_png)]:
                run(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                     '-s', f'{size}x{size}', '-r', '24', '-i', 'pipe:0',
                     *(['-c:v', 'ffv1'] if size == 32 else ['-frames:v', '1']), path],
                    input=color * (size * size * (6 if size == 32 else 1)))
            def video(scale):
                return dict(type='director', clips=[dict(start_ms=0, duration_ms=250, muted=True,
                            generated_videos=[dict(file=source, media_scale=scale)])])
            upper, lower = video(50), video(100)
            caption = dict(type='subtitle', clips=[dict(id='cap', text='caption', start_ms=0, duration_ms=250)])
            effect = dict(type='filter', clips=[dict(start_ms=0, duration_ms=250, filter_preset='fair', filter_strength=1)])
            for stack, graded in [
                ([caption, upper, effect, lower], [False, False, True]),
                ([upper, effect, caption, lower], [True, False, True]),
                ([effect, caption, upper, lower], [True, True, True]),
                ([caption, upper, lower, effect], [False, False, False]),
            ]:
                with self.subTest(graded=graded):
                    output = str(folder / 'out.mp4')
                    scope['compose_timeline_project'](dict(settings=dict(width=32,height=32,fps=24),tracks=stack),
                                                      output, subtitle_overlays={'cap': (caption_png, 0, 0)})
                    frame = run(['ffmpeg', '-v', 'error', '-i', output, '-frames:v', '1',
                                 '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1'])
                    for (x, y), expected in zip([(3,3), (16,16), (28,28)], graded):
                        blue = frame[(y * 32 + x) * 3 + 2]
                        self.assertEqual(blue > 115, expected, (x, y, blue))

    def test_export_time_range_strength_and_color(self):
        with tempfile.TemporaryDirectory(prefix='cap_filter_test_') as directory:
            source = str(Path(directory) / 'skin.mkv')
            pixels = bytes([190, 135, 105]) * (32 * 32 * 48)
            run(['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                 '-s', '32x32', '-r', '24', '-i', 'pipe:0', '-c:v', 'ffv1', source], input=pixels)
            project = dict(settings=dict(width=32, height=32, fps=24), tracks=[
                dict(type='filter', clips=[dict(start_ms=500, duration_ms=1000, filter_preset='fair', filter_strength=0.7)]),
                dict(type='director', clips=[dict(start_ms=0, duration_ms=2000, muted=True, generated_videos=[dict(file=source)])])])
            output = str(Path(directory) / 'out.mp4')
            scope['compose_timeline_project'](project, output)
            frames = run(['ffmpeg', '-v', 'error', '-i', output, '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1'])
            color = lambda frame: list(frames[frame*32*32*3:frame*32*32*3+3])
            before, filtered, after = color(11), color(12), color(36)
            self.assertGreater(filtered[1], before[1]+8)
            self.assertGreater(filtered[2], before[2]+12)
            for a,b in zip(before,after): self.assertLessEqual(abs(a-b),3)
            self.assertEqual(color(35), filtered)
            project['tracks'][0]['visible']=False
            self.assertEqual(scope['_collect_plan'](project)['filter_segs'], [])

    def test_lut_strength_zero_identity_and_cleanup(self):
        path=portrait.write_lut('fair', 0)
        try:
            rows=Path(path).read_text().splitlines()[3:]
            self.assertEqual(rows[0], '0.0000000 0.0000000 0.0000000')
            self.assertEqual(rows[-1], '1.0000000 1.0000000 1.0000000')
        finally:
            os.unlink(path)
        with self.assertRaises(ValueError):portrait.write_lut('../invalid',1)

    def test_imported_rgb_lut_strength_and_missing_asset(self):
        preset = 'local-123-' + 'a' * 32
        with tempfile.TemporaryDirectory() as directory, patch.object(portrait, 'FILTER_DIR', Path(directory)):
            folder = Path(directory) / 'local'
            folder.mkdir()
            with self.assertRaisesRegex(ValueError, 'Missing imported'):
                portrait.write_lut(preset, 1)
            path = folder / (preset + '.rgb')
            path.write_bytes(b''.join(struct.pack('<3f', b, g, r)
                                      for b in range(2) for g in range(2) for r in range(2)))
            cube = Path(portrait.write_lut(preset, 0.75))
            try:
                self.assertEqual(cube.read_text().splitlines()[4], '0.2500000 0.0000000 0.7500000')
            finally:
                cube.unlink()


if __name__ == '__main__':unittest.main()
