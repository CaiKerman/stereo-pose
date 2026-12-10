"""Application orchestration: the live-camera pipeline (v1.2-equivalent).

This is the formal port of ``reference/v1_2/main.py``. It wires the typed
modules together while preserving the v1.2 runtime behavior and the
``stereo_pose_3d/v1.2`` output message.
"""

from __future__ import annotations

import argparse
import json
from zipfile import BadZipFile
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
import time
from pathlib import Path

import cv2
import numpy as np

from stereo_pose.calibration import (
    RuntimeCalibration,
    camera_identity_warnings,
    newest_calibration,
    validate_calibration_compatibility,
)
from stereo_pose.calibration.camera_settings import (camera_modes, compare_camera_modes,
                                                     load_camera_notes, save_camera_notes)
from stereo_pose.calibration.experiment import preview_pair
from stereo_pose.geometry.projection import MODEL_LABELS, rectify_stereo
from stereo_pose.capture.camera import SIDE_BY_SIDE, open_camera, read_side_by_side_pair, read_stereo_pair
from stereo_pose.capture.live import LiveCapture
from stereo_pose.config import load_config
from stereo_pose.app.measurements import measure_frame, make_readout, append_readout
from stereo_pose.app.measurement_settings import MeasurementSettings
from stereo_pose.app.world_setup import run_world_setup
from stereo_pose.app.desktop import create_display, focus_peaking
from stereo_pose.app.presentation import PersonReadout, annotate_people, calibration_view, tracking_view
from stereo_pose.calibration.package import load_readout_registration, activate_calibration, file_sha256, read_bundle, validate_stereo_bundle, export_calibration_npz
from stereo_pose.filtering import JointSmoother
from stereo_pose.geometry import StereoTriangulator
from stereo_pose.joints import JOINT_NAMES, resolve_joints
from stereo_pose.diagnostics.joint_diagnostics import format_diagnostic_summary
from stereo_pose.diagnostics.snapshot import SnapshotPose, save_snapshot
from stereo_pose.outputs import build_publisher
from stereo_pose.outputs.csv_recorder import CsvRecorder
from stereo_pose.outputs.v1_message import to_v1_message
from stereo_pose.persistence.workspace import ArtifactWorkspace
from stereo_pose.pose import PoseEstimator, resolve_device
from stereo_pose.pose.people import StereoPeople
from stereo_pose.quality import TemporalSpeedGate
from stereo_pose.validation import (
    MetricValidationError,
    compute_metric_validation,
    detect_checkerboard,
    render_summary,
    save_validation_report,
    timestamp_now,
)


def resize_pair(a, b, target_h=480):
    a2 = cv2.resize(a, (int(a.shape[1] * target_h / a.shape[0]), target_h))
    b2 = cv2.resize(b, (int(b.shape[1] * target_h / b.shape[0]), target_h))
    return a2, b2


def overlay_status(img, lines):
    y = img.shape[0] - 18 - (len(lines) - 1) * 25
    for line in lines:
        cv2.putText(
            img, line, (18, y), cv2.FONT_HERSHEY_SIMPLEX,
            0.58, (255, 255, 255), 2, cv2.LINE_AA,
        )
        y += 25
    return img


def build_menu_lines(
    menu_expanded,
    *,
    camera_left,
    camera_right,
    device,
    cal_state,
    accepted_total,
    selected_total,
    rejected_total,
    fps_txt,
    grab_txt,
    rms_txt,
    epi_txt,
    reproj_txt,
    skew_txt,
    smooth_txt,
    one_euro_min,
    one_euro_beta,
    one_euro_d,
    alarms,
):
    """Return the status lines to draw for the tracking overlay.

    Collapsed (default) keeps only camera indexes, calibration state, accepted
    joint count, FPS, live alarms and a compact ``M: Developer tools`` hint.
    Expanded adds the full hotkey row and smoothing internals.

    Review B4: ``fps_txt`` is the measured FULL-loop frame rate (capture +
    inference + triangulation + publish + render), never the camera grab
    cycle; the grab-only period is shown separately as ``grab_txt`` so the two
    can no longer be confused. Warnings are ALWAYS prepended in both the
    collapsed and the expanded view so opening the developer menu can never
    hide a live alarm.
    """
    lines = (
        [
            f"LEFT={camera_left}  RIGHT={camera_right} | {cal_state} | "
            f"joints={accepted_total}/{selected_total} | {fps_txt} | M: Developer tools",
        ]
        if not menu_expanded
        else [
            f"TRACKING | device={device} | {cal_state} | "
            f"accepted={accepted_total}/{selected_total} rejected={rejected_total} | {fps_txt} | {grab_txt}",
            f"Stereo RMS={rms_txt} | epi={epi_txt} | reproj={reproj_txt}",
            f"host grab skew={skew_txt} (not exposure skew) | {smooth_txt}",
            f"OneEuro min_cutoff={one_euro_min:g} beta={one_euro_beta:g} d_cutoff={one_euro_d:g}",
            "S=snapshot  D=joint reasons  V=validate  C=calibrate  P=pin  G=cleanup  F=smoothing  M=collapse  Q/ESC=quit",
        ]
    )
    return list(alarms) + lines


def inspect_npz_for_live_load(path, active_size, *, board, fps, camera_indexes):
    """Validate an operator-selected NPZ without altering running state/config.

    A saved NPZ is tied to capture resolution and physical LEFT/RIGHT rig.
    Resolution mismatch is a hard failure; index/FPS/board caveats are surfaced
    to the operator for explicit confirmation. The file is never rewritten.
    """
    candidate = Path(path).expanduser().resolve()
    if candidate.suffix.lower() != '.npz' or not candidate.is_file():
        raise ValueError('请选择已经存在的 .npz 双目标定文件')
    bundle = read_bundle(candidate)
    validate_stereo_bundle(bundle)
    if 'image_size' in bundle:
        image_size = tuple(int(v) for v in np.asarray(bundle['image_size']).reshape(-1))
        if image_size != tuple(active_size):
            raise ValueError(f'运行标定尺寸 {image_size} 与当前双目画面 {tuple(active_size)} 不一致。'
                             '请切回匹配的相机分辨率或重新标定。')
    tri = StereoTriangulator(candidate)
    registration, world_warnings = load_readout_registration(candidate, active_size)
    warnings = validate_calibration_compatibility(candidate, active_size, board, fps)
    warnings.extend(camera_identity_warnings(candidate, camera_indexes[0], camera_indexes[1]))
    warnings.extend(world_warnings)
    return candidate, tri, registration, warnings, file_sha256(candidate)


def _camera_mode_issues(path, modes):
    if path is None:
        return [], []
    try:
        with np.load(path, allow_pickle=False) as archive:
            context = json.loads(str(archive['capture_context_json'].item())) if 'capture_context_json' in archive else {}
            return compare_camera_modes(context, modes)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return [], [f'无法核对 NPZ 相机设置：{error}']


def _dataset_dialog(display, calibrator, workspace):
    folder = workspace.observations if workspace.observations.exists() else calibrator.session_root
    chosen = display.choose_observation_file(folder)
    if chosen:
        calibrator.open_dataset(chosen)
        display.notify(f'已打开棋盘采样：{calibrator.dataset.path}')


def _actual_fps(cap):
    try:
        v = cap.get(cv2.CAP_PROP_FPS)
        return float(v) if v and v > 0 else None
    except Exception:
        return None


def _report_calibration_compatibility(calib_path, active_size, board, fps=None, camera_indexes=None):
    """Warn (never silently accept) when a calibration's recorded image size,
    board geometry, or FPS do not match the active capture / configuration.

    When ``camera_indexes`` (left, right) is given, camera-index identity is
    also checked and any mismatch is reported as a prominent banner: numeric
    index equality never proves physical camera identity, and an index change
    never deletes or rewrites the calibration — the operator decides whether
    the physical pairing is unchanged or a recalibration is needed.
    """
    warnings = []
    try:
        warnings = validate_calibration_compatibility(calib_path, active_size, board, fps)
        for w in warnings:
            print(f"[warning] {w}")
    except Exception as e:  # noqa: BLE001
        print(f"[warning] could not load calibration metadata for {calib_path}: {e}")
    if camera_indexes is None:
        return warnings
    try:
        identity = camera_identity_warnings(calib_path, camera_indexes[0], camera_indexes[1])
    except Exception as e:  # noqa: BLE001
        print(f"[warning] could not check calibration camera identity for {calib_path}: {e}")
        return warnings
    if not identity:
        return warnings
    print("=" * 72)
    print("CALIBRATION / CAMERA PAIRING WARNING")
    for w in identity:
        print(f"  - {w}")
    print("Camera indexes do NOT prove which physical cameras these are.")
    print("If the same two physical USB cameras and their mounting are unchanged,")
    print("the calibration may still be valid after re-selecting the new indexes.")
    print("If the devices, their LEFT/RIGHT order, or the rig geometry changed,")
    print("recalibrate (C -> R). The saved calibration file was NOT modified.")
    print("=" * 72)
    return [*warnings, *identity]


def _run_metric_validation(triangulator, frame_l, frame_r, stereo_cfg, runtime_root, calib_path):
    """Detect the checkerboard in both cameras, triangulate, compute a metric
    report, and persist it under the managed ``runtime/validation`` root.

    Returns the saved report path, or ``None`` when detection failed.
    """
    cols = int(stereo_cfg["board_cols"])
    rows = int(stereo_cfg["board_rows"])
    square = float(stereo_cfg["square_mm"])

    corner_l = detect_checkerboard(frame_l, cols, rows)
    corner_r = detect_checkerboard(frame_r, cols, rows)
    if corner_l is None or corner_r is None:
        print(
            f"[validation] checkerboard not fully detected: "
            f"L={'ok' if corner_l is not None else 'missing'} "
            f"R={'ok' if corner_r is not None else 'missing'}"
        )
        return None

    try:
        result = compute_metric_validation(
            triangulator,
            corner_l,
            corner_r,
            board_cols=cols,
            board_rows=rows,
            square_mm=square,
            calibration_file=str(calib_path) if calib_path else None,
            timestamp=timestamp_now(),
        )
    except MetricValidationError as e:
        print(f"[validation] failed: {e}")
        return None
    saved = save_validation_report(result.to_dict(), runtime_root)
    print(render_summary(result))
    print(f"[validation] saved report -> {saved}")
    return saved


def _close_windows():
    try:
        cv2.destroyAllWindows()
    except cv2.error:
        pass


class CameraInputError(RuntimeError):
    """Start or read failure that the desktop can recover from by reselecting."""


def run(args, cfg, *, display=None):
    # Own resources before setup can fail, not only after the live loop starts.
    # ExitStack runs every remaining callback even if one close operation fails.
    with ExitStack() as resources:
        return _run(args, cfg, resources, display)


def _run(args, cfg, resources, display):
    workspace = ArtifactWorkspace(cfg, args.config)
    workspace.configure(cfg)
    c = cfg["camera"]
    p = cfg["pose"]
    s = cfg["stereo"]
    cr = cfg["calibration_runtime"]
    cl = cfg["cleanup"]
    qcfg = cfg["quality"]
    scfg = cfg["smoothing"]
    o = cfg["output"]
    if getattr(args, "quiet", False):
        o = {**o, "console": False}
    r = cfg["runtime"]
    d = cfg.get("diagnostics", {})

    if args.left_cam is not None or args.right_cam is not None:
        c = {**c, "mode": "dual"}
    if args.left_cam is not None:
        c["left"] = args.left_cam
    if args.right_cam is not None:
        c["right"] = args.right_cam
    if args.device is not None:
        p["device"] = args.device
    if args.model is not None:
        p["model"] = args.model

    runtime_root = r.get("root")

    def clean_cache(*protected):
        try:
            count = workspace.prune(cl.get("delete_failed_sessions_older_days", 7), protected)
            if count:
                print(f"[cache] 已清理 {count} 项过期缓存")
            return count
        except OSError as error:
            print(f"[cache] 清理失败：{error}")
            return 0

    try:
        workspace.import_legacy()
    except OSError as error:
        print(f"[data] 旧版包导入未完成：{error}")
    if cl.get("enabled", True):
        clean_cache()

    selected_joints = resolve_joints(o["joint_group"], o.get("joints") or None)
    recording_joints = list(dict.fromkeys(["left_eye", "right_eye", "eye_midpoint"] +
        resolve_joints(cfg["readout"]["joint_group"], cfg["readout"].get("joints") or None)))
    configured_display_joints = cfg["readout"].get("display_joints")
    display_joints = (recording_joints if configured_display_joints is None else
                      list(dict.fromkeys(configured_display_joints)))
    desktop_session = display is not None and display.native
    registration = None
    world_warnings = []
    active_artifact_sha = None

    calib_path = None
    triangulator = None
    try:
        explicit = s.get("explicit_file") if s.get("load") == "explicit" else None
        if s.get("load") == "explicit" and not explicit:
            raise ValueError("No explicit calibration selected; select an NPZ or recalibrate.")
        try:
            calib_path = newest_calibration(s["calibration_dir"], explicit)
        except FileNotFoundError:
            if explicit:
                raise
            saved = list(workspace.saved_calibrations())
            calib_path = (max(saved, key=lambda p: p.stat().st_mtime) if saved else
                          newest_calibration(workspace.runtime / "calibrations"))
        validate_stereo_bundle(read_bundle(calib_path))
        triangulator = StereoTriangulator(calib_path)
        active_artifact_sha = file_sha256(calib_path)
    except (FileNotFoundError, ValueError, OSError, KeyError, TypeError, BadZipFile, EOFError) as e:
        calib_path = None
        triangulator = None
        active_artifact_sha = None
        print(f"[warning] {e}")
        print("[warning] 3D output disabled until you create a calibration with C -> R.")

    fourcc = c.get("fourcc", "MJPG")
    buffer_size = c.get("buffer_size", 1)
    sbs = c["side_by_side"] if c.get("mode") == SIDE_BY_SIDE else None
    swap = sbs["swap"] if sbs is not None else False
    camera_indexes = (sbs["index"], sbs["index"]) if sbs is not None else (c["left"], c["right"])
    requested_size = int(c["width"]), int(c["height"])

    resources.callback(_close_windows)
    def open_input(index):
        try:
            camera = open_camera(index, *requested_size, c["fps"], c["backend"],
                                 fourcc=fourcc, buffer_size=buffer_size)
        except (RuntimeError, OSError, cv2.error) as error:
            raise CameraInputError(f'无法打开相机 CAM {index}：{error}') from error
        resources.callback(camera.release)
        return camera

    left = open_input(camera_indexes[0])
    right = open_input(camera_indexes[1]) if sbs is None else None
    device = p["device"]
    estimator = None
    pose_warning = ''

    def load_estimator():
        device = resolve_device(p["device"])
        if desktop_session and not Path(p["model"]).is_file():
            raise FileNotFoundError(f'找不到本地模型 {p["model"]}')
        return device, PoseEstimator(p["model"], device, p["detection_confidence"])

    if not desktop_session:
        device, estimator = load_estimator()
    publisher = build_publisher(o)
    resources.callback(publisher.close)
    calibrator = RuntimeCalibration(s, cr)
    camera_io = Lock()

    first_pair = None
    stream_size = None
    camera_labels = camera_indexes
    if sbs is not None:
        attempts = max(1, int(c.get("selection", {}).get("first_frame_attempts", 5)))
        for _ in range(attempts):
            try:
                first_pair = read_side_by_side_pair(left, swap=swap)
            except (RuntimeError, OSError, cv2.error) as error:
                raise CameraInputError(f'无法读取模组 CAM {camera_indexes[0]}：{error}') from error
            if first_pair[0]:
                break
        if not first_pair[0]:
            raise CameraInputError(f"模组 CAM {camera_indexes[0]} 未提供可拆分的并排画面。")
        eye_height, eye_width = first_pair[1].shape[:2]
        active_size = (eye_width, eye_height)
        stream_size = first_pair[3]["stream_size"]
        halves = ("R", "L") if swap else ("L", "R")
        camera_labels = tuple(f"{index} (SBS {half})" for index, half in zip(camera_indexes, halves))

    try:
        camera_notes = load_camera_notes(runtime_root)
    except (OSError, ValueError) as error:
        print(f'[calibration] cannot read webcam settings: {error}')
        camera_notes = {}

    def update_camera_context():
        with camera_io:
            modes = camera_modes(left, right, camera_indexes, camera_notes, stream_size=stream_size, swap=swap)
            actual_fps = _actual_fps(left)
        calibrator.set_camera_context(
            left_index=camera_indexes[0], right_index=camera_indexes[1], backend=c["backend"],
            requested_size=requested_size, requested_fps=float(c["fps"]),
            actual_fps=actual_fps, modes=modes)
        return modes

    current_modes = update_camera_context()
    settings_warnings, settings_mismatch = _camera_mode_issues(calib_path, current_modes)

    # Driver property values can lag behind the negotiated frame dimensions.
    registration_size = None

    def restore_coordinates(image_size):
        restored, warnings = load_readout_registration(calib_path, image_size)
        compatibility = _report_calibration_compatibility(
            calib_path, image_size, (s["board_cols"], s["board_rows"]),
            fps=float(c["fps"]), camera_indexes=camera_indexes)
        for warning in warnings:
            print('[coordinates]', warning)
        if restored is not None:
            print('[coordinates] ACTIVE', restored['name'])
        return restored, [*warnings, *compatibility] if desktop_session else warnings

    smoother = JointSmoother(
        enabled=scfg.get("enabled", True),
        min_cutoff=scfg.get("min_cutoff", 1.2),
        beta=scfg.get("beta", 0.015),
        d_cutoff=scfg.get("d_cutoff", 1.0),
        reset_after_s=scfg.get("reset_after_s", 0.6),
        window_s=scfg.get("window_s", 0.5),
    )
    speed_gate = TemporalSpeedGate(
        max_speed_mm_s=qcfg.get("max_joint_speed_mm_s", 6000.0),
        reset_after_s=qcfg.get("speed_gate_reset_after_s", 0.6),
    )

    print("\nStereo Pose 3D v1.2")
    print(f"LEFT={camera_labels[0]} RIGHT={camera_labels[1]}")
    print(f"Calibration={calib_path if calib_path else 'NONE'}")
    if sbs is None:
        print(
            "Pairing=grab both -> retrieve both. Host skew is diagnostic only; "
            "commodity webcam exposure timing is not hardware-synchronised."
        )
    else:
        print(
            f"Side-by-side stream {stream_size[0]}x{stream_size[1]} | "
            f"each eye {active_size[0]}x{active_size[1]} | one frame per pair. "
            "Sensor exposure timing is unknown."
        )
        if stream_size[0] % 2:
            print("[capture] Odd side-by-side width. The center seam column is omitted.")
    print(
        "Hotkeys: C=calibration | F=smoothing on/off | G=cleanup | P=pin calib | "
        "D=diagnostics | V=validate board | S=snapshot | W=world/zero | T=CSV | E=save CSV | U=static | Q/ESC=quit"
    )
    print("Calibration: AUTO waits for STABLE | SPACE=manual force capture | R=solve | X=discard | C=return\n")

    recording_root = workspace.cache if workspace.in_cache(cfg["recording"]["output_dir"]) else runtime_root
    recorder = CsvRecorder(cfg["recording"]["output_dir"], recording_root,
        sample_rate_hz=cfg["recording"]["sample_rate_hz"],
        include_candidates=cfg["recording"]["include_rejected_candidates"])
    if display is None:
        display = create_display(getattr(args, 'ui', 'auto'))
        resources.callback(display.close)
    realtime = getattr(display, "realtime_preview", False) is True
    def read_pair(index):
        try:
            with camera_io:
                if sbs is not None:
                    pair = read_side_by_side_pair(left, swap=swap)
                else:
                    pair = read_stereo_pair(left, right, alternate_order=alternate_grab, frame_index=index)
        except (RuntimeError, OSError, cv2.error) as error:
            raise CameraInputError(f'双目取流失败：{error}') from error
        if not pair[0]:
            raise CameraInputError('双目取流中断。检查连接后可重新扫描。')
        return pair

    capture = None
    executor = None

    frame_index = 0
    kp_conf = float(p["keypoint_confidence"])
    alternate_grab = bool(c.get("alternate_grab_order", True))
    if realtime:
        capture = LiveCapture(read_pair, first_pair)
        first_pair = None
        executor = resources.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix="stereo-measure"))
        resources.callback(capture.close)
    capture_index = -1
    pending_recording_path = workspace.pending_recording(cfg['recording']['output_dir'])
    validation_path = None
    annotated_preview = False
    focus = False
    last_prune = time.monotonic()
    diagnostics_enabled = bool(d.get("enabled", False))
    diag_every = max(1, int(d.get("every_n_frames", 10)))
    menu_expanded = False
    # Review B4: full-loop FPS. ``pair_cycle_ms`` only times the camera
    # grab/retrieve pair; presenting 1000/pair_cycle_ms as "fps" overstated
    # the real rate because it excluded inference, triangulation, publishing,
    # rendering and the waitKey delay. We measure the whole loop iteration
    # instead (capture -> inference -> publish -> render -> waitKey) and show
    # a small EMA so the overlay does not flicker frame to frame.
    use_projection_controls = getattr(display, 'calibration_controls', False) is True
    preview_rectified = False
    calibration_preview_rectified = False
    preview_cache = {}
    candidate_preview_cache = {}
    previous_incompatible = False

    def show_rectified(frames, tri, key):
        if tri is None or tri.image_size is None or any(
                (frame.shape[1], frame.shape[0]) != tri.image_size for frame in frames):
            return frames
        try:
            images, maps = preview_pair(frames, tri, preview_cache.get(key))
            if key not in preview_cache:
                preview_cache.clear()
                preview_cache[key] = maps
            return images
        except (cv2.error, ValueError) as error:
            display.notify(f'矫正预览不可用，显示原始画面：{error}')
            return frames

    def work_with_preview(action, *, draw=True, transform=None):
        if executor is None:
            return action()
        future = executor.submit(action)
        while not future.done() and not display.closed:
            display.pump_preview(capture.latest(), draw=draw, transform=transform)
            time.sleep(.004)
        return future.result()

    def archive_calibration(name):
        saved = workspace.save_calibration(calib_path, name)
        if workspace.in_cache(calib_path):
            try:
                s.update(activate_calibration(args.config, saved))
            except (OSError, ValueError) as error:
                print(f"[calibration] 已保存文件，启动选择更新失败：{error}")
        display.notify(f'已保存运行标定：{saved}')
        print(f"[calibration] SAVED {saved}")

    if desktop_session:
        try:
            device, estimator = work_with_preview(load_estimator)
        except Exception as error:
            pose_warning = f'人体识别不可用：{error}'
            print('[pose]', pose_warning)

    people = StereoPeople()
    primary_id = secondary_id = recording_person_id = None

    def process_tracking(frame_id, left_frame, right_frame, timing, draw_overlay, secondary_request):
        nonlocal primary_id, secondary_id, recording_person_id
        images = None
        left_people, right_people = [], []
        if estimator is not None:
            res_l, res_r = estimator.infer_pair(left_frame, right_frame)
            left_people, right_people = estimator.people(res_l), estimator.people(res_r)

        tracked = people.update(left_people, right_people, measurement_tri, kp_conf, qcfg, t_filter_s)
        for expired in tracked.expired_ids:
            for joint in JOINT_NAMES:
                key = (expired, joint)
                smoother.reset(key)
                speed_gate.reset(key)

        if recorder.active and recording_person_id is not None:
            primary_id = recording_person_id
        elif primary_id not in tracked.known_ids:
            primary_id = next(iter(tracked.people), next(iter(tracked.known_ids), None))
        if recorder.active and recording_person_id is None:
            recording_person_id = primary_id

        others = [person_id for person_id in tracked.known_ids if person_id != primary_id]
        if secondary_request in others:
            secondary_id = secondary_request
        elif secondary_id not in others:
            secondary_id = next(iter(others), None)

        def measure(person_id, left_pose, right_pose, protocol_joints, panel_joints):
            return measure_frame(
                selected_joints=protocol_joints, readout_joints=panel_joints,
                triangulator=measurement_tri,
                points_left=None if left_pose is None else left_pose.points,
                points_right=None if right_pose is None else right_pose.points,
                conf_left=None if left_pose is None else left_pose.confidence,
                conf_right=None if right_pose is None else right_pose.confidence,
                kp_conf=kp_conf, qcfg=qcfg, speed_gate=speed_gate, smoother=smoother, t_s=t_filter_s,
                frame_index=frame_id, wall_timestamp_ns=wall_timestamp_ns, pair_timing=timing,
                calib_path=calib_path, person_id=person_id)

        primary = tracked.people.get(primary_id)
        left_pose = primary.left if primary else None
        right_pose = primary.right if primary else None
        # Retain per-joint rejection diagnostics in a purely single-person scene.
        if primary_id is None and not tracked.known_ids and len(left_people) == len(right_people) == 1:
            left_pose, right_pose = left_people[0], right_people[0]
        measured_joints = list(dict.fromkeys([*display_joints, *(recording_joints if recorder.active else [])]))
        frame, *measurements = measure(primary_id, left_pose, right_pose, selected_joints, measured_joints)
        rows = make_readout(display_joints, *measurements, measurement_registration)
        panels = []
        if primary_id is not None:
            panels.append(PersonReadout(primary_id, primary is not None, rows))
        if display.native and secondary_id is not None:
            secondary = tracked.people.get(secondary_id)
            if secondary is None:
                secondary_rows = make_readout(display_joints, {}, {}, {}, measurement_registration)
            else:
                _, *second_measurements = measure(secondary_id, secondary.left, secondary.right, (), display_joints)
                secondary_rows = make_readout(display_joints, *second_measurements, measurement_registration)
            panels.append(PersonReadout(secondary_id, secondary is not None, secondary_rows))

        publisher.publish(to_v1_message(frame))
        if recorder.active:
            recorder.sample(frame, make_readout(recording_joints, *measurements, measurement_registration))
        if diagnostics_enabled and frame_id % diag_every == 0:
            print(format_diagnostic_summary(frame_id, frame.diagnostics))
        if draw_overlay and estimator is not None:
            images = res_l.plot(), res_r.plot()
            annotate_people(images, tracked.people)
        return (frame, rows, left_pose, right_pose, len(left_people), len(right_people),
                images, panels, tuple(others), len(tracked.people))

    prev_loop_ns = None
    loop_ema_ms = None
    previous_measurement_ns = None
    measurement_period_ms = None

    try:
        while not (realtime and display.closed):
            loop_ns = time.perf_counter_ns()
            if prev_loop_ns is not None:
                cycle_ms = (loop_ns - prev_loop_ns) / 1e6
                loop_ema_ms = cycle_ms if loop_ema_ms is None else (
                    0.85 * loop_ema_ms + 0.15 * cycle_ms
                )
            prev_loop_ns = loop_ns

            if capture is not None:
                packet = capture.next_after(capture_index)
                if display.closed:
                    break
                if packet is None:
                    display.pump_preview(capture.latest(), draw=False)
                    continue
                capture_index = frame_index = packet.index
                fl, fr, pair_timing = packet.left, packet.right, packet.timing
            else:
                if first_pair is not None:
                    ok, fl, fr, pair_timing = first_pair
                    first_pair = None
                else:
                    ok, fl, fr, pair_timing = read_pair(frame_index)
                if not ok:
                    raise RuntimeError("Camera pair read failed")

            active_size = (fl.shape[1], fl.shape[0])
            if sbs is not None and pair_timing["stream_size"] != stream_size:
                stream_size = pair_timing["stream_size"]
                current_modes = update_camera_context()
                settings_warnings, settings_mismatch = _camera_mode_issues(calib_path, current_modes)
            sizes = (active_size, (fr.shape[1], fr.shape[0]))
            if calib_path is not None and sizes[0] == sizes[1] and registration_size != active_size:
                registration, world_warnings = restore_coordinates(active_size)
                registration_size = active_size
            mismatch = list(settings_mismatch)
            if sizes[0] != sizes[1] or (triangulator is not None and triangulator.image_size is not None
                    and any(size != triangulator.image_size for size in sizes)):
                mismatch.append(f'当前左右画面 {sizes} 与双目标定分辨率不符')
            incompatible = bool(mismatch)
            if incompatible and not previous_incompatible:
                if recorder.active:
                    pending_recording_path = recorder.stop("capture_settings_changed")
                print("[calibration] metric output disabled:", "; ".join(mismatch))
                smoother.reset()
                speed_gate.reset()
                people.reset()
            previous_incompatible = incompatible
            measurement_tri = None if incompatible else triangulator
            measurement_registration = None if incompatible else registration

            t_filter_s = pair_timing.get("host_midpoint_perf_ns", time.perf_counter_ns()) / 1e9
            wall_timestamp_ns = pair_timing.get("wall_timestamp_ns", time.time_ns())

            if calibrator.active:
                options = display.projection_options() if use_projection_controls else None
                live_raw = realtime and (focus or options is None or not options[2])
                work_with_preview(lambda: calibrator.process(fl, fr, force_capture=False),
                                  draw=live_raw)
                frames = (fl, fr)
                if options is not None and options[2] and not focus:
                    model, framing, _ = options
                    candidate = calibrator.results.get((model, 0))
                    if candidate is not None:
                        try:
                            preview_key = (candidate['path'], framing)
                            if preview_key not in candidate_preview_cache:
                                bundle = read_bundle(candidate['path'])
                                matrices, _ = rectify_stereo(bundle, tuple(bundle['image_size']), framing)
                                bundle.update(matrices)
                                candidate_preview_cache.clear()
                                candidate_preview_cache[preview_key] = StereoTriangulator(bundle)
                            frames = show_rectified(frames, candidate_preview_cache[preview_key], preview_key)
                        except (OSError, ValueError, cv2.error, np.linalg.LinAlgError) as error:
                            display.notify(f'矫正预览不可用，显示原始画面：{error}')
                if display.native:
                    if live_raw:
                        display.pump_preview(capture.latest())
                    key = display.show(pair=None if live_raw else frames, view=calibration_view(
                        calibrator, options=options, active_file=calib_path, focus=focus,
                        active_model=getattr(triangulator, 'camera_model', None)))
                else:
                    if calibration_preview_rectified:
                        frames = show_rectified(frames, measurement_tri, (calib_path, 'live'))
                    pl, pr = resize_pair(*frames)
                    if focus:
                        pl, pr = focus_peaking(pl), focus_peaking(pr)
                    canvas = calibrator.draw_overlay(cv2.hconcat([pl, pr]), pair_timing)
                    overlay_status(canvas, [('RECTIFIED PREVIEW' if frames[0] is not fl else 'RAW FULL PREVIEW') + ' | H=toggle'])
                    key = display.show(canvas)

                if key == ord(" "):
                    calibrator.capture_current()
                elif key in (ord("r"), ord("R"), ord("a"), ord("A")):
                    try:
                        solving = key in (ord('r'), ord('R'))
                        if solving and not calibrator.can_solve():
                            raise ValueError(f'至少需要 {calibrator.min_pairs} 对可信棋盘观测')
                        if options is not None and solving:
                            result = work_with_preview(lambda: calibrator.solve(options[0], stage=True, quality=qcfg), draw=live_raw)
                            display.notify(f'已计算 {MODEL_LABELS[result["camera_model"]]}。可继续比较，或点击「启用所选标定」。')
                            frame_index += 1
                            continue
                        if options is None:
                            if not solving:
                                frame_index += 1
                                continue
                            result = calibrator.solve(stage=True, quality=qcfg)
                        else:
                            result = calibrator.results.get((options[0], 0))
                            if result is None:
                                raise ValueError('请先成功计算所选投影模型。')
                        candidate_path, candidate_tri, candidate_reg, warnings, candidate_sha = (
                            inspect_npz_for_live_load(result['path'], active_size,
                                board=(s['board_cols'], s['board_rows']), fps=float(c['fps']),
                                camera_indexes=camera_indexes))
                        if candidate_tri.image_size is not None and candidate_tri.image_size != sizes[1]:
                            raise ValueError('右相机当前分辨率与候选 NPZ 不符')
                        device_warnings, device_mismatches = _camera_mode_issues(candidate_path, current_modes)
                        if device_mismatches:
                            raise ValueError('；'.join(device_mismatches))
                        warnings = [*warnings, *device_warnings]
                        warnings.append('此方案使用默认相机中点。如需自定义轴向或原点，可重新设置「坐标与原点」。')
                        if 'mapping' in result:
                            for side in ('left', 'right'):
                                invalid = result['mapping'][side]['invalid_grid_count']
                                if invalid:
                                    warnings.append(f'{side}: {invalid} 个抽样像素逆畸变失效，异常点将被拒绝。')
                        if options is None or display.confirm_calibration_file(candidate_path, warnings):
                            s.update(activate_calibration(args.config, candidate_path))
                            triangulator, calib_path = candidate_tri, candidate_path
                            registration, active_artifact_sha = candidate_reg, candidate_sha
                            registration_size = active_size
                            people.reset()
                            world_warnings = warnings
                            settings_warnings, settings_mismatch = device_warnings, device_mismatches
                            smoother.reset()
                            speed_gate.reset()
                            calibrator.stop_without_delete()
                            display.notify(f'已启用 {candidate_tri.camera_model}｜{candidate_path.name}')
                            print(f'[calibration] ACTIVE {candidate_path} T(mm)={result["T"]}')
                    except Exception as error:
                        display.notify(f'标定操作失败：{error}')
                        print(f'[calibration] failed: {error}')
                elif options is None and key in (ord('h'), ord('H')):
                    calibration_preview_rectified = not calibration_preview_rectified
                elif options is not None and key in (ord('j'), ord('J'), ord('o'), ord('O')):
                    try:
                        if key in (ord('j'), ord('J')):
                            display.notify(calibrator.check_fixed_target())
                        else:
                            _dataset_dialog(display, calibrator, workspace)
                    except Exception as error:
                        display.notify(str(error))
                elif key in (ord('n'), ord('N')):
                    focus = display.toggle_focus() if realtime else not focus
                    display.notify('峰值对焦已开启' if focus else '峰值对焦已关闭')
                elif realtime and options is not None and key in (ord('k'), ord('K')):
                    result = calibrator.results.get((options[0], 0))
                    if result is not None:
                        try:
                            name = display.choose_archive_name('保存所选运行标定', MODEL_LABELS[options[0]])
                            if name is not None:
                                saved = workspace.save_calibration(result['path'], name)
                                display.notify(f'已保存运行标定：{saved}')
                        except (OSError, ValueError) as error:
                            display.notify(f'保存标定失败：{error}')
                elif realtime and key in (ord('e'), ord('E')):
                    try:
                        name = display.choose_archive_name('保存棋盘采样', '棋盘采样')
                        if name is not None:
                            dataset = calibrator.freeze_observations()
                            folder = workspace.save_observations(dataset.path, name)
                            display.notify(f'已保存棋盘采样：{folder / "棋盘观测.npz"}')
                    except (OSError, RuntimeError, ValueError) as error:
                        display.notify(f'保存棋盘采样失败：{error}')
                elif key in (ord("x"), ord("X")):
                    calibrator.discard()
                elif key in (ord("c"), ord("C")):
                    if options is not None and calibrator.dataset is None and calibrator.can_solve():
                        try:
                            dataset = calibrator.freeze_observations()
                            display.notify(f'已封存棋盘观测：{dataset.path}')
                        except Exception as error:
                            display.notify(f'无法封存棋盘观测：{error}')
                    calibrator.stop_without_delete()
                elif key in (ord("q"), 27):
                    if options is not None and calibrator.dataset is None and calibrator.can_solve():
                        try:
                            calibrator.freeze_observations()
                        except Exception as error:
                            print(f'[calibration] could not freeze observations before exit: {error}')
                    break

                frame_index += 1
                continue

            live_raw = realtime and (focus or not annotated_preview)
            draw_overlay = not focus and not live_raw and (annotated_preview or not realtime)
            preview_transform = None
            if preview_rectified and not focus:
                def preview_transform(images):
                    return show_rectified(images, measurement_tri, (calib_path, 'live'))
            secondary_request = getattr(display, 'requested_secondary', None)
            (frame, readout_rows, pose_l, pose_r, count_l, count_r,
             display_images, person_panels, other_ids, matched_count) = work_with_preview(
                lambda: process_tracking(frame_index, fl, fr, pair_timing, draw_overlay, secondary_request),
                draw=live_raw, transform=preview_transform)
            joints = frame.joints
            verdicts = frame.diagnostics.joints
            rejected = frame.frame_quality["rejected"]
            mean_epi = frame.frame_quality["mean_epipolar_error_px"]
            mean_reproj = frame.frame_quality["mean_reprojection_error_px"]
            if live_raw:
                display.pump_preview(capture.latest(), transform=preview_transform)
            else:
                display_images = display_images or (fl, fr)
                if preview_transform:
                    display_images = preview_transform(display_images)
            if not display.native:
                vl, vr = resize_pair(*display_images, target_h=360)
                if focus:
                    vl, vr = focus_peaking(vl), focus_peaking(vr)
                canvas = cv2.hconcat([vl, vr])
            rms = (
                f"{triangulator.stereo_rms:.4f}"
                if triangulator is not None and triangulator.stereo_rms is not None
                else "n/a"
            )
            epi_txt = "n/a" if mean_epi is None else f"{mean_epi:.2f}px"
            rep_txt = "n/a" if mean_reproj is None else f"{mean_reproj:.2f}px"
            skew = pair_timing.get("host_grab_skew_ms")
            skew_txt = "n/a" if skew is None else f"{skew:.2f}ms"
            rej_total = sum(rejected.values())

            cal_state = "calib=OK" if measurement_tri is not None else "calib=NONE"
            if preview_rectified and measurement_tri is not None and measurement_tri.image_size is not None:
                cal_state += " | RECTIFIED PREVIEW"
            cycle = pair_timing.get("pair_cycle_ms")
            # Review B4: fps shows the measured FULL processing-loop rate;
            # the camera grab pair period is reported separately below.
            fps_txt = f"{1000.0 / loop_ema_ms:.0f}fps" if loop_ema_ms else "fps n/a"
            grab_txt = "grab n/a" if not cycle else f"grab={float(cycle):.0f}ms"
            smooth_txt = ("U:static median" if smoother.static and smoother.enabled else
                          "F:smoothing ON" if smoother.enabled else "F:smoothing OFF")
            if realtime:
                measured_ns = time.perf_counter_ns()
                if previous_measurement_ns is not None:
                    interval_ms = (measured_ns - previous_measurement_ns) / 1e6
                    measurement_period_ms = interval_ms if measurement_period_ms is None else (
                        .85 * measurement_period_ms + .15 * interval_ms)
                previous_measurement_ns = measured_ns
                measurement_rate = f'{1000 / measurement_period_ms:.0f}' if measurement_period_ms else '—'
                capture_rate = f"{packet.rate_hz:.0f}" if packet.rate_hz else "—"
                age = display.preview_age_ms
                preview_age = f"{age:.0f} ms" if live_raw and age is not None else '—'
                rate_summary = f'采集 {capture_rate} Hz · 测量 {measurement_rate} Hz · 预览帧龄 {preview_age}'
            else:
                rate_summary = fps_txt

            alarms = [*settings_warnings, *[f'标定失配，暂停可信 XYZ：{reason}' for reason in mismatch]]
            if pose_warning:
                alarms.append(pose_warning)
            if incompatible and not display.native:
                alarms = ['! CALIBRATION MISMATCH: metric output disabled (see console)']
            if triangulator is None:
                alarms.append("请读取运行标定或进行双目标定。" if display.native else
                              "! no stereo calibration loaded (C -> R)")
            if mean_epi is not None and mean_epi > 3.0:
                alarms.append(f"! mean epipolar {mean_epi:.1f}px > 3px gate")

            menu_lines = build_menu_lines(
                menu_expanded,
                camera_left=camera_labels[0],
                camera_right=camera_labels[1],
                device=device,
                cal_state=cal_state,
                accepted_total=len(joints),
                selected_total=len(verdicts),
                rejected_total=rej_total,
                fps_txt=fps_txt,
                grab_txt=grab_txt,
                rms_txt=rms,
                epi_txt=epi_txt,
                reproj_txt=rep_txt,
                skew_txt=skew_txt,
                smooth_txt=smooth_txt,
                one_euro_min=smoother.min_cutoff,
                one_euro_beta=smoother.beta,
                one_euro_d=smoother.d_cutoff,
                alarms=alarms,
            )
            if display.native:
                details = [
                    f'计算设备 {device}｜有效 {len(joints)}/{len(verdicts)}｜拒绝 {rej_total}',
                    f'双目 RMS {rms} px｜极线误差 {epi_txt}｜重投影误差 {rep_txt}',
                    f'主机抓取时差 {skew_txt}',
                    f'人体识别 左 {count_l} / 右 {count_r} · 已配对 {matched_count}',
                ]
                if smoother.median_window_s:
                    details.append(f'平滑窗口 {smoother.median_window_s:g} 秒 · 中位数')
                key = display.show(pair=display_images, view=tracking_view(
                    readout_rows, measurement_registration, calibrated=measurement_tri is not None,
                    recording=recorder.active, record_status=recorder.status(), smoothing=smoother.enabled,
                    cameras=camera_labels, fps=rate_summary, details=details,
                    focus=focus, static=smoother.static and smoother.enabled, window_s=smoother.window_s,
                    annotated=annotated_preview, recording_ready=pending_recording_path is not None and not recorder.active,
                    validation_ready=validation_path is not None,
                    warnings=alarms+world_warnings, calibration_file=calib_path,
                    model=getattr(triangulator, 'camera_model', None),
                    people=person_panels, other_ids=other_ids, matched_count=matched_count,
                    detected_count=max(count_l, count_r)))
            else:
                overlay_status(canvas, menu_lines)
                canvas = append_readout(canvas, readout_rows, measurement_registration, recorder.status(), world_warnings=world_warnings)
                key = display.show(canvas)

            if recorder.active and key in map(ord, 'cCoOlLwWfFuU'):
                pending_recording_path = recorder.path
            if desktop_session and key == ord('z'):
                recorder.stop('change_camera')
                return 'select_cameras'
            if key in (ord("c"), ord("C")):
                recorder.stop("enter_calibration")
                current_modes = update_camera_context()
                settings_warnings, settings_mismatch = _camera_mode_issues(calib_path, current_modes)
                calibration_preview_rectified = False
                previous_measurement_ns = None
                measurement_period_ms = None
                calibrator.start()
            elif use_projection_controls and key in (ord('o'), ord('O'), ord('b'), ord('B')):
                try:
                    if key in (ord('o'), ord('O')):
                        _dataset_dialog(display, calibrator, workspace)
                        if calibrator.active:
                            recorder.stop('open_calibration_dataset')
                    else:
                        notes = display.edit_camera_settings(current_modes)
                        if notes is not None:
                            new_notes = {**camera_notes, **notes}
                            save_camera_notes(runtime_root, new_notes)
                            camera_notes = new_notes
                            current_modes = update_camera_context()
                            settings_warnings, settings_mismatch = _camera_mode_issues(calib_path, current_modes)
                            display.notify('已保存相机输出设置记录。')
                except Exception as error:
                    display.notify(f'操作失败：{error}')
            elif key in (ord('h'), ord('H')) and measurement_tri is not None:
                preview_rectified = not preview_rectified
                display.notify('矫正显示（计算仍使用原始点）' if preview_rectified else '原始完整画面')
            elif key in (ord("k"), ord("K")):
                if realtime and calib_path is not None:
                    try:
                        name = display.choose_archive_name('保存运行标定（含坐标与原点）', '双目标定')
                        if name is not None:
                            archive_calibration(name)
                    except (OSError, ValueError) as error:
                        display.notify(f'保存标定失败：{error}')
                elif calib_path is None:
                    display.notify('尚未加载有效双目标定；请先加载或通过 C → R 创建 NPZ。')
                elif not display.native:
                    display.notify('OpenCV 兼容界面不支持文件选择窗口；请使用新版桌面界面另存 NPZ。')
                else:
                    try:
                        destination = display.save_calibration_file(calib_path)
                        if destination:
                            target=Path(destination).expanduser()
                            replace_existing=target.exists()
                            if replace_existing and not display.confirm_npz_overwrite(target):
                                display.notify('取消覆盖；原 NPZ 和目标文件均保持不变。')
                            else:
                                saved=export_calibration_npz(
                                    calib_path, target, overwrite=replace_existing)
                                display.notify(f'已另存完整 NPZ：{saved}；当前使用的标定未改变。')
                                print(f'[calibration] EXPORTED NPZ: {saved}; active remains {calib_path}')
                    except Exception as error:
                        display.notify(f'另存 NPZ 失败，原标定保持不变：{error}')
                        print('[calibration] NPZ export rejected; active calibration retained:',error)
            elif key in (ord("l"), ord("L")):
                if not display.native:
                    print('[calibration] 兼容模式请在 config.json 中设置 stereo.load=explicit 与 stereo.explicit_file，再重启')
                else:
                    try:
                        chosen = display.choose_calibration_file(
                            initialdir=workspace.calibrations if workspace.calibrations.exists() else
                            Path(calib_path).parent if calib_path else Path(s['calibration_dir']))
                        if chosen:
                            candidate_path, candidate_tri, candidate_reg, warnings, candidate_sha = (
                                inspect_npz_for_live_load(
                                    chosen, active_size,
                                    board=(s['board_cols'], s['board_rows']),
                                    fps=float(c['fps']) if c.get('fps') else None,
                                    camera_indexes=camera_indexes,
                                )
                            )
                            if candidate_tri.image_size is not None and candidate_tri.image_size != sizes[1]:
                                raise ValueError('右相机当前分辨率与候选 NPZ 不符')
                            device_warnings, device_mismatches = _camera_mode_issues(candidate_path, current_modes)
                            warnings = [*warnings, *device_warnings, *device_mismatches]
                            if registration is not None and registration['metadata'].get('mode') != 'camera_midpoint' and (
                                    candidate_reg is None or candidate_reg['metadata'].get('mode') == 'camera_midpoint'):
                                warnings.append('该档案使用默认相机中点。需要自定义原点或轴向时，请重新设置「坐标与原点」。')
                            if display.confirm_calibration_file(candidate_path, warnings):
                                # Durable selection first; a validation or config write
                                # failure leaves the running calibration untouched.
                                selection = activate_calibration(args.config, candidate_path)
                                recorder.stop('calibration_switched')
                                s.update(selection)
                                calib_path = candidate_path
                                triangulator = candidate_tri
                                registration = candidate_reg
                                registration_size = active_size
                                people.reset()
                                world_warnings = list(warnings)
                                settings_warnings, settings_mismatch = device_warnings, device_mismatches
                                active_artifact_sha = candidate_sha
                                smoother.reset()
                                speed_gate.reset()
                                frame_name = candidate_reg['name'] if candidate_reg else '左相机坐标系'
                                display.notify(f'已读取运行标定 · 当前坐标系：{frame_name} · {candidate_path}')
                                print(f'[calibration] SELECTED NPZ: {candidate_path}; SHA-256={candidate_sha}')
                            else:
                                display.notify('已取消切换 NPZ；当前标定未改变。')
                    except Exception as error:
                        display.notify(f'加载 NPZ 失败，原标定保持不变：{error}')
                        print('[calibration] NPZ load rejected; previous calibration retained:', error)
            elif desktop_session and key == ord('='):
                settings = display.edit_measurement_settings(
                    display_joints, recording_joints, smoother.enabled, smoother.window_s)
                if settings is not None:
                    display_joints = settings.display_joints
                    if (settings.smoothing_enabled != smoother.enabled or
                            settings.window_s != smoother.window_s or smoother.static):
                        if recorder.active:
                            pending_recording_path = recorder.stop('filter_changed')
                        smoother.static = False
                        smoother.set_enabled(settings.smoothing_enabled)
                        smoother.window_s = settings.window_s
                        smoother.reset()
                    cfg['readout']['display_joints'] = display_joints
                    scfg.update(enabled=smoother.enabled, window_s=smoother.window_s)
                    try:
                        settings.save(args.config)
                    except (OSError, ValueError, TypeError, AttributeError) as error:
                        display.notify(f'设置已应用到本次运行，写入配置失败：{error}')
                    else:
                        display.notify('测量设置已保存并应用。')
            elif key in (ord("f"), ord("F")):
                recorder.stop("filter_changed")
                enabled = smoother.toggle()
                smoother.reset()
                speed_gate.reset()
                if desktop_session:
                    scfg['enabled'] = enabled
                    try:
                        MeasurementSettings(display_joints, enabled, smoother.window_s).save(args.config)
                    except (OSError, ValueError, TypeError, AttributeError) as error:
                        display.notify(f'本次运行的平滑开关已更新，写入配置失败：{error}')
                print(f"[filter] smoothing {'ON' if enabled else 'OFF'}")
            elif key in (ord('u'), ord('U')):
                recorder.stop("filter_changed")
                if smoother.toggle_static():
                    display.notify('静态取点：过去 1 秒坐标中位数')
                else:
                    display.notify('已恢复实时取值。')
            elif key in (ord('n'), ord('N')):
                focus = display.toggle_focus() if realtime else not focus
                display.notify('峰值对焦已开启' if focus else '峰值对焦已关闭')
            elif realtime and key in (ord('y'), ord('Y')):
                annotated_preview = not annotated_preview
                display.notify('识别叠加画面随测量结果更新' if annotated_preview else '实时预览：显示最新相机画面')
            elif realtime and key in (ord('i'), ord('I')):
                try:
                    display.open_user_folder(workspace.user)
                except OSError as error:
                    display.notify(f'打开用户数据失败：{error}')
            elif key in (ord('e'), ord('E')) and pending_recording_path and not recorder.active:
                try:
                    name = display.choose_archive_name('保存最近一次录制', '坐标录制') if realtime else '坐标录制'
                    if name is not None:
                        saved = work_with_preview(
                            lambda: workspace.save_recording(pending_recording_path, name),
                            draw=live_raw, transform=preview_transform)
                        workspace.mark_recording_saved(pending_recording_path)
                        display.notify(f'已保存录制：{saved.name}')
                        pending_recording_path = workspace.pending_recording(cfg['recording']['output_dir'])
                except OSError as error:
                    display.notify(f'保存录制失败：{error}')
            elif key in (ord('j'), ord('J')) and validation_path:
                try:
                    name = display.choose_archive_name('保存棋盘尺寸报告', '棋盘尺寸验证') if realtime else '棋盘尺寸验证'
                    if name is not None:
                        saved = workspace.save_diagnostic(validation_path, name)
                        display.notify(f'已保存棋盘报告：{saved.name}')
                except OSError as error:
                    display.notify(f'保存报告失败：{error}')
            elif key in (ord("g"), ord("G")):
                removed = work_with_preview(lambda: clean_cache(
                    calib_path, s.get("explicit_file"), recorder.path, pending_recording_path,
                    calibrator.session_dir, calibrator.work_dir, validation_path),
                    draw=live_raw, transform=preview_transform)
                display.notify(f'已清理 {removed} 项过期缓存')
            elif key in (ord("p"), ord("P")) and calib_path is not None:
                try:
                    archive_calibration('双目标定')
                except (OSError, ValueError) as error:
                    display.notify(f'保存标定失败：{error}')
            elif key in (ord("w"), ord("W")):
                recorder.stop("world_setup")
                if measurement_tri is None:
                    print("[world] create/load stereo calibration first (C -> R)")
                else:
                    try:
                        new_path = run_world_setup(frame_left=fl, frame_right=fr, triangulator=triangulator,
                            calib_path=calib_path, config_path=args.config, cfg=cfg, registration=registration,
                            desktop=display if display.native else None, workspace=workspace)
                        if new_path is not None:
                            # Setup saves+activates atomically before exposing the new frame.
                            calib_path = new_path
                            active_artifact_sha = file_sha256(new_path)
                            triangulator = StereoTriangulator(new_path)
                            s.update(load_config(args.config)["stereo"])
                            registration, world_warnings = load_readout_registration(new_path, active_size)
                            registration_size = active_size
                            smoother.reset()
                            speed_gate.reset()
                            display.notify(f'坐标系已保存 · {registration["name"] if registration else "—"} · {new_path}。下次启动自动恢复。')
                    except Exception as e:
                        display.notify(f'坐标设置失败，原标定保持不变：{e}')
                        print("[world] setup failed; previous active retained:", e)
            elif key in (ord("t"), ord("T")):
                if recorder.active:
                    path = recorder.stop("manual")
                    pending_recording_path = path
                    display.notify("录制已停止并保留在缓存，点击「保存录制」存入用户数据。")
                    print(f"[recording] STOPPED samples={recorder.samples} -> {path}")
                elif not cfg["recording"]["enabled"] or not cfg["recording"]["save_csv"]:
                    display.notify('配置已关闭 CSV 录制。')
                    print("[recording] CSV disabled by config")
                elif measurement_tri is None:
                    print("[recording] load/create a stereo calibration first")
                else:
                    try:
                        world_metadata = None if registration is None else {
                            "name": registration["name"], "R_wc": registration["transform"].R.tolist(),
                            "t_wc_mm": registration["transform"].t.tolist(), "definition": registration["metadata"]}
                        path = recorder.start({
                            "calibration_file": str(calib_path), "calibration_sha256": active_artifact_sha,
                            "coordinate_frame": "rectified_left_camera" if registration is None else registration["name"],
                            "source_frame": "rectified_left_camera", "world": world_metadata,
                            "model": str(p["model"]), "device": str(device),
                            "camera": {**c, "left": camera_indexes[0], "right": camera_indexes[1]},
                            "actual_image_size": list(active_size),
                            "actual_image_size_left": [fl.shape[1], fl.shape[0]],
                            "actual_image_size_right": [fr.shape[1], fr.shape[0]],
                            "timing_note": "host timing only; not sensor exposure timestamps",
                            "quality": dict(qcfg), "filtering": {**scfg, **frame.filtering},
                            "selected_joints": list(recording_joints), "pose": dict(p),
                            "person_id_at_start": primary_id})
                        recording_person_id = primary_id
                        print(f"[recording] STARTED at {cfg['recording']['sample_rate_hz']:g}Hz (export sampling) -> {path}")
                    except Exception as e:
                        display.notify(f'录制启动失败：{e}')
                        print("[recording] start failed; tracking continues:", e)
            elif key in (ord("d"), ord("D")):
                diagnostics_enabled = not diagnostics_enabled
                print(f"[diagnostics] per-joint view {'ON' if diagnostics_enabled else 'OFF'}")
            elif key in (ord("v"), ord("V")):
                if measurement_tri is None:
                    print("[validation] no active calibration; run calibration first (C -> R)")
                else:
                    try:
                        current_report = work_with_preview(lambda: _run_metric_validation(
                            triangulator, fl, fr, s, workspace.cache, calib_path
                        ), draw=live_raw, transform=preview_transform)
                        if current_report:
                            validation_path = current_report
                            display.notify('棋盘尺寸报告已生成，可从高级工具保存。')
                        else:
                            display.notify('未能生成棋盘尺寸报告。请让完整棋盘同时出现在左右画面中。')
                    except OSError as error:
                        display.notify(f'棋盘尺寸报告写入失败：{error}')
            elif key in (ord("m"), ord("M")):
                menu_expanded = not menu_expanded
                print(f"[menu] developer overlay {'expanded' if menu_expanded else 'collapsed'}")
            elif key in (ord("s"), ord("S")):
                try:
                    snap_left = SnapshotPose(
                        detections=int(count_l),
                        chosen_person_index=None if pose_l is None else pose_l.index,
                        keypoints=None if pose_l is None else pose_l.points,
                        confidence=None if pose_l is None else pose_l.confidence,
                    )
                    snap_right = SnapshotPose(
                        detections=int(count_r),
                        chosen_person_index=None if pose_r is None else pose_r.index,
                        keypoints=None if pose_r is None else pose_r.points,
                        confidence=None if pose_r is None else pose_r.confidence,
                    )
                    snap_dir = work_with_preview(lambda: save_snapshot(
                        runtime_root=workspace.cache,
                        frame_index=frame_index,
                        wall_timestamp_ns=wall_timestamp_ns,
                        pair_timing=pair_timing,
                        camera_left=camera_indexes[0],
                        camera_right=camera_indexes[1],
                        backend=c["backend"],
                        requested_size=requested_size,
                        actual_size=active_size,
                        frame_left=fl,
                        frame_right=fr,
                        pose_left=snap_left,
                        pose_right=snap_right,
                        selected_joints=selected_joints,
                        verdicts=verdicts,
                        triangulator=measurement_tri,
                        calib_path=calib_path,
                        confidence_threshold=kp_conf,
                    ), draw=live_raw, transform=preview_transform)
                    saved = workspace.save_diagnostic(snap_dir, '诊断快照')
                    print(f"[snapshot] saved -> {saved}")
                    display.notify(f'诊断快照已保存：{saved.name}')
                    print(f"[snapshot] offline replay: python tools/inspect_snapshot.py {saved}")
                except Exception as e:  # noqa: BLE001 — snapshot must never crash tracking
                    display.notify(f'快照保存失败：{e}')
                    print(f"[snapshot] FAILED: {e}")
            elif key in (ord("q"), 27):
                break

            if cl.get("enabled", True) and time.monotonic() - last_prune >= 3600:
                work_with_preview(lambda: clean_cache(
                    calib_path, s.get("explicit_file"), recorder.path, pending_recording_path,
                    calibrator.session_dir, calibrator.work_dir, validation_path),
                    draw=live_raw, transform=preview_transform)
                last_prune = time.monotonic()
            frame_index += 1

    finally:
        recorder.stop("app_exit")


def should_pick_cameras(args) -> bool:
    """Whether ``main()`` should run the interactive camera picker.

    Precedence: explicit ``--left-cam``/``--right-cam`` CLI arguments win and
    suppress the picker entirely; ``--camera-pick`` opts into the interactive
    selection; without it (the default, noninteractive/automated path) nothing
    GUI-blocking ever opens.
    """
    if not getattr(args, "camera_pick", False):
        return False
    if args.left_cam is not None or args.right_cam is not None:
        return False
    return True


def launch_application(args, cfg, *, pick_cameras):
    """Own one operator window across camera selection and measurement sessions."""
    from stereo_pose.capture.selection import run_camera_selection, save_camera_choice

    display = create_display(args.ui)
    try:
        if not display.native:
            if pick_cameras:
                try:
                    choice = run_camera_selection(args.config)
                except Exception as error:
                    print(f'[camera-pick] {error}')
                    raise SystemExit(1) from error
                if choice is None:
                    raise SystemExit(1)
                cfg = load_config(args.config)
            return run(args, cfg, display=display)

        notice = ''
        while not display.closed:
            if pick_cameras:
                choice = display.choose_cameras(cfg['camera'], notice)
                if choice is None:
                    return
                try:
                    save_camera_choice(args.config, choice.left, choice.right, mode=choice.mode, swap=choice.swap)
                except (OSError, ValueError, TypeError) as error:
                    display.notify(f'本次运行使用所选相机，但无法保存到配置：{error}')
                camera = cfg['camera']
                camera['mode'] = choice.mode
                if choice.mode == SIDE_BY_SIDE:
                    camera['side_by_side'].update(index=choice.left, swap=choice.swap)
                else:
                    camera.update(left=choice.left, right=choice.right)
                print(f'[camera-pick] {choice.description}')
            display.show_starting()
            if display.closed:
                return
            try:
                if run(args, cfg, display=display) != 'select_cameras':
                    return
                notice = ''
            except CameraInputError as error:
                notice = str(error)
                print(f'[capture] {notice}')
            pick_cameras = True
            # Explicit CLI camera overrides describe the first run. Once the
            # operator selects a new pair, use that selection.
            args.left_cam = args.right_cam = None
    finally:
        display.close()


def main():
    ap = argparse.ArgumentParser(description="Stereo camera real-time 3D pose tracker")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--left-cam", type=int, help="left camera index for dual-device capture")
    ap.add_argument("--right-cam", type=int, help="right camera index for dual-device capture")
    ap.add_argument("--device", help="auto / cpu / 0 / 1 ...")
    ap.add_argument("--model")
    ap.add_argument('--ui', choices=('auto','tk','opencv'), default='auto',
                    help='desktop UI (auto default); opencv keeps the compatible keyboard view')
    ap.add_argument(
        "--camera-pick", action="store_true",
        help="run the visual camera discovery/LEFT-RIGHT selection before "
             "opening the stereo cameras (skipped when --left-cam/--right-cam "
             "are given; the confirmed choice is saved to the config; "
             "cancelling or failure aborts startup without opening cameras)",
    )
    args = ap.parse_args()

    cfg_path = Path(args.config)
    cfg = load_config(cfg_path if cfg_path.exists() else None)

    pick_cameras = should_pick_cameras(args)
    if args.camera_pick and not pick_cameras:
        print("[camera-pick] explicit --left-cam/--right-cam given; skipping interactive selection")
    launch_application(args, cfg, pick_cameras=pick_cameras)


if __name__ == "__main__":
    main()
