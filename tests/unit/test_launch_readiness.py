"""Download/update startup regressions with synthetic assets and no hardware."""
import importlib.util
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from stereo_pose.calibration.package import activate_calibration, file_sha256, read_bundle, restore_moved_calibration
from stereo_pose.capture.selection import save_camera_choice
from stereo_pose.config import load_config
from tests.unit.test_world_alignment import synthetic_calibration


class TestLauncherReadiness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / '新分支 with spaces'
        self.root.mkdir()
        self.config = self.root / 'config.json'
        self.model = self.root / 'weights' / 'my_pose.pt'
        self.model.parent.mkdir()
        self.model.write_bytes(b'synthetic local weights - never loaded')
        self.config.write_text(json.dumps({'pose': {'model': 'weights/my_pose.pt'},
            'camera': {'selection': {'startup_pick': False}}, 'owner_note': '保留'}))
        spec = importlib.util.spec_from_file_location('readiness_run_me',
            Path(__file__).parents[2] / 'RUN_ME.py')
        self.launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.launcher)

    def launch(self):
        cwd = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)
        with patch.object(self.launcher, 'ROOT', self.root), \
             patch('stereo_pose.app.runner.launch_application') as application:
            self.launcher.main()
        application.assert_called_once()
        return application.call_args

    def test_configured_model_in_chinese_path_starts_without_default_weights(self):
        args, kwargs = self.launch()
        self.assertEqual(args[1]['pose']['model'], 'weights/my_pose.pt')
        self.assertFalse(kwargs['pick_cameras'])
        self.assertFalse((self.root / 'yolo11n-pose.pt').exists())

    def test_windowed_launcher_redirects_streams_and_never_waits_for_input(self):
        import builtins
        import sys

        cwd = Path.cwd()
        self.addCleanup(os.chdir, cwd)
        with patch.object(self.launcher, 'ROOT', self.root), patch.object(sys, 'stdout', None), \
             patch.object(sys, 'stderr', None), patch.object(builtins, 'input') as read_input, \
             patch.object(self.launcher, 'main') as main, patch.object(sys, 'argv', ['RUN_ME.pyw']):
            self.assertEqual(self.launcher.launch(windowed=True), 0)
            sys.stdout.close()
        main.assert_called_once_with(quiet=True)
        read_input.assert_not_called()
        self.assertIn('[setup]', (self.root / 'runtime/cache/logs/desktop.log').read_text())

    def test_moved_exact_selected_archive_is_recovered_before_tracking(self):
        old = self.root / 'removed parent' / 'selected.npz'
        old.parent.mkdir()
        synthetic_calibration(old)
        copied = self.root / 'runtime' / 'calibrations' / 'saved' / old.name
        copied.parent.mkdir(parents=True)
        copied.write_bytes(old.read_bytes())
        activate_calibration(self.config, old)
        digest = file_sha256(old)
        old.unlink()
        self.launch()
        cfg = load_config(self.config)
        self.assertEqual(Path(cfg['stereo']['explicit_file']).resolve(), copied.resolve())
        self.assertEqual(cfg['stereo']['active_sha256'], digest)
        self.assertEqual(cfg['owner_note'], '保留')

    def test_moved_selection_never_substitutes_same_name_different_geometry(self):
        old = self.root / 'removed parent' / 'selected.npz'
        old.parent.mkdir()
        synthetic_calibration(old)
        activate_calibration(self.config, old)
        copied = self.root / 'runtime' / 'calibrations' / 'saved' / old.name
        copied.parent.mkdir(parents=True)
        b = read_bundle(old); b['P2'][0, 3] *= 2
        import numpy as np
        np.savez(copied, **b)
        old.unlink()
        before = self.config.read_bytes()
        # Recovery must not substitute a different archive or block the UI.
        self.launch()
        self.assertEqual(self.config.read_bytes(), before)

    def test_BOM_config_survives_load_camera_choice_and_world_activation(self):
        self.config.write_text(self.config.read_text(), encoding='utf-8-sig')
        self.assertEqual(load_config(self.config)['owner_note'], '保留')
        save_camera_choice(self.config, 2, 1)
        synthetic_calibration(self.root / 'stereo.npz')
        # Activation also needs to accept a BOM, before converting to plain UTF8.
        self.config.write_text(self.config.read_text(), encoding='utf-8-sig')
        activate_calibration(self.config, self.root / 'stereo.npz')
        cfg = load_config(self.config)
        self.assertEqual(cfg['owner_note'], '保留')
        self.assertEqual(cfg['camera']['left'], 2)

    def test_matching_relocated_old_auto_archive_is_protected_from_cleanup(self):
        from stereo_pose.persistence import cleanup_project
        auto=self.root/'runtime'/'calibrations'/'auto';auto.mkdir(parents=True)
        selected=synthetic_calibration(auto/'stereo_selected.npz')
        newer=synthetic_calibration(auto/'stereo_newer.npz')
        os.utime(selected,(1,1));os.utime(newer,(2,2))
        cfg=load_config(self.config)
        data=json.loads(self.config.read_text())
        data['stereo']={'load':'explicit','explicit_file':str(self.root/'removed'/'stereo_selected.npz'),
                        'active_sha256':file_sha256(selected)}
        self.config.write_text(json.dumps(data))
        cfg=load_config(self.config)
        restore_moved_calibration(self.config,cfg)
        cleanup_project(auto.parent,self.root/'runtime'/'sessions',runtime_root=self.root/'runtime',
                        keep_latest=1,protected_files=[cfg['stereo']['explicit_file']])
        self.assertTrue(selected.exists());self.assertTrue(newer.exists())

    def test_existing_changed_selected_archive_is_not_replaced_by_matching_copy(self):
        selected=synthetic_calibration(self.root/'selected.npz')
        copied=self.root/'runtime'/'calibrations'/'saved'/'copy.npz'
        copied.parent.mkdir(parents=True);copied.write_bytes(selected.read_bytes())
        activate_calibration(self.config,selected)
        selected.write_bytes(b'changed file')
        before=self.config.read_bytes()
        with patch('stereo_pose.calibration.package.file_sha256', side_effect=AssertionError('unexpected digest')):
            self.assertEqual(restore_moved_calibration(self.config,load_config(self.config)), selected)
        self.assertEqual(self.config.read_bytes(),before)

    def test_missing_selection_without_hash_is_not_guessed_from_filename(self):
        copied=synthetic_calibration(self.root/'selected.npz')
        data=json.loads(self.config.read_text())
        data['stereo']={'load':'explicit','explicit_file':str(self.root/'removed'/copied.name)}
        self.config.write_text(json.dumps(data))
        before=self.config.read_bytes()
        with self.assertRaisesRegex(FileNotFoundError,'no recorded SHA'):
            restore_moved_calibration(self.config,load_config(self.config))
        self.assertEqual(self.config.read_bytes(),before)


class TestStartupResourceRecovery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cfg = load_config(None)
        self.cfg['cleanup']['enabled'] = False
        self.cfg['stereo']['calibration_dir'] = str(self.root / 'cal')
        from types import SimpleNamespace
        self.args = SimpleNamespace(left_cam=None, right_cam=None, device=None,
            model=None, config=str(self.root / 'config.json'))

    def test_second_camera_failure_releases_first_camera(self):
        from stereo_pose.app.runner import run
        first = Mock()
        with patch('stereo_pose.app.runner.resolve_device', return_value='cpu'), \
             patch('stereo_pose.app.runner.open_camera', side_effect=[first, RuntimeError('right failed')]), \
             patch('cv2.destroyAllWindows'):
            with self.assertRaisesRegex(RuntimeError, 'right failed'):
                run(self.args, self.cfg)
        first.release.assert_called_once()

    def test_confirm_retry_and_change_camera_reuse_one_desktop(self):
        from stereo_pose.app.runner import CameraInputError, launch_application
        from stereo_pose.capture.selection import CameraChoice

        self.args.ui = 'tk'
        window = Mock(native=True, closed=False)
        window.choose_cameras.side_effect = [
            CameraChoice(0, 1), CameraChoice(6, 6, mode='side_by_side', swap=True), CameraChoice(2, 3),
        ]
        received = []

        def run(args, cfg, *, display):
            self.assertIs(display, window)
            camera = cfg['camera']
            received.append((camera['mode'], camera['left'], camera['side_by_side']['index']))
            if len(received) == 1:
                raise CameraInputError('相机已拔出')
            if len(received) == 2:
                return 'select_cameras'

        with patch('stereo_pose.app.runner.create_display', return_value=window) as create, \
             patch('stereo_pose.app.runner.run', side_effect=run):
            launch_application(self.args, self.cfg, pick_cameras=True)
        create.assert_called_once_with('tk')
        window.close.assert_called_once()
        self.assertEqual(window.show_starting.call_count, 3)
        self.assertEqual(window.choose_cameras.call_args_list[1].args[1], '相机已拔出')
        self.assertEqual(received, [('dual', 0, 0), ('side_by_side', 0, 6), ('dual', 2, 6)])
        self.assertEqual(load_config(self.args.config)['camera']['left'], 2)

    def test_missing_pose_model_keeps_desktop_calibration_available(self):
        from stereo_pose.app.runner import run

        import numpy as np

        window = Mock(native=True, realtime_preview=False, closed=False, calibration_controls=False)
        window.show.side_effect = [ord('c'), ord('c'), ord('q')]
        camera = Mock()
        camera.get.return_value = 0
        frame = np.zeros((24, 32, 3), dtype=np.uint8)
        self.cfg['pose']['model'] = str(self.root / 'missing.pt')
        with patch('stereo_pose.app.runner.open_camera', return_value=camera), \
             patch('stereo_pose.app.runner.resolve_device', return_value='cpu'), \
             patch('stereo_pose.app.runner.PoseEstimator') as estimator, \
             patch('stereo_pose.app.runner.read_stereo_pair', return_value=(True, frame, frame, {})):
            run(self.args, self.cfg, display=window)
        estimator.assert_not_called()
        self.assertEqual([call.kwargs['view']['mode'] for call in window.show.call_args_list],
                         ['tracking', 'calibration', 'tracking'])
        self.assertIn('找不到本地模型', window.show.call_args.kwargs['view']['warnings'])

    def test_model_or_publisher_init_failure_releases_both_cameras(self):
        from stereo_pose.app.runner import run
        for stage in ('PoseEstimator', 'build_publisher', 'RuntimeCalibration'):
            with self.subTest(stage=stage):
                left, right = Mock(), Mock()
                with ExitStack() as stack:
                    stack.enter_context(patch('stereo_pose.app.runner.resolve_device', return_value='cpu'))
                    stack.enter_context(patch('stereo_pose.app.runner.open_camera', side_effect=[left, right]))
                    stack.enter_context(patch('stereo_pose.app.runner.PoseEstimator'))
                    publisher=stack.enter_context(patch('stereo_pose.app.runner.build_publisher'))
                    stack.enter_context(patch('stereo_pose.app.runner.' + stage, side_effect=RuntimeError('init failed')))
                    stack.enter_context(patch('cv2.destroyAllWindows'))
                    with self.assertRaisesRegex(RuntimeError, 'init failed'):
                        run(self.args, self.cfg)
                left.release.assert_called_once(); right.release.assert_called_once()
                if stage == 'RuntimeCalibration':
                    publisher.return_value.close.assert_called_once()
