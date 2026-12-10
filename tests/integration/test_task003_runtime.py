"""Whole tracking loop with injected cameras/model/windows; real geometry and files."""
import json
import csv
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import numpy as np
from stereo_pose.config import ConfigError, load_config, validate_config
from stereo_pose.app.runner import run
from stereo_pose.geometry import StereoTriangulator
from stereo_pose.calibration.package import activate_calibration, save_registered, read_bundle
from stereo_pose.coordinates.rigid import RigidTransform
from stereo_pose.pose.estimator import PoseDetection
from tests.unit.test_stereo_people import pose_at
from tests.unit.test_world_alignment import synthetic_calibration


class TestTrackingLifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.cal=synthetic_calibration(self.root/'old.npz')
        self.tri=StereoTriangulator(self.cal);self.cfg=load_config(None)
        self.cfg['cleanup']['enabled']=False;self.cfg['runtime']['root']=str(self.root)
        self.cfg['stereo'].update(load='explicit',explicit_file=str(self.cal),calibration_dir=str(self.root/'cal'))
        self.cfg['recording']['output_dir']=str(self.root/'recordings')
        self.cfg['world']['reference_file']=str(self.root/'ref.csv')
        self.args=SimpleNamespace(left_cam=None,right_cam=None,device=None,model=None,config=str(self.root/'config.json'))
        Path(self.args.config).write_text(json.dumps(self.cfg))
        xyz=np.tile([0.,0.,1200.],(17,1));xyz[:,0]=np.arange(17)*12
        def proj(P):
            q=np.c_[xyz,np.ones(17)]@P.T;return q[:,:2]/q[:,2:]
        self.L=proj(self.tri.P1);self.R=proj(self.tri.P2);self.image=np.zeros((720,1280,3),np.uint8)

    def execute(self, keys, calibration_solve=None, world_result=None, native=False, selected_npz=None, confirm_npz=True, saved_npz=None, confirm_save_npz=True, projection_controls=False, right_width=None, packed_frame=None, settings=None, pose_frames=None,
                device_reported_size=(1280, 720), secondary_request=None):
        from stereo_pose.app.measurements import append_readout
        self.readout_registrations = []
        def draw_readout(canvas, rows, registration, *args, **kwargs):
            self.readout_registrations.append(registration)
            return append_readout(canvas, rows, registration, *args, **kwargs)
        estimator=Mock();results=[Mock(),Mock()]
        self.estimator_for_test = estimator
        for result in results:result.plot.return_value=self.image.copy()
        estimator.infer_pair.return_value=results
        def detected(result):
            eye = 0 if result is results[0] else 1
            if pose_frames is None:
                return [PoseDetection(0, (self.L, self.R)[eye], np.ones(17))]
            return pose_frames[estimator.infer_pair.call_count - 1][eye]
        estimator.people.side_effect = detected
        camera=Mock();camera.get.side_effect=lambda k: {3:device_reported_size[0],4:device_reported_size[1],5:30}.get(k,0)
        if packed_frame is not None:
            camera.read.return_value = True, packed_frame
        calibrator=Mock();calibrator.active=False
        calibrator.start.side_effect=lambda:setattr(calibrator,'active',True)
        calibrator.stop_without_delete.side_effect=lambda:setattr(calibrator,'active',False)
        calibrator.draw_overlay.side_effect=lambda canvas,*a:canvas
        calibrator.current={'valid':True,'good_area':True,'capture_reason':'settling'}
        calibrator.samples=[];calibrator.target_pairs=24;calibrator.min_pairs=12
        calibrator.auto_capture=True;calibrator.diversity_threshold=.12
        calibrator.readiness.return_value=50;calibrator.can_solve.return_value=False
        self.calibrator_for_test=calibrator
        calibrator.dataset=None
        calibrator.results={}
        calibrator.failures={}
        if calibration_solve is not None:
            calibrator.start.side_effect=lambda:setattr(calibrator,'active',True)
            calibrator.readiness.return_value=100;calibrator.recommended_readiness=75
            calibrator.can_solve.return_value=True
            def solve(model='pinhole', *, stage=False, quality=None):
                if not projection_controls:
                    calibrator.active=False
                result = {'path':calibration_solve,'camera_model':model,'T':[-300,0,0],
                          'stereo_rms':0., 'sample_epipolar_mean_px':0., 'sample_epipolar_max_px':0.}
                return result
            calibrator.solve.side_effect=solve
        publisher=Mock()
        if native:
            display=Mock();display.native=True
            display.calibration_controls=projection_controls
            display.projection_options.return_value=('pinhole',0,False)
            initial_preference=Path(self.args.config).read_bytes()
            pending=iter(keys)
            def show(**kwargs):
                key=next(pending)
                if key == ord('a') and projection_controls:
                    self.assertEqual(Path(self.args.config).read_bytes(),initial_preference)
                    calibrator.results['pinhole',0]={'path':calibration_solve,'T':[-300,0,0]}
                return key
            display.show.side_effect=show
            display.choose_calibration_file.return_value=selected_npz
            display.confirm_calibration_file.return_value=confirm_npz
            display.save_calibration_file.return_value=saved_npz
            display.confirm_npz_overwrite.return_value=confirm_save_npz
            display.edit_measurement_settings.return_value=settings
            display.closed=False
            display.requested_secondary = secondary_request
            self.display_for_test=display
        count={'i':0};clock={'t':0}
        def pair(*a,**kw):
            clock['t']+=250_000_000;count['i']+=1
            right = self.image if right_width is None else self.image[:, :right_width]
            return True,self.image.copy(),right.copy(),{'host_midpoint_perf_ns':clock['t'],'wall_timestamp_ns':1_700_000_000_000_000_000+clock['t']}
        with ExitStack() as stack:
            if native:
                stack.enter_context(patch('stereo_pose.app.runner.create_display',return_value=display))
            else:
                from stereo_pose.app.desktop import HighGuiDisplay
                stack.enter_context(patch('stereo_pose.app.runner.create_display',return_value=HighGuiDisplay()))
                stack.enter_context(patch('stereo_pose.app.desktop.configure_highgui',return_value=False))
            open_camera = stack.enter_context(patch('stereo_pose.app.runner.open_camera', return_value=camera))
            for name,value in [('PoseEstimator',estimator),('RuntimeCalibration',calibrator),('build_publisher',publisher),('resolve_device','cpu')]:
                stack.enter_context(patch('stereo_pose.app.runner.'+name,return_value=value))
            read=stack.enter_context(patch('stereo_pose.app.runner.read_stereo_pair',side_effect=pair))
            stack.enter_context(patch('stereo_pose.app.runner.time.perf_counter_ns',side_effect=lambda:clock['t']))
            # Default clock binding is patched via an injected recorder factory.
            from stereo_pose.outputs.csv_recorder import CsvRecorder
            stack.enter_context(patch('stereo_pose.app.runner.CsvRecorder',side_effect=lambda *a,**k:CsvRecorder(*a,**k,clock=lambda:clock['t'])))
            stack.enter_context(patch('cv2.imshow'));stack.enter_context(patch('cv2.waitKey',side_effect=keys));stack.enter_context(patch('cv2.destroyAllWindows'))
            wizard=stack.enter_context(patch('stereo_pose.app.runner.run_world_setup',return_value=world_result))
            stack.enter_context(patch('stereo_pose.app.runner.append_readout',side_effect=draw_readout))
            if settings is None:
                run(self.args, self.cfg)
            else:
                self.cfg['pose']['model'] = str(self.root / 'synthetic.pt')
                Path(self.cfg['pose']['model']).touch()
                run(self.args, self.cfg, display=display)
        if packed_frame is None:
            self.assertEqual(read.call_count, len(keys))
            self.assertEqual(camera.release.call_count, 2)
        else:
            index = self.cfg["camera"]["side_by_side"]["index"]
            open_camera.assert_called_once_with(index, 1280, 720, 30, "auto", fourcc="MJPG", buffer_size=1)
            read.assert_not_called()
            self.assertEqual(camera.read.call_count, len(keys))
            camera.release.assert_called_once()
        self.assertEqual(estimator.infer_pair.call_count, len(keys)-calibrator.process.call_count)
        publisher.close.assert_called_once()
        return publisher,wizard

    def test_side_by_side_delivers_native_eye_frames_to_tracking_and_calibration(self):
        self.cfg["camera"].update(mode="side_by_side", side_by_side={"index": 4, "swap": True})
        frame_left = np.full_like(self.image, 30)
        frame_right = np.full_like(self.image, 120)
        packed_frame = np.concatenate([frame_right, frame_left], axis=1)
        previous = self.cal.read_bytes()

        self.execute([ord("c"), ord("c"), ord("q")], native=True, packed_frame=packed_frame)

        infer_left, infer_right = self.estimator_for_test.infer_pair.call_args.args
        process_left, process_right = self.calibrator_for_test.process.call_args.args
        for left, right in ((infer_left, infer_right), (process_left, process_right)):
            np.testing.assert_array_equal(left, frame_left)
            np.testing.assert_array_equal(right, frame_right)
        context = self.calibrator_for_test.set_camera_context.call_args.kwargs
        self.assertEqual((context["left_index"], context["right_index"]), (4, 4))
        self.assertEqual(context["modes"]["side_by_side"], {"stream_size": [2560, 720], "swap": True})
        view = self.display_for_test.show.call_args.kwargs["view"]
        self.assertIn("标定采集方式与当前输入不同", view["warnings"])
        self.assertTrue(all(row[1:4] == ("—", "—", "—") for row in view["rows"]))
        self.assertEqual(self.cal.read_bytes(), previous)

    def test_side_by_side_loads_matching_calibration_and_records_xyz(self):
        self.cfg["camera"].update(mode="side_by_side", side_by_side={"index": 0, "swap": False})
        bundle = read_bundle(self.cal)
        bundle["capture_context_json"] = np.array(json.dumps({
            "modes": {"side_by_side": {"stream_size": [2560, 720], "swap": False}},
        }))
        np.savez(self.cal, **bundle)
        packed_frame = np.concatenate([self.image, self.image], axis=1)

        self.execute([ord("t"), ord("q")], native=True, packed_frame=packed_frame)

        view = self.display_for_test.show.call_args.kwargs["view"]
        self.assertTrue(any(row[1:4] != ("—", "—", "—") for row in view["rows"]))
        metadata = json.loads(next((self.root / "recordings").glob("session_*/session.json")).read_text())
        self.assertEqual(metadata["actual_image_size"], [1280, 720])
        self.assertEqual(metadata["camera"]["left"], metadata["camera"]["right"])

    def test_native_candidate_waits_for_explicit_activation(self):
        candidate=synthetic_calibration(self.root/'staged.npz')
        self.execute([ord('c'),ord('r'),ord('a'),ord('q')],native=True,
                     projection_controls=True,calibration_solve=candidate)
        self.assertEqual(load_config(self.args.config)['stereo']['explicit_file'],str(candidate.resolve()))
        self.display_for_test.confirm_calibration_file.assert_called_once()
        self.assertTrue(any('默认相机中点' in line for line in self.display_for_test.confirm_calibration_file.call_args.args[1]))

    def test_desktop_all_model_points_measure_and_subset_stays_saved(self):
        from stereo_pose.app.measurement_settings import MeasurementSettings
        from stereo_pose.joints import DISPLAY_JOINTS

        publisher, _ = self.execute([ord('='), ord('q')], native=True,
                                    settings=MeasurementSettings(list(DISPLAY_JOINTS), True, .8))
        views = [call.kwargs['view'] for call in self.display_for_test.show.call_args_list]
        self.assertEqual(len(views[0]['rows']), 9)
        self.assertEqual(len(views[1]['rows']), 18)
        self.assertEqual(next(row for row in views[1]['rows'] if row[0] == '右耳')[4], '有效')
        self.assertEqual(publisher.publish.call_args.args[0]['filtering']['window_s'], .8)
        self.assertEqual(len(publisher.publish.call_args.args[0]['joints']), 12)
        reloaded = load_config(self.args.config)
        self.assertEqual(reloaded['readout']['display_joints'], list(DISPLAY_JOINTS))
        self.assertEqual(reloaded['smoothing']['window_s'], .8)
        self.assertEqual(reloaded['stereo']['explicit_file'], str(self.cal))

    def test_midpoint_only_display_and_csv_joints_are_independent(self):
        from stereo_pose.app.measurement_settings import MeasurementSettings

        self.execute([ord('t'), ord('='), 0, ord('q')], native=True,
                     settings=MeasurementSettings(['eye_midpoint'], True, .5))
        view = self.display_for_test.show.call_args.kwargs['view']
        self.assertEqual(len(view['rows']), 1)
        self.assertEqual(view['rows'][0][0], '双眼中点')
        self.assertEqual(view['rows'][0][4], '有效')
        meta = json.loads(next((self.root/'recordings').glob('session_*/session.json')).read_text())
        self.assertEqual(meta['stop_reason'], 'app_exit')
        self.assertIn('left_eye', meta['selected_joints'])
        self.assertIn('left_wrist', meta['selected_joints'])

    def test_switching_smoothing_window_segments_the_recording(self):
        from stereo_pose.app.measurement_settings import MeasurementSettings

        self.execute([ord('t'), 0, ord('='), ord('q')], native=True,
                     settings=MeasurementSettings([], True, 1.25))
        meta = json.loads(next((self.root/'recordings').glob('session_*/session.json')).read_text())
        self.assertEqual(meta['stop_reason'], 'filter_changed')
        self.assertEqual(meta['filtering']['window_s'], .5)
        self.assertEqual(self.display_for_test.show.call_args.kwargs['view']['rows'], [])

    def test_two_person_tables_keep_independent_history_when_detection_order_reverses(self):
        self.cfg['readout']['display_joints'] = ['nose']
        positions = [(-390., -25., 1700.), (360., 125., 2100.)]
        moved = [(-375., -20., 1720.), (350., 125., 2150.)]
        pose_frames = [
            ([pose_at(self.tri.P1, position, i) for i, position in enumerate(positions)],
             [pose_at(self.tri.P2, position, i) for i, position in enumerate(reversed(positions))]),
            ([pose_at(self.tri.P1, position, i) for i, position in enumerate(reversed(moved))],
             [pose_at(self.tri.P2, position, i) for i, position in enumerate(moved)]),
        ]
        self.execute([ord('s'), ord('q')], native=True, pose_frames=pose_frames)
        views = [call.kwargs['view'] for call in self.display_for_test.show.call_args_list]
        for view in views:
            self.assertEqual([person.person_id for person in view['people']], [1, 2])
            self.assertIn('已配对 2 人', view['frame'])
        self.assertEqual([person.rows[0][1] for person in views[0]['people']], ['1700.0', '2100.0'])
        self.assertEqual([person.rows[0][1] for person in views[1]['people']], ['1710.0', '2125.0'])
        manifest = next((self.root / '用户数据' / '诊断').glob('*/manifest.json'))
        poses = json.loads(manifest.read_text())['pose']
        self.assertEqual([poses[side]['chosen_person_index'] for side in ('left', 'right')], [0, 1])

    def test_third_person_selection_keeps_the_two_table_layout(self):
        positions = [(-390., -25., 1700.), (360., 125., 2100.), (500., -165., 2470.)]
        first = ([pose_at(self.tri.P1, position, i) for i, position in enumerate(positions)],
                 [pose_at(self.tri.P2, position, i) for i, position in enumerate(reversed(positions))])
        self.execute([ord('q')], native=True, pose_frames=[first], secondary_request=3)
        view = self.display_for_test.show.call_args.kwargs['view']
        self.assertEqual([person.person_id for person in view['people']], [1, 3])
        self.assertEqual(view['other_ids'], (2, 3))
        self.assertIn('已配对 3 人', view['frame'])

    def test_recording_keeps_the_primary_subject_when_that_person_leaves(self):
        positions = [(-390., -25., 1700.), (360., 125., 2100.)]
        first = ([pose_at(self.tri.P1, position, i) for i, position in enumerate(positions)],
                 [pose_at(self.tri.P2, position, i) for i, position in enumerate(reversed(positions))])
        second_only = ([pose_at(self.tri.P1, positions[1], 0)],
                       [pose_at(self.tri.P2, positions[1], 0)])
        self.execute([ord('t'), 0, 0, 0, 0, 0, ord('q')], native=True,
                     pose_frames=[first] + [second_only] * 6)
        view = self.display_for_test.show.call_args.kwargs['view']
        self.assertEqual([person.person_id for person in view['people']], [1, 2])
        self.assertFalse(view['people'][0].visible)
        self.assertTrue(view['people'][1].visible)
        session = next((self.root/'recordings').glob('session_*'))
        meta = json.loads((session/'session.json').read_text())
        self.assertEqual(meta['person_id_at_start'], 1)
        with (session/'joints.csv').open(encoding='utf-8-sig') as stream:
            records = list(csv.DictReader(stream))
        self.assertTrue(records)
        self.assertTrue(all(row['world_filtered_mm_x'] == '' for row in records))

    def test_world_restore_uses_decoded_dimensions_even_if_driver_reports_another_size(self):
        aligned = save_registered(self.cal, {'name': 'SHOP FLOOR',
            'transform': RigidTransform(np.eye(3), [25., 0., 0.]),
            'metadata': {'mode': 'world', 'up_confirmed': True}}, self.root/'cal', self.root)
        self.cfg['stereo']['explicit_file'] = str(aligned)
        self.execute([ord('t'), ord('q')], native=True, device_reported_size=(640, 480))
        self.assertIn('SHOP FLOOR', self.display_for_test.show.call_args.kwargs['view']['frame'])
        meta = json.loads(next((self.root/'recordings').glob('session_*/session.json')).read_text())
        self.assertEqual(meta['coordinate_frame'], 'SHOP FLOOR')
        self.assertEqual(meta['world']['t_wc_mm'], [25., 0., 0.])

    def test_reading_a_legacy_runtime_calibration_without_image_size(self):
        legacy = self.root / 'legacy.npz'
        bundle = read_bundle(self.cal)
        del bundle['image_size']
        np.savez(legacy, **bundle)
        self.execute([ord('l'), ord('q')], native=True, selected_npz=legacy)
        self.assertEqual(load_config(self.args.config)['stereo']['explicit_file'], str(legacy))
        self.assertTrue(any('legacy calibration resolution unverified' in warning
                            for warning in self.display_for_test.confirm_calibration_file.call_args.args[1]))

    def test_wrong_npz_type_reports_the_correct_entry_without_switching(self):
        from stereo_pose.calibration.dataset import load_observations

        observations = self.root / 'observations.npz'
        np.savez(observations, objects=[], left=[], right=[], aligned_right=[])
        self.execute([ord('l'), ord('q')], native=True, selected_npz=observations)
        self.assertIn('打开棋盘采样', str(self.display_for_test.notify.call_args))
        self.display_for_test.confirm_calibration_file.assert_not_called()
        self.assertEqual(load_config(self.args.config)['stereo']['explicit_file'], str(self.cal))
        with self.assertRaisesRegex(ValueError, '读取运行标定'):
            load_observations(self.cal)

    def test_right_resolution_change_suppresses_xyz_and_recording(self):
        self.execute([ord('t'),ord('q')],native=True,right_width=1000)
        last=self.display_for_test.show.call_args.kwargs['view']
        self.assertIn('暂停可信 XYZ', last['warnings'])
        self.assertFalse(next(a for a in last['actions'] if a.key==ord('t')).enabled)
        self.assertFalse(list((self.root/'recordings').glob('session_*')))
        self.assertTrue(all(row[1:4]==('—','—','—') for row in last['rows']))

    def test_save_npz_button_exports_exact_archive_without_switching(self):
        destination=self.root/'exported_archive.npz'
        config_before=Path(self.args.config).read_bytes()
        original=self.cal.read_bytes()
        self.execute([ord('k'),ord('t'),0,ord('q')],native=True,saved_npz=str(destination))
        self.assertEqual(destination.read_bytes(),original)
        self.assertEqual(self.cal.read_bytes(),original)
        self.assertEqual(Path(self.args.config).read_bytes(),config_before)
        self.assertIn('未改变',str(self.display_for_test.notify.call_args.args[0]))
        metadata=json.loads(next((self.root/'recordings').glob('session_*/session.json')).read_text())
        self.assertEqual(metadata['calibration_file'],str(self.cal))

    def test_save_after_loading_another_npz_exports_the_new_active_file(self):
        selected=synthetic_calibration(self.root/'selected_before_export.npz')
        backup=self.root/'manual_saved.npz'
        self.execute([ord('l'),ord('k'),ord('q')],native=True,
                     selected_npz=str(selected),saved_npz=str(backup))
        self.assertEqual(backup.read_bytes(),selected.read_bytes())
        self.assertEqual(load_config(self.args.config)['stereo']['explicit_file'],
                         str(selected.resolve()))

    def test_confirmed_overwrite_replaces_only_target_copy(self):
        backup=self.root/'existing_saved.npz'
        backup.write_bytes(b'old copy')
        config_before=Path(self.args.config).read_bytes()
        self.execute([ord('k'),ord('q')],native=True,saved_npz=str(backup),
                     confirm_save_npz=True)
        self.display_for_test.confirm_npz_overwrite.assert_called_once()
        self.assertEqual(backup.read_bytes(),self.cal.read_bytes())
        self.assertEqual(Path(self.args.config).read_bytes(),config_before)

    def test_cancel_save_npz_keeps_current_and_previous_target(self):
        target=self.root/'previous_backup.npz'
        target.write_bytes(b'previous')
        original=Path(self.args.config).read_bytes()
        self.execute([ord('k'),ord('q')],native=True,saved_npz=str(target),
                     confirm_save_npz=False)
        self.assertEqual(target.read_bytes(),b'previous')
        self.assertEqual(Path(self.args.config).read_bytes(),original)
        self.display_for_test.confirm_npz_overwrite.assert_called_once()

    def test_cancel_save_npz_dialog_does_not_export(self):
        original=Path(self.args.config).read_bytes()
        self.execute([ord('k'),ord('q')],native=True,saved_npz=None)
        self.assertEqual(Path(self.args.config).read_bytes(),original)
        self.display_for_test.confirm_npz_overwrite.assert_not_called()

    def test_select_saved_npz_activates_exact_file_and_updates_live_status(self):
        selected=synthetic_calibration(self.root/'saved_selection.npz')
        old=self.cal
        self.execute([ord('l'),ord('t'),0,ord('q')],native=True,selected_npz=str(selected))
        config=load_config(self.args.config)
        self.assertEqual(config['stereo']['load'],'explicit')
        self.assertEqual(config['stereo']['explicit_file'],str(selected.resolve()))
        self.assertEqual(len(config['stereo']['active_sha256']),64)
        self.display_for_test.confirm_calibration_file.assert_called_once()
        views=[call.kwargs['view'] for call in self.display_for_test.show.call_args_list]
        self.assertIn(Path(old).name,views[0]['summary'])
        self.assertIn(selected.name,views[1]['summary'])
        meta=json.loads(next((self.root/'recordings').glob('session_*/session.json')).read_text())
        self.assertEqual(meta['calibration_file'],str(selected.resolve()))

    def test_invalid_selected_npz_keeps_running_file_and_config(self):
        other=synthetic_calibration(self.root/'incompatible.npz')
        with np.load(other,allow_pickle=False) as archive:
            fields={key:archive[key] for key in archive.files}
        fields['image_size']=np.array([640,480])
        np.savez(other,**fields)
        before=Path(self.args.config).read_bytes()
        self.execute([ord('l'),ord('q')],native=True,selected_npz=str(other))
        self.assertEqual(Path(self.args.config).read_bytes(),before)
        self.display_for_test.confirm_calibration_file.assert_not_called()
        self.assertIn('尺寸',self.display_for_test.notify.call_args.args[0])
        self.assertIn(self.cal.name,self.display_for_test.show.call_args_list[-1].kwargs['view']['summary'])

    def test_cancel_npz_picker_or_confirmation_keeps_current_selection(self):
        for selected,confirmed in [(None,True),(str(self.cal),False)]:
            with self.subTest(selected=selected):
                original=Path(self.args.config).read_bytes()
                self.execute([ord('l'),ord('q')],native=True,selected_npz=selected,confirm_npz=confirmed)
                self.assertEqual(Path(self.args.config).read_bytes(),original)

    def test_switch_npz_segments_existing_csv_recording(self):
        new=synthetic_calibration(self.root/'switch_during_recording.npz')
        self.execute([ord('t'),0,ord('l'),ord('t'),0,ord('q')],
                     native=True,selected_npz=str(new))
        metas=sorted((self.root/'recordings').glob('session_*/session.json'))
        self.assertEqual(len(metas),2)
        contents=[json.loads(path.read_text()) for path in metas]
        self.assertEqual({record['calibration_file'] for record in contents},{str(self.cal),str(new.resolve())})
        self.assertIn('calibration_switched',{record['stop_reason'] for record in contents})

    def test_native_buttons_run_original_calibration_manual_and_return_handlers(self):
        self.execute([ord('c'),ord(' '),ord('c'),ord('q')],native=True)
        self.calibrator_for_test.capture_current.assert_called_once()
        self.calibrator_for_test.stop_without_delete.assert_called_once()
        self.display_for_test.close.assert_called_once()
        views=[call.kwargs['view']['mode'] for call in self.display_for_test.show.call_args_list]
        self.assertEqual(views,['tracking','calibration','calibration','tracking'])
        for call in self.display_for_test.show.call_args_list:
            for image in call.kwargs['pair']:self.assertEqual(image.shape,self.image.shape)

    def test_native_csv_and_world_dialog_keep_lifecycle(self):
        _,wizard=self.execute([ord('t'),0,ord('w'),ord('q')],native=True)
        self.assertIs(wizard.call_args.kwargs['desktop'],self.display_for_test)
        meta=json.loads(next((self.root/'recordings').glob('session_*/session.json')).read_text())
        self.assertEqual(meta['stop_reason'],'world_setup')

    def test_native_close_key_stops_recording_and_releases_resources(self):
        self.execute([ord('t'),0,ord('q')],native=True)
        meta=json.loads(next((self.root/'recordings').glob('session_*/session.json')).read_text())
        self.assertEqual(meta['stop_reason'],'app_exit')
        self.display_for_test.close.assert_called_once()

    def test_default_off_and_original_protocol(self):
        pub,_=self.execute([ord('q')])
        self.assertFalse((self.root/'recordings').exists())
        msg=pub.publish.call_args.args[0]
        self.assertEqual(msg['coordinate_system'],'rectified_left_camera')
        self.assertEqual(len(msg['joints']),12);self.assertNotIn('left_eye',msg['joints'])

    def test_calibration_SPACE_reuses_current_pair_and_C_returns_to_tracking(self):
        self.execute([ord('c'),0,ord(' '),ord('c'),ord('q')])
        self.assertEqual(self.calibrator_for_test.process.call_count,3)
        self.calibrator_for_test.capture_current.assert_called_once()
        self.calibrator_for_test.stop_without_delete.assert_called_once()

    def test_manual_start_sample_stop_and_no_extra_inference(self):
        self.execute([ord('t'),0,0,ord('t'),ord('q')])
        sessions=list((self.root/'recordings').glob('session_*'));self.assertEqual(len(sessions),1)
        meta=json.loads((sessions[0]/'session.json').read_text())
        self.assertEqual(meta['stop_reason'],'manual');self.assertEqual(meta['samples_completed'],3)
        self.assertIn('left_eye',meta['selected_joints']);self.assertIn('eye_midpoint',meta['selected_joints'])
        self.assertEqual(len(meta['calibration_sha256']),64)
        self.assertIn('reset_after_s',meta['filtering']);self.assertEqual(meta['device'],'cpu')
        self.assertEqual(meta['actual_image_size_right'],[1280,720])

    def test_default_readout_and_csv_share_midpoint_frame(self):
        pub,_=self.execute([ord('t'),0,ord('q')])
        registration=self.readout_registrations[-1]
        self.assertEqual(registration['metadata']['mode'],'camera_midpoint')
        session=next((self.root/'recordings').glob('session_*'))
        meta=json.loads((session/'session.json').read_text())
        self.assertEqual(meta['coordinate_frame'],'camera_midpoint')
        self.assertFalse(meta['world']['definition']['up_confirmed'])
        np.testing.assert_allclose(meta['world']['R_wc'],registration['transform'].R)
        np.testing.assert_allclose(meta['world']['t_wc_mm'],registration['transform'].t)
        with (session/'joints.csv').open(encoding='utf-8-sig',newline='') as f:
            row=next(csv.DictReader(f))
        self.assertEqual(row['coordinate_frame'],'camera_midpoint')
        self.assertEqual(row['joint'],'left_eye')
        camera=[float(row['camera_filtered_mm_'+axis]) for axis in ('x','y','z')]
        world=[float(row['world_filtered_mm_'+axis]) for axis in ('x','y','z')]
        np.testing.assert_allclose(world,[camera[2],150-camera[0],-camera[1]],atol=1e-8)
        self.assertEqual(pub.publish.call_args.args[0]['coordinate_system'],'rectified_left_camera')

    def test_cancelled_W_keeps_default_and_restart_recomputes_it(self):
        before=self.cal.read_bytes()
        _,wizard=self.execute([ord('w'),ord('q')])
        self.assertEqual(wizard.call_args.kwargs['registration']['metadata']['mode'],'camera_midpoint')
        first=self.readout_registrations[0]['transform'].as_matrix()
        np.testing.assert_allclose(self.readout_registrations[-1]['transform'].as_matrix(),first)
        self.execute([ord('q')])
        np.testing.assert_allclose(self.readout_registrations[0]['transform'].as_matrix(),first)
        self.assertEqual(self.cal.read_bytes(),before)

    def test_new_stereo_recomputes_default_instead_of_carrying_world(self):
        self.world_source()
        new=synthetic_calibration(self.root/'new_stereo.npz')
        bundle=read_bundle(new);bundle['P2'][0,3]=-900*500;bundle['T'][0]=-500
        np.savez(new,**bundle)
        self.execute([ord('c'),ord('r'),ord('t'),0,ord('q')],calibration_solve=new)
        registration=self.readout_registrations[-1]
        self.assertEqual(registration['metadata']['mode'],'camera_midpoint')
        self.assertAlmostEqual(registration['metadata']['baseline_mm'],500)
        np.testing.assert_allclose(registration['transform'].apply([250,0,0]),[0,0,0])
        meta=json.loads(next((self.root/'recordings').glob('session_*/session.json')).read_text())
        self.assertEqual(meta['coordinate_frame'],'camera_midpoint')
        self.assertEqual(meta['calibration_file'],str(new))

    def test_successful_W_replaces_default_for_live_readout_and_recording(self):
        saved=save_registered(self.cal,{'name':'ALIGNED WORLD',
            'transform':RigidTransform(np.eye(3),[10,20,30]),
            'metadata':{'mode':'world','up_confirmed':True}},self.root/'cal',self.root)
        self.execute([ord('w'),ord('t'),0,ord('q')],world_result=saved)
        self.assertEqual(self.readout_registrations[0]['metadata']['mode'],'camera_midpoint')
        self.assertEqual(self.readout_registrations[-1]['name'],'ALIGNED WORLD')
        meta=json.loads(next((self.root/'recordings').glob('session_*/session.json')).read_text())
        self.assertEqual(meta['coordinate_frame'],'ALIGNED WORLD')
        self.assertEqual(meta['calibration_file'],str(saved))

    def test_world_setup_segments_recording_even_when_cancelled(self):
        _,wizard=self.execute([ord('t'),0,ord('w'),ord('q')])
        wizard.assert_called_once();meta=json.loads(next((self.root/'recordings').glob('session_*/session.json')).read_text())
        self.assertEqual(meta['stop_reason'],'world_setup')

    def test_filter_change_stops_and_app_exit_flushes(self):
        self.execute([ord('t'),0,ord('f'),ord('q')])
        meta=json.loads(next((self.root/'recordings').glob('session_*/session.json')).read_text());self.assertEqual(meta['stop_reason'],'filter_changed')
        self.execute([ord('t'),0,ord('q')])
        self.assertIn('app_exit',[json.loads(p.read_text())['stop_reason'] for p in (self.root/'recordings').glob('session_*/session.json')])

    def test_invalid_record_path_fails_without_crashing_tracking(self):
        self.cfg['recording']['output_dir']=str(self.root/'sessions')
        self.execute([ord('t'),ord('q')]);self.assertFalse((self.root/'sessions').exists())

    def world_source(self):
        p=save_registered(self.cal,{'name':'TEST WORLD','transform':RigidTransform(np.eye(3),[100,200,300]),
            'metadata':{'method':'synthetic','up_confirmed':True}},self.root/'cal',self.root)
        activate_calibration(self.args.config,p)
        self.cfg=load_config(self.args.config)
        return p

    def test_restart_restores_world_without_markers_and_csv_keeps_C_and_W(self):
        p=self.world_source();pub,wizard=self.execute([ord('t'),0,ord('q')])
        wizard.assert_not_called()
        meta=json.loads(next((self.root/'recordings').glob('session_*/session.json')).read_text())
        self.assertEqual(meta['coordinate_frame'],'TEST WORLD');self.assertEqual(meta['calibration_file'],str(p))
        with next((self.root/'recordings').glob('session_*/joints.csv')).open(encoding='utf-8-sig',newline='') as f:row=next(csv.DictReader(f))
        self.assertAlmostEqual(float(row['world_filtered_mm_x'])-float(row['camera_filtered_mm_x']),100)
        self.assertEqual(pub.publish.call_args.args[0]['coordinate_system'],'rectified_left_camera')

    def test_stereo_resolve_clears_world_and_persists_new_selection(self):
        self.world_source();new=synthetic_calibration(self.root/'new_stereo.npz')
        pub,_=self.execute([ord('t'),ord('c'),ord('r'),ord('q')],calibration_solve=new)
        self.assertEqual(load_config(self.args.config)['stereo']['explicit_file'],str(new.resolve()))
        self.assertEqual(pub.publish.call_args.args[0]['calibration_file'],str(new))
        meta=json.loads(next((self.root/'recordings').glob('session_*/session.json')).read_text())
        self.assertEqual(meta['stop_reason'],'enter_calibration');self.assertEqual(meta['coordinate_frame'],'TEST WORLD')


class TestTask003Config(unittest.TestCase):
    def test_defaults_match_shipped_json(self):
        defaults=load_config(None)
        shipped=json.loads((Path(__file__).parents[2]/'configs/default.json').read_text())
        for key in ['readout','world','recording']:self.assertEqual(defaults[key],shipped[key])

    def test_autostart_nonfinite_rate_and_unknown_joint_rejected(self):
        for key,value in [('auto_start',True),('sample_rate_hz',float('nan')),('sample_rate_hz',0),('enabled','true')]:
            with self.subTest(key=key,value=value):
                cfg=load_config(None);cfg['recording'][key]=value
                with self.assertRaises(ConfigError):validate_config(cfg)
        cfg=load_config(None);cfg['readout']['joints']=['unknown']
        with self.assertRaises(ConfigError):validate_config(cfg)
