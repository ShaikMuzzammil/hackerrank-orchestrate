"""Regression coverage for portable video sampling and missing-frame safety."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent import vision
from tests.helpers import DATASET, REQUIRES_DATASET


class TestMissingVideoFrames(unittest.TestCase):
    @patch("agent.vision._ffmpeg_executable", return_value=None)
    def test_missing_frames_leave_visual_compliance_unverified(self, _mock_executable):
        class NoCallLLM:
            work_dir = tempfile.gettempdir()

            def chat(self, *_args, **_kwargs):
                raise AssertionError("A text-only call must not substitute for missing video frames")

        result = vision.inspect_creative(
            NoCallLLM(), "unavailable-video.mp4", "Check the visible placement requirement.",
            window=(0, 1000),
        )
        self.assertIsNone(result["answer"]["compliant"])
        self.assertEqual(result["frames"], [])
        self.assertIn("could not be checked", result["answer"]["evidence"])


@REQUIRES_DATASET
class TestPackagedFfmpegOnRealVideos(unittest.TestCase):
    def test_extracts_frames_from_supplied_video_creatives(self):
        videos = (
            "media/lovable/tools-that-fit-15s-2671352843267916.mp4",
            "media/att/bring-your-phone-video-1001434886017838.mp4",
            "media/amazon/grocery-feeding-a-household-1075967455322605.mp4",
        )
        for relative in videos:
            video = DATASET / relative
            with self.subTest(video=video.name), tempfile.TemporaryDirectory() as work:
                self.assertTrue(video.is_file(), f"missing supplied video: {video}")
                self.assertGreater(vision._duration(str(video)), 3.2)
                frames = vision.extract_frames(str(video), (0.65, 2.16), work)
                self.assertEqual(len(frames), 2)
                self.assertTrue(all(Path(frame).is_file() and Path(frame).stat().st_size > 0 for frame in frames))


if __name__ == "__main__":
    unittest.main()
