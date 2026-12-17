import base64
import io
from pathlib import Path
import shutil
import tempfile
import unittest

from PIL import Image

from test_compose_frame_boundaries import run, scope
from test_subtitle_rgba import scope as subtitle_scope


def sheet():
    image = Image.new('RGBA', (40, 24), 'white')
    image.paste('red', (0, 12, 40, 24))
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode()


class KaraokeExportTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.overlay = dict(png=sheet(), tiles=[[0, 20, 10, 20], [20, 20, 30, 20]], sweep=True,
                            frames=[[0, 0, 0], [0, 10, 0], [1, 0, 0], [1, 20, 0]])

    def prepare(self):
        return subtitle_scope['_save_subtitle_overlays']({'lyric': self.overlay}, (64, 48), self.directory.name)

    def test_invalid_tiles_and_frames(self):
        self.overlay['frames'][0][1] = 21
        with self.assertRaises(ValueError):
            self.prepare()
        self.overlay['tiles'][1][0] = 200
        with self.assertRaises(ValueError):
            self.prepare()

    def compose(self, export_range=None):
        project = dict(settings=dict(width=64, height=48, fps=10), tracks=[dict(type='subtitle', clips=[
            dict(id='lyric', text='A B', start_ms=200, duration_ms=400),
        ])])
        output = str(Path(self.directory.name) / 'test.mp4')
        scope['compose_timeline_project'](project, output, subtitle_overlays=self.prepare(), export_range=export_range)
        pixels = run(['ffmpeg', '-v', 'error', '-i', output, '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1'])
        stride = 64 * 48 * 3
        return [Image.frombytes('RGB', (64, 48), pixels[i:i+stride]) for i in range(0, len(pixels), stride)]

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg required')
    def test_delayed_sweep_and_partial_export(self):
        frames = self.compose()
        self.assertEqual(len(frames), 6)
        for frame, expected in zip(frames, ['---', '---', 'www', 'rww', 'rrw', 'rrr']):
            for x, color in zip([14, 25, 43], expected):
                red, green, _ = frame.getpixel((x, 26))
                self.assertEqual('-' if red < 50 else 'w' if green > 180 else 'r', color)
        trimmed = self.compose({'start_frame': 4, 'end_frame': 6})
        self.assertEqual(len(trimmed), 2)
        self.assertLess(trimmed[0].getpixel((15, 26))[1], 50)
        self.assertGreater(trimmed[0].getpixel((45, 26))[1], 180)
        self.assertLess(trimmed[1].getpixel((45, 26))[1], 50)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg required')
    def test_bounce_moves_only_current_word(self):
        self.overlay.update(sweep=False, frames=[[-1, 0, 0], [0, 20, 8], [-1, 0, 0], [1, 20, 8]])
        frames = self.compose()
        self.assertGreater(frames[3].getpixel((15, 16))[0], 180)
        self.assertLess(frames[3].getpixel((45, 16))[0], 50)
        self.assertGreater(frames[4].getpixel((15, 26))[1], 180)
        self.assertGreater(frames[5].getpixel((45, 16))[0], 180)


if __name__ == '__main__':
    unittest.main()
