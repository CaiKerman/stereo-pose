"""Read-only operator view models; no measurement/capture/coordinate mutations."""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from stereo_pose.geometry.projection import MODEL_LABELS


@dataclass(frozen=True)
class Action:
    key: int
    label: str
    enabled: bool = True


@dataclass(frozen=True)
class PersonReadout:
    person_id: int
    visible: bool
    rows: list


class PendingAction:
    """One outstanding user command; stale commands never cross mode changes."""
    def __init__(self):
        self.mode = None
        self.actions = {}
        self.pending = None

    def configure(self, mode, actions):
        if mode != self.mode:
            self.pending = None
        self.mode = mode
        self.actions = {a.key: a.enabled for a in actions}

    def offer(self, key):
        if self.pending is None and self.actions.get(key, False):
            self.pending = key

    def take(self):
        key, self.pending = self.pending, None
        return 255 if key is None else key


def fit_size(source, bounds):
    """Contain without distortion. Sizes are display-only, never capture sizes."""
    sw, sh = source
    bw, bh = bounds
    if min(sw, sh, bw, bh) <= 0:
        raise ValueError('positive image and viewport sizes required')
    scale = min(bw / sw, bh / sh)
    return max(1, min(bw, round(sw * scale))), max(1, min(bh, round(sh * scale)))


def initial_size(screen_width, screen_height, scale=1.):
    return min(round(1320*scale), max(1, int(screen_width * .90))), min(round(900*scale), max(1, int(screen_height * .85)))


JOINT_NAMES = {'left_eye':'左眼', 'right_eye':'右眼', 'eye_midpoint':'双眼中点',
    'nose':'鼻部', 'left_ear':'左耳', 'right_ear':'右耳', 'left_shoulder':'左肩', 'right_shoulder':'右肩',
    'left_elbow':'左肘', 'right_elbow':'右肘', 'left_wrist':'左腕', 'right_wrist':'右腕',
    'left_hip':'左髋', 'right_hip':'右髋', 'left_knee':'左膝', 'right_knee':'右膝',
    'left_ankle':'左踝', 'right_ankle':'右踝'}


def readout_cells(rows, registration):
    """Rejected candidates never appear as accepted XYZ, even in the GUI."""
    field = 'world_filtered_mm' if registration is not None else 'camera_filtered_mm'
    result = []
    for row in rows:
        xyz = row.get(field) if row['status'] == 'accepted' else None
        values = ['—'] * 3 if xyz is None else [f'{float(v):.1f}' for v in xyz]
        label = {'accepted':'有效', 'candidate':'候选：未通过检查', 'missing':'未检测到',
                 'rejected':'未通过检查'}.get(row['status'], row['status'])
        result.append((JOINT_NAMES.get(row['joint'], row['joint']), *values, label, row.get('reason', '')))
    return result


def coordinate_label(registration):
    if registration is None:
        return '相机坐标系（双目校正后的左相机）'
    meta = registration.get('metadata', {})
    if meta.get('mode') == 'camera_midpoint':
        return '默认相机中点｜+X 向前，+Y 右→左，+Z 假定向上'
    if meta.get('mode') == 'zero':
        return f'相对原点：{registration["name"]}｜轴向保持不变'
    return f'已标定坐标系：{registration["name"]}'


def annotate_people(images, people):
    """Label the same subject on the two annotated previews."""
    for person_id, person in people.items():
        anchors = np.flatnonzero(np.isfinite(person.points_mm[:, 0]))
        for image, detection in zip(images, (person.left, person.right)):
            points = detection.points[anchors]
            label = f'#{person_id}'
            font = cv2.FONT_HERSHEY_SIMPLEX
            (width, _), _ = cv2.getTextSize(label, font, .65, 2)
            x = int(np.clip(np.median(points[:, 0]), 0, max(0, image.shape[1] - width - 2)))
            y = int(np.clip(points[:, 1].min() - 8, 16, max(16, image.shape[0] - 3)))
            cv2.putText(image, label, (x, y), font, .65, (25, 25, 25), 4, cv2.LINE_AA)
            cv2.putText(image, label, (x, y), font, .65, (255, 255, 255), 2, cv2.LINE_AA)


def tracking_view(rows, registration, *, calibrated, recording, record_status, smoothing,
                  cameras, fps, details=(), warnings=(), notice='', calibration_file=None, model=None,
                  focus=False, static=False, annotated=False, recording_ready=False, validation_ready=False,
                  window_s=0.5, people=(), other_ids=(), matched_count=0, detected_count=0):
    hint = '' if calibrated else '请读取运行标定，或进入「双目标定」采集和计算。'
    if not rows:
        hint = f'{hint} 可从「测量设置」选择坐标表要显示的测量点。'.strip()
    calibration_label = Path(calibration_file).name if calibration_file else '未加载 NPZ'
    model_label = MODEL_LABELS.get(model, '')
    if calibration_label == '双目标定.npz':
        calibration_label = Path(calibration_file).parent.name
    elif calibration_file and 'cache' in Path(calibration_file).parts:
        fields = calibration_label.split('_')
        if len(fields) >= 3 and fields[0] == 'stereo' and len(fields[1]) == 8 and len(fields[2]) == 6:
            date, clock = fields[1], fields[2]
            calibration_label = f'缓存 {date[:4]}-{date[4:6]}-{date[6:]} {clock[:2]}:{clock[2:4]}:{clock[4:]}'
    if model_label:
        calibration_label = f'{model_label} · {calibration_label}'
    if static:
        mode_text = '静态取点 · 1 秒'
    elif smoothing:
        mode_text = f'平滑 {window_s:g} 秒' if window_s else '自适应平滑'
    else:
        mode_text = '平滑关闭'
    if focus:
        mode_text += ' · 峰值对焦'
    cells = readout_cells(rows, registration)
    panels = [PersonReadout(person.person_id, person.visible,
                             cells if index == 0 else readout_cells(person.rows, registration))
              for index, person in enumerate(people)]
    frame_label = coordinate_label(registration)
    if panels or detected_count > 1:
        frame_label += f' · 已配对 {matched_count} 人'
    return {'mode':'tracking', 'title':'实时测量',
        'summary':f'左相机 {cameras[0]} / 右相机 {cameras[1]}  ·  {fps}  ·  {mode_text}  ·  NPZ：{calibration_label}',
        'hint':hint, 'frame':frame_label, 'rows':cells, 'people':panels, 'other_ids':other_ids,
        'details':'\n'.join(([f'当前标定 NPZ：{calibration_file or "未加载"}'] + list(map(str, details)))), 'warnings':'\n'.join(map(str,warnings)),
        'notice':notice, 'record_status':record_status, 'progress':None,
        'actions': [
            Action(ord('c'), '双目标定'), Action(ord('l'), '读取运行标定'), Action(ord('k'), '保存运行标定', calibrated),
            Action(ord('w'), '坐标与原点', calibrated),
            Action(ord('t'), '停止录制' if recording else '开始录制', calibrated),
            Action(ord('e'), '保存录制', recording_ready), Action(ord('n'), '峰值对焦'),
            Action(ord('q'), '退出软件')],
        'program_actions': [Action(ord('z'), '更换相机')],
        'setting_actions': [
            Action(ord('='), '测量点与平滑…'),
            Action(ord('f'), '关闭平滑' if smoothing else '开启平滑'),
            Action(ord('u'), '切换到实时取值' if static else '切换到静态取点')],
        'extra_actions': [
            Action(ord('m'), '详细信息'), Action(ord('s'), '保存诊断快照'), Action(ord('v'), '检查棋盘尺寸', calibrated),
            Action(ord('d'), '切换日志中的点位诊断'), Action(ord('g'), '清理过期缓存'),
            Action(ord('o'), '打开棋盘采样以重算'), Action(ord('b'), '记录相机输出设置'),
            Action(ord('i'), '打开用户数据'), Action(ord('j'), '保存棋盘验证报告', validation_ready),
            Action(ord('y'), '切换到实时预览' if annotated else '显示识别叠加'),
            Action(ord('h'), '切换原始 / 矫正预览', calibrated)]}


CAPTURE_REASONS = {
    'dataset_frozen':'本次棋盘样本已封存，可反复求解。采集新样本请返回测量页后重新进入双目标定。',
    'detection_failed':'左右画面都需要完整识别棋盘格。',
    'board_too_small':'棋盘格在画面中太小，请靠近一些。',
    'insufficient_observations':'正在积累有效检测，请继续保持静止。',
    'settling':'已识别棋盘格，正在确认持续静止。',
    'moving':'检测到角点移动，请固定棋盘格。',
    'corner_order_jump':'角点顺序发生变化，正在重新确认。',
    'duplicate_pose':'这个姿态已经采样，请明显移动或倾斜棋盘格。',
    'waiting_interval':'已稳定，等待自动采样间隔。',
    'auto_disabled':'自动采样已在配置中关闭；可使用手动采样。',
    'auto_captured':'自动采样成功！保持不动不会重复采样，请换一个姿态。',
    'manual_captured':'手动采样成功。重复姿态不增加标定覆盖范围。',
    'capture_failed':'保存采样图片失败，样本未计数。请检查磁盘与目录权限。',
    'invalid_corners':'角点数据异常，正在重新检测。',
    'invalid_timestamp':'观测时间异常，等待下一次有效检测。',
    'duplicate_observation':'等待新的观测数据。', 'ready':'条件满足，可以采样。'}


def calibration_view(calibrator, *, notice='', options=None, active_file=None, active_model=None, focus=False):
    cur = calibrator.current or {}
    def number(key, unit=''):
        value = cur.get(key)
        return '—' if value is None else f'{float(value):.2f}{unit}'
    dataset = calibrator.dataset if options is not None else None
    count = len(dataset.aligned_right) if dataset is not None else len(calibrator.samples)
    ready = calibrator.can_solve()
    progress = cur.get('stability_progress', 0)
    progress = min(1., max(0., float(progress))) if math.isfinite(float(progress)) else 0.
    details = [f'自动采样：{"开启" if calibrator.auto_capture else "关闭"}',
        f'有效双目检测频率：{number("effective_detection_hz", " Hz")}；标定循环：{number("calibration_loop_hz", " Hz")}',
        f'检测耗时 左 / 右：{number("detector_left_ms", " ms")} / {number("detector_right_ms", " ms")}',
        f'角点运动 左 / 右：{number("motion_left_px", " px")} / {number("motion_right_px", " px")}',
        f'持续漂移 左 / 右：{number("drift_left_px", " px")} / {number("drift_right_px", " px")}',
        f'静止观测：{number("stable_dwell_s", " s")}；有效次数：{cur.get("stability_observations", 0)}',
        f'面积比例 左 / 右：{number("area_ratio_left")} / {number("area_ratio_right")}',
        f'姿态距离：{number("pose_distance")}；最小多样性：{calibrator.diversity_threshold:g}',
        f'间隔剩余：{number("interval_remaining_s", " s")}；稳定性重置：{cur.get("stability_reset_reason") or "无"}',
        f'覆盖评分：{calibrator.readiness():.0f}/100（启发式，不是精度保证）',
        f'原始状态：{cur.get("capture_reason", "detection_failed")}', str(cur.get('capture_error') or '')]
    hint = CAPTURE_REASONS.get(cur.get('capture_reason'), '让完整棋盘格出现在左右画面，保持静止以自动采样。')
    last=getattr(calibrator,'last_capture_notice','')
    now=getattr(calibrator,'_current_timestamp',None)
    until=getattr(calibrator,'_notice_until',None)
    if isinstance(last,str) and last and now is not None and until is not None and now<=until:
        recent=('手动采样成功，但姿态高度重复；已保留强制采样。' if 'DUPLICATE WARNING' in last else
                '采样图片保存失败：'+last if last.startswith('CAPTURE FAILED') else
                f'{"手动" if last.startswith("MANUAL") else "自动"}采样成功，当前共 {count} 对。')
        notice='\n'.join(x for x in (notice,recent) if x)
    candidate = None
    if options is not None:
        model, _, preview = options
        candidate = calibrator.results.get((model, 0))
        details.insert(0, f'当前运行标定：{MODEL_LABELS.get(active_model, "")} {active_file or "无"}')
        details.insert(1, f'棋盘采样：{dataset.path if dataset else "首次计算时封存"}')
        for key, label in MODEL_LABELS.items():
            item = calibrator.results.get((key, 0))
            failure = calibrator.failures.get((key, 0))
            if item:
                quality = item['quality']
                report = quality.get('holdout', {}).get('framing', {}).get('0', {})
                p95 = report.get('epipolar_px', {}).get('p95')
                split = f'留出极线 P95 {p95:.2f}px' if p95 is not None else quality['holdout_status']
                bad = [item['mapping'][side]['invalid_grid_count'] for side in ('left', 'right')]
                details.append(f'{label}：RMS {item["stereo_rms"]:.3f}px｜{split}｜逆解失效网格 左/右 {bad[0]}/{bad[1]}')
                details.append(f'  NPZ {item["path"]}｜报告 {item["report_path"]}')
            if failure:
                details.append(f'{label}：最近求解失败 {failure}')
        hint += ' 棋盘采样可用于重算。启用运行标定后即可测量。'
        if preview and not candidate:
            hint += ' 暂无所选模型的矫正图，当前显示原始画面。'
    actions = [Action(ord(' '), '手动采样', dataset is None and bool(cur.get('valid') and cur.get('good_area'))),
               Action(ord('r'), '计算所选方案' if options is not None else '计算标定', ready)]
    if options is not None:
        actions.extend([Action(ord('a'), '启用所选标定', candidate is not None),
                        Action(ord('o'), '打开棋盘采样'), Action(ord('e'), '保存棋盘采样', ready)])
    actions.append(Action(ord('c'), '返回测量'))
    extra = [Action(ord('n'), '峰值对焦'), Action(ord('x'), '丢弃本次采样', dataset is None)]
    if options is not None:
        extra.extend([Action(ord('k'), '保存所选运行标定', candidate is not None),
                      Action(ord('j'), '记录固定棋盘位置', bool(cur.get('stable')))])
    return {'mode':'calibration', 'title':'双目标定 · 采集棋盘格',
        'summary':f'已采集 {count} / 目标 {calibrator.target_pairs}  ·  求解至少 {calibrator.min_pairs}  ·  自动采样 {"开启" if calibrator.auto_capture else "关闭"}',
        'hint':hint, 'frame':'1 放好棋盘 → 2 换姿态并静止 → 3 求解 → 4 启用方案' + (' · 峰值对焦已开' if focus else ''),
        'projection_options': options,
        'rows':[], 'details':'\n'.join(details), 'warnings':'', 'notice':notice,
        'record_status':f'左侧识别：{"成功" if cur.get("detected_left") else "未识别"}  /  右侧识别：{"成功" if cur.get("detected_right") else "未识别"}',
        'progress':progress*100,
        'actions': actions, 'extra_actions': extra}
