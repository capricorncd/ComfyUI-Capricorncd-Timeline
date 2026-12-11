import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import av
import numpy as np
import torch


spec = importlib.util.spec_from_file_location("exposure", Path(__file__).resolve().parents[1] / "backend/h3_context_exposure.py")
exposure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exposure)


class ContextExposureTests(unittest.TestCase):
    def test_match_overlap_and_held_frames_until_cut(self):
        # A moving bright patch distinguishes an exposure change from replacing the pictures.
        images = torch.tensor([.35, .53, .50, .50, .50, .28, .30]).view(-1, 1, 1, 1).repeat(1, 32, 32, 3)
        images[1, :8] += .1
        original = images.clone()
        with patch.object(exposure, "_tail_luma", return_value=[.35, .34, .36]):
            self.assertEqual(exposure.match_context_exposure(images, "prev.mp4", 3, 24), 4)
        self.assertTrue(torch.allclose(images[:5].mean((1, 2, 3)), torch.tensor([.35, .34, .36, .36, .36])))
        self.assertTrue(torch.equal(original[5:], images[5:]))
        self.assertTrue(torch.allclose(images[1] / original[1], (images[1] / original[1])[0, 0]))

    def test_aligned_or_missing_reference_is_untouched(self):
        images = torch.full((8, 32, 32, 3), .4)
        for levels in (None, [.5, .4, .4]):
            with patch.object(exposure, "_tail_luma", return_value=levels):
                self.assertEqual(exposure.match_context_exposure(images, "prev.mp4", 3, 24), 0)
        self.assertTrue((images == .4).all())

    def test_interpolated_tail_uses_original_frame_positions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "previous.mkv")
            with av.open(path, "w") as container:
                stream = container.add_stream("ffv1", rate=48)
                stream.width = stream.height = 32
                stream.pix_fmt = "bgr0"
                for value in range(20):
                    frame = av.VideoFrame.from_ndarray(np.full((32, 32, 3), 10 * value, np.uint8), format="rgb24")
                    for packet in stream.encode(frame):
                        container.mux(packet)
                for packet in stream.encode():
                    container.mux(packet)
            np.testing.assert_allclose(np.array(exposure._tail_luma(path, 3, 24)) * 255, [140, 160, 180], atol=1)
            self.assertIsNone(exposure._tail_luma(path, 11, 24))
