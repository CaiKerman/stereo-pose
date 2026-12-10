"""One Euro filter behavior and reset tests."""

import unittest

import numpy as np

from stereo_pose.filtering import JointSmoother, OneEuroVectorFilter


def test_window_median_expires_by_capture_time_and_resets_after_a_gap():
    smoother = JointSmoother(window_s=.5, reset_after_s=.6)
    for time_s, sample, expected in (
        (0., 0., 0.), (.1, 2., 1.), (.3, 100., 2.), (.51, 4., 4.), (1.2, 7., 7.)
    ):
        np.testing.assert_allclose(smoother.update('nose', [sample] * 3, time_s), [expected] * 3)
    assert smoother.describe()['mode'] == 'window_median'
    assert smoother.describe()['window_s'] == .5
    np.testing.assert_allclose(smoother.update('left_eye', [80.] * 3, 1.2), [80.] * 3)
    smoother.set_enabled(False)
    np.testing.assert_allclose(smoother.update('nose', [11.] * 3, 1.25), [11.] * 3)
    assert 'mode' not in smoother.describe()


class TestOneEuroVectorFilter(unittest.TestCase):
    def test_first_update_passthrough(self):
        f = OneEuroVectorFilter(min_cutoff=1.2, beta=0.015, d_cutoff=1.0)
        out = f.update(np.array([10.0, 20.0, 30.0]), 0.0)
        np.testing.assert_allclose(out, [10.0, 20.0, 30.0])

    def test_smoothing_pulls_toward_input(self):
        f = OneEuroVectorFilter(min_cutoff=1.2, beta=0.015, d_cutoff=1.0)
        f.update(np.array([0.0, 0.0, 0.0]), 0.0)
        out = f.update(np.array([100.0, 0.0, 0.0]), 0.1)
        # Output is strictly between previous and current (low-pass behavior).
        self.assertTrue(0.0 < out[0] < 100.0)
        np.testing.assert_allclose(out[1:], [0.0, 0.0])

    def test_reset_restores_passthrough(self):
        f = OneEuroVectorFilter(min_cutoff=1.2, beta=0.015, d_cutoff=1.0)
        f.update(np.array([0.0, 0.0, 0.0]), 0.0)
        f.update(np.array([100.0, 0.0, 0.0]), 0.1)
        f.reset()
        out = f.update(np.array([50.0, 60.0, 70.0]), 0.2)
        np.testing.assert_allclose(out, [50.0, 60.0, 70.0])

    def test_disabled_returns_raw(self):
        s = JointSmoother(enabled=False)
        out = s.update("left_wrist", np.array([1.0, 2.0, 3.0]), 0.0)
        np.testing.assert_allclose(out, [1.0, 2.0, 3.0])


class TestJointSmoother(unittest.TestCase):
    def test_gap_reset_reinitializes_filter(self):
        s = JointSmoother(enabled=True, reset_after_s=0.6)
        s.update("j", np.array([0.0, 0.0, 0.0]), 0.0)
        s.update("j", np.array([100.0, 0.0, 0.0]), 0.1)
        # After a long gap, the filter resets and next update passes through.
        out = s.update("j", np.array([30.0, 40.0, 50.0]), 5.0)
        np.testing.assert_allclose(out, [30.0, 40.0, 50.0])

    def test_per_joint_independence(self):
        s = JointSmoother(enabled=True)
        a = s.update("a", np.array([0.0, 0.0, 0.0]), 0.0)
        b = s.update("b", np.array([10.0, 10.0, 10.0]), 0.0)
        np.testing.assert_allclose(a, [0.0, 0.0, 0.0])
        np.testing.assert_allclose(b, [10.0, 10.0, 10.0])


if __name__ == "__main__":
    unittest.main()
