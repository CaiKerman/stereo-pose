"""Camera open-parameter (FOURCC / buffer) tests."""

import unittest
from unittest.mock import Mock

import numpy as np

from stereo_pose.calibration.camera_settings import compare_camera_modes
from stereo_pose.capture.camera import _fourcc_code, read_side_by_side_pair, split_side_by_side


class TestFourcc(unittest.TestCase):
    def test_valid_fourcc_returns_int(self):
        self.assertIsInstance(_fourcc_code("MJPG"), int)
        self.assertIsInstance(_fourcc_code("YUYV"), int)

    def test_none_returns_none(self):
        self.assertIsNone(_fourcc_code(None))

    def test_invalid_length_raises(self):
        with self.assertRaises(ValueError):
            _fourcc_code("MJ")
        with self.assertRaises(ValueError):
            _fourcc_code("TOOLONG")

    def test_non_ascii_raises(self):
        with self.assertRaises(ValueError):
            _fourcc_code("MJ\u00a7G")


class TestSideBySideCapture(unittest.TestCase):
    def test_one_read_routes_the_two_eyes_and_reports_source_dimensions(self):
        combined = np.arange(24, dtype=np.uint8).reshape(2, 4, 3)
        camera = Mock()
        camera.read.return_value = True, combined

        ok, left, right, timing = read_side_by_side_pair(camera, swap=True)

        self.assertTrue(ok)
        camera.read.assert_called_once_with()
        camera.grab.assert_not_called()
        np.testing.assert_array_equal(left, combined[:, 2:])
        np.testing.assert_array_equal(right, combined[:, :2])
        self.assertEqual(timing["stream_size"], (4, 2))
        self.assertIsNone(timing["host_grab_skew_ms"])

    def test_odd_frame_width_omits_the_seam_and_keeps_native_pixels(self):
        frame = np.arange(10, dtype=np.uint8).reshape(2, 5)
        left, right = split_side_by_side(frame)
        np.testing.assert_array_equal(left, frame[:, :2])
        np.testing.assert_array_equal(right, frame[:, 3:])
        self.assertEqual(left.shape, right.shape)

    def test_failed_read_cannot_deliver_a_partial_eye_pair(self):
        camera = Mock()
        camera.read.return_value = False, None
        ok, left, right, _ = read_side_by_side_pair(camera)
        self.assertEqual((ok, left, right), (False, None, None))
        camera.read.assert_called_once_with()

    def test_calibration_compares_half_order_and_actual_packed_size(self):
        saved = {"modes": {"side_by_side": {"stream_size": [2560, 720], "swap": False}}}
        swapped = {"side_by_side": {"stream_size": [2560, 720], "swap": True}}
        resized = {"side_by_side": {"stream_size": [1280, 720], "swap": False}}

        self.assertEqual(compare_camera_modes(saved, saved["modes"]), ([], []))
        self.assertTrue(any("左右画面顺序" in reason for reason in compare_camera_modes(saved, swapped)[1]))
        self.assertTrue(any("拼接分辨率" in reason for reason in compare_camera_modes(saved, resized)[1]))


if __name__ == "__main__":
    unittest.main()
