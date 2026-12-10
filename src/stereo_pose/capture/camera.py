"""Camera acquisition: opening devices and reading matched stereo pairs."""

from __future__ import annotations

import os
import time

import cv2

SIDE_BY_SIDE = "side_by_side"

_BACKEND_CODES = {
    "dshow": cv2.CAP_DSHOW,
    "msmf": cv2.CAP_MSMF,
    "v4l2": cv2.CAP_V4L2,
}


def _backend_code(name):
    name = (name or "auto").lower()
    return _BACKEND_CODES.get(name)


def _fourcc_code(fourcc):
    """Validate and convert a 4-character FOURCC string to an int code."""
    if fourcc is None:
        return None
    s = str(fourcc)
    if len(s) != 4 or not all(32 <= ord(ch) < 127 for ch in s):
        raise ValueError(f"fourcc must be a 4-character ASCII code, got {fourcc!r}")
    return cv2.VideoWriter_fourcc(*s)


def open_camera(index, width=1280, height=720, fps=30, backend="auto", fourcc="MJPG", buffer_size=1):
    """Open a camera by index, applying requested resolution/FPS/backend.

    On Windows, an explicit backend code is tried first (DSHOW) before falling
    back to the platform default when ``backend`` is ``auto``. ``fourcc`` and
    ``buffer_size`` are requested where supported; they centralise the
    previously hard-coded ``MJPG`` / ``1`` values as configurable options.
    """
    code = _backend_code(backend)
    if code is None and os.name == "nt":
        cap = cv2.VideoCapture(index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(index)
    elif code is None:
        cap = cv2.VideoCapture(index)
    else:
        cap = cv2.VideoCapture(index, code)

    if not cap.isOpened():
        raise RuntimeError(f"Cannot open camera index {index}")

    cap.set(cv2.CAP_PROP_FRAME_WIDTH, int(width))
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, int(height))
    cap.set(cv2.CAP_PROP_FPS, int(fps))
    fourcc_code = _fourcc_code(fourcc)
    if fourcc_code is not None:
        cap.set(cv2.CAP_PROP_FOURCC, fourcc_code)
    if buffer_size is not None and int(buffer_size) > 0:
        cap.set(cv2.CAP_PROP_BUFFERSIZE, int(buffer_size))
    return cap


def split_side_by_side(frame, *, swap=False):
    """Return the two native-pixel views. An odd center column is the seam."""
    width = frame.shape[1]
    eye_width = width // 2
    left_half = frame[:, :eye_width]
    right_half = frame[:, width - eye_width:]
    return (right_half, left_half) if swap else (left_half, right_half)


def read_side_by_side_pair(cap, *, swap=False):
    """Read one device frame and route its left and right halves together."""
    start_ns = time.perf_counter_ns()
    ok, frame = cap.read()
    captured_ns = time.perf_counter_ns()
    timing = {
        "host_grab_skew_ms": None,
        "pair_cycle_ms": (captured_ns - start_ns) / 1e6,
        "host_midpoint_perf_ns": captured_ns,
        "wall_timestamp_ns": time.time_ns(),
    }
    if not ok or frame is None or frame.shape[1] < 2:
        return False, None, None, timing

    left, right = split_side_by_side(frame, swap=swap)
    timing["stream_size"] = (frame.shape[1], frame.shape[0])
    return True, left, right, timing


def read_stereo_pair(left, right, alternate_order=False, frame_index=0):
    """Grab both devices before decoding either frame.

    This reduces software-induced left/right skew versus ``left.read()`` followed
    by ``right.read()``. ``host_grab_skew_ms`` is a host-side diagnostic only;
    commodity webcams usually do not expose true exposure timestamps, so it does
    NOT measure sensor exposure skew.
    """
    start_ns = time.perf_counter_ns()

    reverse = bool(alternate_order and (frame_index % 2))
    if not reverse:
        ok_l_grab = left.grab()
        t_l = time.perf_counter_ns()
        ok_r_grab = right.grab()
        t_r = time.perf_counter_ns()
    else:
        ok_r_grab = right.grab()
        t_r = time.perf_counter_ns()
        ok_l_grab = left.grab()
        t_l = time.perf_counter_ns()

    if not (ok_l_grab and ok_r_grab):
        return False, None, None, {
            "host_grab_skew_ms": None,
            "pair_cycle_ms": (time.perf_counter_ns() - start_ns) / 1e6,
        }

    ok_l, frame_l = left.retrieve()
    ok_r, frame_r = right.retrieve()
    end_ns = time.perf_counter_ns()

    return bool(ok_l and ok_r), frame_l, frame_r, {
        "host_grab_skew_ms": abs(t_l - t_r) / 1e6,
        "pair_cycle_ms": (end_ns - start_ns) / 1e6,
        "host_midpoint_perf_ns": int((t_l + t_r) // 2),
        "wall_timestamp_ns": time.time_ns(),
    }
