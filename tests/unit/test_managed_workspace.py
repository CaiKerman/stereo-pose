import json
import os
import tempfile
import time
import unittest
from pathlib import Path

import cv2
import numpy as np

from stereo_pose.app.desktop import ellipsize, focus_peaking
from stereo_pose.config import load_config
from stereo_pose.filtering import JointSmoother
from stereo_pose.persistence.workspace import ArtifactWorkspace


class TestManagedWorkspace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.config = load_config()
        self.workspace = ArtifactWorkspace(self.config, self.base / "config.json")
        self.workspace.configure(self.config)

    def write(self, path, value=b"sample"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value)
        return path

    def test_default_artifacts_use_cache_and_archive_keeps_related_files(self):
        path = Path(self.config["stereo"]["calibration_dir"]) / "saved" / "trial.npz"
        self.write(path)
        observations = self.write(self.workspace.cache / "sessions" / "S1" / "observations.npz")
        original = {"observations_file": str(observations), "path": str(path)}
        path.with_suffix(".report.json").write_text(json.dumps(original))
        self.assertFalse(self.workspace.calibrations.exists())
        saved = self.workspace.save_calibration(path, "一米 / 普通针孔")
        self.assertTrue(saved.is_relative_to(self.workspace.calibrations))
        self.assertEqual(saved.read_bytes(), path.read_bytes())
        self.assertEqual((saved.parent / "棋盘观测.npz").read_bytes(), observations.read_bytes())
        report = json.loads((saved.parent / "标定报告.json").read_text())
        self.assertEqual(report["observations_file"], "棋盘观测.npz")
        self.assertIn("一米", saved.parent.name)
        another = self.workspace.save_calibration(path, "一米 / 普通针孔")
        self.assertNotEqual(saved, another)

    def test_legacy_import_only_runs_once_and_sources_remain_accessible(self):
        legacy = self.workspace.runtime / "calibrations" / "saved"
        original = self.write(legacy / "old.npz")
        self.write(legacy / "session_calibration" / "candidate.npz")
        rec = self.workspace.runtime / "recordings" / "session_1"
        self.write(rec / "joints.csv")
        self.write(rec / "session.json", b"{}")
        self.workspace.import_legacy()
        self.workspace.import_legacy()
        saved = list(self.workspace.saved_calibrations())
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0].read_bytes(), original.read_bytes())
        self.assertEqual(len(list((self.workspace.user / "录制").glob("*/测量坐标.csv"))), 1)

    def test_expiration_keeps_live_paths_user_data_and_old_outputs(self):
        time_old = time.time() - 9 * 86400
        root = self.workspace.cache / "sessions"
        keep = self.write(root / "current" / "active.npz")
        remove = self.write(root / "expired" / "data.npz")
        saved = self.write(self.workspace.calibrations / "用户命名" / "双目标定.npz")
        legacy = self.write(self.workspace.runtime / "sessions" / "old" / "data.npz")
        for item in (keep, remove, saved, legacy):
            os.utime(item, (time_old, time_old))
            os.utime(item.parent, (time_old, time_old))
        self.assertEqual(self.workspace.prune(7, [keep]), 1)
        self.assertFalse(remove.parent.exists())
        self.assertTrue(all(p.is_file() for p in (keep, saved, legacy)))

    def test_recording_is_recoverable_from_cache_until_explicitly_saved(self):
        directory = self.workspace.cache / "recordings"
        recording = directory / "session_test"
        self.write(recording / "joints.csv")
        self.write(recording / "session.json", b'{"status":"stopped"}')
        self.assertEqual(self.workspace.pending_recording(directory), recording)
        self.assertFalse((self.workspace.user / "录制").exists())
        saved = self.workspace.save_recording(recording, "仪表板")
        self.workspace.mark_recording_saved(recording)
        self.assertIsNone(self.workspace.pending_recording(directory))
        self.assertTrue((saved / "测量坐标.csv").is_file())
        self.assertTrue((saved / "录制信息.json").is_file())


class TestPreviewAndStaticReadout(unittest.TestCase):
    def test_peaking_marks_sharp_edges_on_a_separate_copy(self):
        pattern = np.zeros((96, 128, 3), dtype=np.uint8)
        pattern[30:60, 30:75] = 225
        blurred = cv2.GaussianBlur(pattern, (19, 19), 4)
        original = pattern.copy()
        peak_color = (0, 175, 255)
        peak_count = lambda image: np.all(focus_peaking(image) == peak_color, axis=2).sum()
        self.assertGreater(peak_count(pattern), peak_count(blurred))
        self.assertGreater(peak_count(pattern), 0)
        np.testing.assert_array_equal(pattern, original)

    def test_static_readout_uses_past_samples_and_resets_for_next_target(self):
        smoother = JointSmoother()
        self.assertTrue(smoother.toggle_static())
        stable = np.array([1000., 30., 20.])
        for i, offset in enumerate((1., -2., 0., 2., -1., 40.)):
            result = smoother.update("left_eye", stable + [offset, 0, 0], i / 10)
        self.assertAlmostEqual(result[0], 1000.5)
        moved = stable + [0, 200, 0]
        self.assertAlmostEqual(smoother.update("left_eye", moved, .6)[1], stable[1])
        np.testing.assert_array_equal(smoother.update("left_eye", moved, .7), moved)
        np.testing.assert_array_equal(smoother.update("left_eye", stable, 1.45), stable)
        self.assertFalse(smoother.toggle_static())

    def test_status_fits_width_without_wrapping(self):
        self.assertEqual(ellipsize("短消息", 5, len), "短消息")
        self.assertEqual(ellipsize("很长的状态提示", 4, len), "很长的…")
        self.assertEqual(ellipsize("状态", 0, len), "")
