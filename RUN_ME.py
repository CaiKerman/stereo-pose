from __future__ import annotations

import argparse
import os
import shutil
import sys
import traceback
from pathlib import Path

ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(ROOT / "src"))


def ensure_config():
    config = ROOT / 'config.json'
    if not config.exists():
        try:
            shutil.copy2(ROOT / 'configs' / 'default.json', config)
        except OSError as error:
            print(f'[setup] 无法复制默认配置，将使用内置配置：{error}')
    return config


def package_smoke_test():
    """Exercise bundled dependencies and CPU inference on the build machine."""
    import cv2
    import numpy as np
    import torch
    from stereo_pose.app import runner  # exercise transitive imports
    from stereo_pose.pose.estimator import PoseEstimator

    print(f'[package-test] torch={torch.__version__} OpenCV={cv2.__version__}')
    if not hasattr(cv2, 'aruco'):
        raise RuntimeError('Packaged OpenCV is missing ArUco')
    estimator = PoseEstimator(ROOT / 'yolo11n-pose.pt', 'cpu')
    image = np.zeros((320, 320, 3), dtype=np.uint8)
    estimator.infer_pair(image, image)
    print('[package-test] model loaded, CPU inference pair OK')


def main(*, quiet=False):
    from stereo_pose.app.runner import launch_application
    from stereo_pose.calibration.package import restore_moved_calibration
    from stereo_pose.capture.selection import selection_requested
    from stereo_pose.config import load_config
    from stereo_pose.persistence.workspace import ArtifactWorkspace

    config = ensure_config()
    cfg = load_config(config if config.exists() else None)
    ArtifactWorkspace(cfg, config).configure(cfg)
    try:
        restore_moved_calibration(config, cfg)
    except (OSError, ValueError) as error:
        print(f'[calibration] 无法恢复上次使用的标定路径：{error}')

    args = argparse.Namespace(config=config, left_cam=None, right_cam=None, device=None, model=None,
                              ui='auto', quiet=quiet)
    launch_application(args, cfg, pick_cameras=selection_requested(cfg))


def launch(*, windowed=False):
    """Handle GUI launch errors even when pythonw supplies no standard streams."""
    smoke_test = sys.argv[1:] == ['--package-smoke-test']
    quiet = windowed or sys.stdout is None or sys.stderr is None
    log_path = None
    if quiet:
        log_path = ROOT / 'runtime' / 'cache' / 'logs' / ('package_smoke.log' if smoke_test else 'desktop.log')
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log = log_path.open('w', encoding='utf-8', errors='backslashreplace', buffering=1)
        except OSError:
            log_path = None
            log = open(os.devnull, 'w', encoding='utf-8')
        sys.stdout = sys.stderr = log

    try:
        os.chdir(ROOT)
        print(f'[setup] {sys.executable}')
        if smoke_test:
            package_smoke_test()
        else:
            main(quiet=quiet)
        return 0
    except Exception as error:
        traceback.print_exc()
        if quiet and not smoke_test and os.name == 'nt':
            from ctypes import windll

            detail = f'启动失败\n\n{error}'
            if log_path:
                detail += f'\n\n运行日志：{log_path}'
            windll.user32.MessageBoxW(None, detail, 'Stereo Pose', 0x10)
        return 1


if __name__ == '__main__':
    raise SystemExit(launch())
