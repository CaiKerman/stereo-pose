"""Associate stereo detections and keep short-lived, session-local person IDs."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from stereo_pose.joints import JOINT_NAMES
from stereo_pose.pose.estimator import PoseDetection


@dataclass(frozen=True)
class StereoPerson:
    left: PoseDetection
    right: PoseDetection
    points_mm: np.ndarray


@dataclass(frozen=True)
class PeopleFrame:
    people: dict[int, StereoPerson]
    known_ids: tuple[int, ...]
    expired_ids: tuple[int, ...]


def _unambiguous_matches(costs, margin):
    """Match mutually preferred candidates with a separation from alternatives."""
    costs = costs.copy()
    matched = []
    while costs.size and np.isfinite(costs).any():
        nearest_right = costs.argmin(axis=1)
        nearest_left = costs.argmin(axis=0)
        round_matches = []
        for left, right in enumerate(nearest_right):
            cost = costs[left, right]
            if not np.isfinite(cost) or nearest_left[right] != left:
                continue
            alternatives = ((costs[left, :] <= cost + margin).sum(),
                            (costs[:, right] <= cost + margin).sum())
            if alternatives == (1, 1):
                round_matches.append((left, int(right)))
        if not round_matches:
            break
        for left, right in round_matches:
            costs[left, :] = np.inf
            costs[:, right] = np.inf
        matched.extend(round_matches)
    return matched


def _reliable_pixels(detections, threshold):
    pixels = np.full((len(detections), len(JOINT_NAMES), 2), np.nan)
    for i, person in enumerate(detections):
        count = min(len(JOINT_NAMES), len(person.points), len(person.confidence))
        confidence = person.confidence[:count]
        valid = np.isfinite(confidence) & (confidence >= threshold)
        pixels[i, np.flatnonzero(valid)] = person.points[:count][valid]
    return pixels


def _stereo_people(left, right, triangulator, threshold, quality, minimum_support):
    if not left or not right or triangulator is None:
        return []
    pixels_l = _reliable_pixels(left, threshold)
    pixels_r = _reliable_pixels(right, threshold)
    rect_l, rect_r = triangulator.rectify_pair(pixels_l.reshape(-1, 2), pixels_r.reshape(-1, 2))
    rect_l = rect_l.reshape(pixels_l.shape)
    rect_r = rect_r.reshape(pixels_r.shape)
    axis = triangulator.epipolar_axis
    max_epi = quality['max_epipolar_error_px']
    costs = np.full((len(left), len(right)), np.inf)
    candidates = {}
    for i, ul in enumerate(rect_l):
        for j, ur in enumerate(rect_r):
            residual = np.abs(ul[:, axis] - ur[:, axis])
            shared = int(np.isfinite(residual).sum())
            usable = np.flatnonzero(residual <= max_epi)
            required = 1 if minimum_support == 1 else max(minimum_support, (shared + 1) // 2)
            if len(usable) < required:
                continue

            homogeneous = cv2.triangulatePoints(
                triangulator.P1, triangulator.P2, ul[usable].T, ur[usable].T).T
            finite_w = np.abs(homogeneous[:, 3]) > 1e-12
            xyz = homogeneous[finite_w, :3] / homogeneous[finite_w, 3:]
            valid = (np.isfinite(xyz).all(axis=1) & (xyz[:, 2] >= quality['min_depth_mm'])
                     & (xyz[:, 2] <= quality['max_depth_mm']))
            support = usable[finite_w][valid]
            if len(support) < required:
                continue

            anchors = np.full((len(JOINT_NAMES), 3), np.nan)
            anchors[support] = xyz[valid]
            costs[i, j] = np.median(residual[support]) + max_epi * (1.0 - len(support) / shared)
            candidates[i, j] = StereoPerson(left[i], right[j], anchors)
    return [candidates[edge] for edge in _unambiguous_matches(costs, margin=max(.2, .15 * max_epi))]


class StereoPeople:
    """Track accepted stereo pairs via common 3D joints, with a short gap allowance."""

    hold_s = 1.0

    def __init__(self):
        self._tracks: dict[int, tuple[float, StereoPerson]] = {}
        self._next_id = 1
        self._previous_time = None

    def reset(self):
        self._tracks.clear()
        self._previous_time = None

    def update(self, left, right, triangulator, threshold, quality, timestamp):
        previous_time = self._previous_time
        self._previous_time = timestamp
        expired = []
        for person_id, (seen, _) in list(self._tracks.items()):
            if previous_time is not None and seen < previous_time and timestamp - seen > self.hold_s:
                expired.append(person_id)
                del self._tracks[person_id]

        minimum = 1 if len(left) == len(right) == 1 and len(self._tracks) <= 1 else 2
        candidates = _stereo_people(left, right, triangulator, threshold, quality, minimum)
        track_ids = list(self._tracks)
        distances = np.full((len(track_ids), len(candidates)), np.inf)
        for i, person_id in enumerate(track_ids):
            seen, previous = self._tracks[person_id]
            travel_mm = 150. + min(600., 2000. * max(0., timestamp - seen))
            for j, candidate in enumerate(candidates):
                delta = candidate.points_mm - previous.points_mm
                common = np.isfinite(delta).all(axis=1)
                if common.any():
                    distance = float(np.median(np.linalg.norm(delta[common], axis=1)))
                    if distance <= travel_mm:
                        distances[i, j] = distance

        seen_people = {}
        matched_candidates = set()
        matched_tracks = set()
        for i, j in _unambiguous_matches(distances, margin=45.):
            seen_people[track_ids[i]] = candidates[j]
            matched_tracks.add(i)
            matched_candidates.add(j)

        # A detection still plausibly belonging to an unmatched track stays
        # unassigned for this frame. Reusing its ID could mix filter histories.
        new_candidates = [
            candidate for j, candidate in enumerate(candidates)
            if j not in matched_candidates
            and not any(np.isfinite(distances[i, j]) for i in range(len(track_ids)) if i not in matched_tracks)
        ]
        new_candidates.sort(key=lambda person: np.median(
            person.left.points[np.flatnonzero(np.isfinite(person.points_mm[:, 0])), 0]))
        for candidate in new_candidates:
            seen_people[self._next_id] = candidate
            self._next_id += 1

        for person_id, person in seen_people.items():
            self._tracks[person_id] = (timestamp, person)
        for person_id, (seen, _) in list(self._tracks.items()):
            if person_id not in seen_people and timestamp - seen > self.hold_s:
                expired.append(person_id)
                del self._tracks[person_id]
        return PeopleFrame(dict(sorted(seen_people.items())), tuple(self._tracks), tuple(sorted(expired)))
