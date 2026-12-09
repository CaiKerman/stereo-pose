import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from stereo_pose.app.runner import run
from stereo_pose.config import load_config


class TestLivePreview(unittest.TestCase):
    def test_capture_and_preview_continue_during_slow_inference(self):
        counted_preview = []
        captured = []
        inference_started = Event()
        rendered_while_inference_waited = Event()
        published = []
        image = np.zeros((24, 32, 3), dtype=np.uint8)
        window = Mock(realtime_preview=True, native=True, closed=False,
                      calibration_controls=False, preview_age_ms=1.)

        def render(packet, *, draw=True, transform=None):
            if draw and packet is not None and inference_started.is_set():
                if not counted_preview or counted_preview[-1] != packet.index:
                    counted_preview.append(packet.index)
                if len(counted_preview) >= 4:
                    rendered_while_inference_waited.set()

        window.pump_preview.side_effect = render
        window.show.return_value = ord("q")

        def pair(left, right, *, alternate_order, frame_index):
            time.sleep(.004)
            captured.append(frame_index)
            return True, image.copy(), image.copy(), {"host_midpoint_perf_ns": time.perf_counter_ns()}

        def infer(left, right):
            inference_started.set()
            self.assertTrue(rendered_while_inference_waited.wait(3), "preview waited for inference")
            return Mock(), Mock()

        estimator = Mock()
        estimator.infer_pair.side_effect = infer
        estimator.best_person.return_value = None, None, None, 0
        publisher = Mock()
        publisher.publish.side_effect = published.append
        camera = Mock()
        camera.get.return_value = 0
        with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
            cfg = load_config()
            cfg["cleanup"]["enabled"] = False
            args = SimpleNamespace(config=Path(temp) / "config.json", left_cam=None, right_cam=None,
                                   model=None, device=None, ui="tk")
            for name, value in (("create_display", window), ("open_camera", camera),
                                ("PoseEstimator", estimator), ("build_publisher", publisher),
                                ("resolve_device", "cpu")):
                stack.enter_context(patch(f"stereo_pose.app.runner.{name}", return_value=value))
            stack.enter_context(patch("stereo_pose.app.runner.read_stereo_pair", side_effect=pair))
            run(args, cfg)

        self.assertGreaterEqual(len(captured), 4)
        self.assertEqual(counted_preview, sorted(set(counted_preview)))
        self.assertEqual(len(published), 1)
        self.assertLess(published[0]["frame_index"], counted_preview[-1])
        self.assertIn("采集", window.show.call_args.kwargs["view"]["summary"])
        camera.release.assert_called()
