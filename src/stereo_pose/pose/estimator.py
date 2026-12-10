"""Pose inference (YOLO Pose) wrapper.

``ultralytics`` is imported lazily so the rest of the package (config, geometry,
doctor, tests) can be imported without torch/ultralytics installed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class PoseDetection:
    index: int
    points: np.ndarray
    confidence: np.ndarray


class PoseEstimator:
    def __init__(self, model_path, device="cpu", detection_confidence=0.35):
        model_path = Path(model_path)
        if not model_path.exists():
            raise FileNotFoundError(
                f"Pose weight file not found: {model_path}\n"
                "This program intentionally does not auto-download weights. "
                "Put the .pt file locally and point config.pose.model to it."
            )
        try:
            from ultralytics import YOLO
        except ModuleNotFoundError as error:
            # A transitive PyTorch dependency can fail inside Ultralytics.
            # Report that original exception, rather than falsely claiming
            # Ultralytics itself is not installed.
            if error.name != "ultralytics":
                raise
            raise ModuleNotFoundError(
                "Ultralytics is unavailable in the current Python runtime."
            ) from error

        self.model = YOLO(str(model_path))
        self.device = device
        self.det_conf = float(detection_confidence)

    def infer_pair(self, left_frame, right_frame):
        results = self.model.predict(
            [left_frame, right_frame],
            device=self.device,
            verbose=False,
            conf=self.det_conf,
        )
        return results[0], results[1]

    @staticmethod
    def people(result):
        """Keep each detection's original index for the diagnostic snapshot."""
        if result.keypoints is None or len(result.keypoints) == 0:
            return []

        xy = result.keypoints.xy.cpu().numpy()
        conf = result.keypoints.conf
        if conf is None:
            conf = np.ones((xy.shape[0], xy.shape[1]), dtype=np.float32)
        else:
            conf = conf.cpu().numpy()

        return [PoseDetection(i, points, confidence)
                for i, (points, confidence) in enumerate(zip(xy, conf))]

    @staticmethod
    def best_person(result):
        """Return the former single-view confidence selection for callers needing it."""
        people = PoseEstimator.people(result)
        if not people:
            return None, None, None, 0
        person = max(people, key=lambda pose: pose.confidence.mean())
        return person.points, person.confidence, person.index, len(people)

    @staticmethod
    def best_person_keypoints(result):
        xy, conf, _, _ = PoseEstimator.best_person(result)
        return xy, conf
