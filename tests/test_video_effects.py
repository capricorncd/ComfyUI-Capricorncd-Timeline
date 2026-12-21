import importlib.util
import io
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from test_compose_frame_boundaries import run, scope, source


spec = importlib.util.spec_from_file_location("video_effects", source.parent / "video_effects.py")
effects = importlib.util.module_from_spec(spec)
spec.loader.exec_module(effects)


def difference(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
class VideoEffectTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = str(Path(directory.name) / "output.mp4")
        path = str(Path(directory.name) / "picture.mkv")
        # Static color chart, with odd half-dimensions to exercise mirror seams.
        run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=178x106:rate=24:d=0.04",
             "-vf", "loop=loop=47:size=1:start=0", "-c:v", "ffv1", path])
        self.picture = dict(type="director", clips=[dict(start_ms=0, duration_ms=2000, muted=True,
                            generated_videos=[dict(file=path)])])

    def render(self, tracks):
        project = dict(settings=dict(width=178, height=106, fps=24), tracks=tracks)
        with patch.dict(scope, video_effect_filter=effects.video_effect_filter):
            scope["compose_timeline_project"](project, self.output)
        data = run(["ffmpeg", "-v", "error", "-i", self.output, "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"])
        size = 178 * 106 * 3
        self.assertEqual(len(data), size * 48)
        return [data[i:i + size] for i in range(0, len(data), size)]

    def test_catalog_and_boundaries(self):
        for group in ("push pull breath beat", "shake sway rise orbit", "snow rain petals bokeh",
                      "sunset neon mist vignette", "mono negative mosaic scan", "mirror-x mirror-y mirror-xy quad",
                      "cinema matte finder film", "bloom silk flare streak", "rgb tear blocks vhs",
                      "grain scratches leak sepia", "flash dip zoom-echo double",
                      "bokeh-heart bokeh-star bokeh-hex bokeh-round"):
            with self.subTest(group=group):
                clips = [dict(start_ms=250 + i * 375, duration_ms=375, filter_strength=.8, filter_preset="fx-" + preset)
                         for i, preset in enumerate(group.split())]
                frames = self.render([dict(type="filter", clips=clips), self.picture])
                self.assertLess(difference(frames[5], frames[42]), 2)
                for i, clip in enumerate(clips):
                    offset = 6 + i * 9
                    change = max(difference(frames[0], frames[offset + j]) for j in (0, 4, 7))
                    self.assertGreater(change, 1, clip["filter_preset"])

    def test_focus_reaches_both_endpoints_and_reverses(self):
        clips = [dict(start_ms=start, duration_ms=duration, filter_strength=1, filter_preset=preset)
                 for start, duration, preset in [(250, 375, "fx-focus-in"), (750, 375, "fx-focus-out"),
                                                 (1250, 42, "fx-focus-in")]]
        frames = self.render([dict(type="filter", clips=clips), self.picture])
        change = [difference(frames[0], frame) for frame in frames]
        for i in (5, 14, 18, 27, 29, 31):
            self.assertLess(change[i], 2)
        self.assertGreater(change[6], 15)
        self.assertGreater(change[30], 15)
        self.assertLess(change[14] + 5, change[10])
        self.assertLess(change[10] + 5, change[6])
        for i in range(9):
            self.assertLess(difference(frames[6+i], frames[26-i]), 3)

    def test_aperture_spreads_the_source_light_with_correct_orientation(self):
        # Sample a heart lobe, lower star point and the curved edge of the circle.
        for shape, expected in (("heart", [True, False, False]), ("star", [False, True, False]),
                                ("hex", [True, True, False]), ("round", [True, True, True])):
            effect = dict(preset="fx-bokeh-" + shape, strength=.8, start=0, end=1)
            chain, mask = effects.video_effect_filter(effect, 192, 192, 24, "1", 0, 1)
            png = io.BytesIO()
            mask.save(png, "PNG")
            frame = run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                         "color=black:size=192x192,format=rgb24,drawbox=x=65:y=83:w=1:h=1:c=red:t=fill",
                         "-i", "pipe:0", "-filter_complex", chain, "-frames:v", "1",
                         "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"], input=png.getvalue())
            samples = [3 * ((83+y)*192 + 65+x) for x, y in [(-6, -8), (-6, 8), (9, 6)]]
            self.assertEqual([frame[i] > 100 for i in samples], expected, shape)
            self.assertFalse(any(frame[1::3]) or any(frame[2::3]), shape)
            self.assertEqual(frame[:192*3], bytes(192*3))

    def test_stacked_animation_restarts_and_lower_track_has_no_effect(self):
        def track(preset):
            return dict(type="filter", clips=[dict(start_ms=start, duration_ms=500, filter_strength=1,
                        filter_preset=preset) for start in (250, 1250)])

        frames = self.render([track("fx-push"), track("fx-snow"), self.picture, track("fx-negative")])
        self.assertLess(difference(frames[5], frames[18]), 2)
        self.assertLess(difference(frames[6], frames[30]), 3)
        self.assertGreater(difference(frames[6], frames[17]), 10)
        self.assertLess(difference(frames[6], frames[5]), 10)

    def test_single_frame_and_odd_length_flashes_have_a_full_peak(self):
        for preset, peak in (("fx-flash", 255), ("fx-dip", 0)):
            clips = [dict(start_ms=250, duration_ms=42, filter_strength=1, filter_preset=preset),
                     dict(start_ms=750, duration_ms=208, filter_strength=1, filter_preset=preset)]
            frames = self.render([dict(type="filter", clips=clips), self.picture])
            for i in (6, 20):
                self.assertAlmostEqual(sum(frames[i]) / len(frames[i]), peak, delta=2)
            for i in (5, 7, 17, 23):
                self.assertLess(difference(frames[i], frames[0]), 2)

    def test_glitch_and_grain_follow_clip_time_after_a_cut(self):
        tracks = [dict(type="filter", clips=[dict(start_ms=start, duration_ms=750, filter_strength=.8,
                       filter_preset=preset) for start in (0, 1000)]) for preset in ("fx-grain", "fx-blocks")]
        frames = self.render([*tracks, self.picture])
        self.assertGreater(difference(frames[4], frames[10]), 8)
        self.assertLess(difference(frames[4], frames[28]), 4)

    def test_vignette_uses_the_frame_corner_as_full_radius(self):
        mask = effects._light("fx-vignette", 320, 180, .7).getchannel("A")
        self.assertEqual(mask.getpixel((160, 90)), 0)
        self.assertAlmostEqual(mask.getpixel((0, 0)), 255 * .7, delta=3)

    def test_unknown_effect_is_not_interpreted_as_filter_code(self):
        effect = dict(preset="fx-invalid,negate", start=0, end=2, strength=1)
        with self.assertRaisesRegex(ValueError, "Unknown video effect"):
            effects.video_effect_filter(effect, 32, 32, 24, "1", 0, 1)
