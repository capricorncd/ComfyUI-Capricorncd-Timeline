import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from test_compose_frame_boundaries import run, scope


spec = importlib.util.spec_from_file_location("clip_adjustments", Path(__file__).resolve().parents[1] / "backend/clip_adjustments.py")
grade = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grade)


class ClipAdjustmentTests(unittest.TestCase):
    def test_hsl_targets_only_selected_colors_and_preserves_grays(self):
        original = grade.adjustment_cube({})
        adjusted = grade.adjustment_cube({"red_hue": 100, "red_sat": -40, "red_light": 30})
        self.assertGreater(np.linalg.norm(adjusted[0, 0, 15] - original[0, 0, 15]), 0.3)
        np.testing.assert_allclose(adjusted[0, 16, 0], original[0, 16, 0])
        gray = np.arange(len(original))
        np.testing.assert_allclose(adjusted[gray, gray, gray], original[gray, gray, gray])
        self.assertFalse(grade.active_adjustments({"enabled": False, "brightness": 80}))
        self.assertFalse(grade.active_adjustments({"brightness": 0, "grain": -5}))

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg required")
    def test_export_applies_to_the_selected_clip_before_overlay(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(scope, {
            "active_adjustments": grade.active_adjustments, "adjustment_filters": grade.adjustment_filters,
        }):
            source = str(Path(directory) / "source.mkv")
            image = np.full((6, 32, 32, 3), [115, 80, 55], dtype=np.uint8)
            run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                 "-s", "32x32", "-r", "24", "-i", "pipe:0", "-c:v", "ffv1", source], input=image.tobytes())
            def track(scale):
                return {"type":"director","clips":[{"start_ms":0,"duration_ms":250,"muted":True,
                        "generated_videos":[{"file":source,"media_scale":scale}]}]}
            top, lower = track(50), track(100)
            lower["clips"][0]["color_adjustments"] = {
                "brightness":70,"temperature":20,"red_light":20,"grain":15,"sharpen":40,"vignette":10,
            }
            project = {"settings":{"width":32,"height":32,"fps":24},"tracks":[top, lower]}
            output = str(Path(directory) / "out.mp4")
            scope["compose_timeline_project"](project, output)
            frames = run(["ffmpeg","-v","error","-i",output,"-f","rawvideo","-pix_fmt","rgb24","pipe:1"])
            frames = np.frombuffer(frames,dtype=np.uint8).reshape(-1,32,32,3)
            self.assertEqual(len(frames), 6)
            self.assertTrue(np.all(frames[:, 3, 3, 1] > 115))
            np.testing.assert_allclose(frames[:, 16, 16, 1], 80, atol=5)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg required")
    def test_adjusted_media_image_keeps_transparent_pixels(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(scope, {
            "resolve_media_path": lambda file, location: file,
            "active_adjustments": grade.active_adjustments, "adjustment_filters": grade.adjustment_filters,
        }):
            source = str(Path(directory) / "overlay.png")
            image = np.full((32, 32, 4), [120, 80, 50, 0], dtype=np.uint8)
            image[8:24, 8:24, 3] = 255
            run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", "32x32",
                 "-i", "pipe:0", "-frames:v", "1", source], input=image.tobytes())
            project = {
                "settings": {"width": 32, "height": 32, "fps": 24},
                "media": [{"id": "overlay", "kind": "image", "file": source}],
                "tracks": [{"type": "media", "clips": [{
                    "start_ms": 0, "duration_ms": 250, "media_ids": ["overlay"],
                    "color_adjustments": {"brightness": 70, "grain": 10, "sharpen": 40},
                }]}],
            }
            output = str(Path(directory) / "out.mp4")
            scope["compose_timeline_project"](project, output)
            frame = run(["ffmpeg", "-v", "error", "-i", output, "-frames:v", "1",
                         "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"])
            pixels = np.frombuffer(frame, dtype=np.uint8).reshape(32, 32, 3)
            self.assertLess(pixels[3, 3].max(), 5)
            self.assertGreater(pixels[16, 16, 1], 120)


if __name__ == "__main__":
    unittest.main()
