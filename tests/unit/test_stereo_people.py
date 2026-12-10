"""Synthetic frame pairs exercise person matching without a model or cameras."""
from pathlib import Path
import tempfile
import unittest

import numpy as np

from stereo_pose.config import load_config
from stereo_pose.geometry import StereoTriangulator
from stereo_pose.pose.estimator import PoseDetection
from stereo_pose.pose.people import StereoPeople
from tests.unit.test_world_alignment import synthetic_calibration


# Non-collinear body-shaped positions, indexed in the model's COCO order.
BODY = np.array([
    [0, -235, 0], [-20, -255, 0], [20, -255, 0],
    [-55, -244, 10], [55, -244, 10], [-124, -150, 30], [124, -150, 30],
    [-166, -40, 10], [168, -35, 25], [-178, 55, -30], [172, 45, -15],
    [-82, 80, 15], [82, 80, 15], [-84, 240, 5], [86, 222, 8],
    [-82, 370, 10], [83, 365, 17],
], dtype=float)


def pose_at(projection, position, index, confidence=.95):
    xyz = BODY + position
    uvw = np.c_[xyz, np.ones(len(xyz))] @ projection.T
    return PoseDetection(index, uvw[:, :2] / uvw[:, 2:], np.full(len(xyz), confidence))


class TestStereoPeople(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tri = StereoTriangulator(synthetic_calibration(Path(tmp.name) / 'stereo.npz'))
        self.tracker = StereoPeople()
        self.quality = load_config()['quality']
        self.positions = [(-390., -25., 1700.), (360., 125., 2100.)]

    def update(self, left, right, at=0.):
        return self.tracker.update(left, right, self.tri, .45, self.quality, at)

    def projections(self, positions, order_left, order_right):
        return tuple(
            [pose_at(projection, positions[person], rank, .88 if rank else .97)
             for rank, person in enumerate(order)]
            for projection, order in ((self.tri.P1, order_left), (self.tri.P2, order_right))
        )

    def test_reversed_detection_order_matches_the_same_people(self):
        frame = self.update(*self.projections(self.positions, [0, 1], [1, 0]))
        self.assertEqual(tuple(frame.people), (1, 2))
        for person_id, right_index in ((1, 1), (2, 0)):
            pair = frame.people[person_id]
            self.assertEqual(pair.right.index, right_index)
            np.testing.assert_allclose(pair.points_mm[0], BODY[0] + self.positions[person_id - 1], atol=1e-8)

    def test_identity_follows_geometry_when_order_swaps_and_someone_is_occluded(self):
        self.update(*self.projections(self.positions, [0, 1], [1, 0]))
        occluded = self.update(*self.projections(self.positions, [1], [1]), .14)
        self.assertEqual(tuple(occluded.people), (2,))
        self.assertEqual(occluded.known_ids, (1, 2))
        moved = [(-340., -15., 1700.), (310., 120., 2060.)]
        resumed = self.update(*self.projections(moved, [1, 0], [0, 1]), .25)
        self.assertEqual(resumed.people[1].left.index, 1)
        self.assertEqual(resumed.people[2].left.index, 0)
        np.testing.assert_allclose(resumed.people[1].points_mm[0], BODY[0] + moved[0], atol=1e-8)

    def test_unresolved_correspondence_does_not_produce_a_cross_person_measurement(self):
        left, right = self.projections(self.positions, [0], [0])
        # Two geometrically indistinguishable right matches for one left detection.
        right.append(PoseDetection(1, right[0].points.copy(), right[0].confidence.copy()))
        frame = self.update(left, right)
        self.assertEqual(frame.people, {})

    def test_extra_people_keep_selectable_ids_and_temporary_loss_expires(self):
        positions = [*self.positions, (500., -165., 2470.)]
        all_people = self.update(*self.projections(positions, [0, 1, 2], [2, 0, 1]))
        self.assertEqual(all_people.known_ids, (1, 2, 3))
        self.update(*self.projections(positions, [0, 2], [0, 2]), .35)
        later = self.update(*self.projections(positions, [0, 2], [2, 0]), 1.1)
        self.assertEqual(later.known_ids, (1, 3))
        self.assertEqual(later.expired_ids, (2,))
