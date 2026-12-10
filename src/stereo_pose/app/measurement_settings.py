"""Desktop settings for the coordinate table and live measurement filter."""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from pathlib import Path

from stereo_pose.app.presentation import JOINT_NAMES
from stereo_pose.calibration.package import atomic_json
from stereo_pose.joints import DISPLAY_JOINTS


@dataclass
class MeasurementSettings:
    display_joints: list[str]
    smoothing_enabled: bool
    window_s: float

    def save(self, config_path):
        path = Path(config_path)
        data = json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
        data.setdefault('readout', {})['display_joints'] = self.display_joints
        data.setdefault('smoothing', {}).update(enabled=self.smoothing_enabled, window_s=self.window_s)
        atomic_json(path, data)


def edit_measurement_settings(desktop, selected, defaults, enabled, window_s):
    tk, ttk = desktop.tk, desktop.ttk
    page = desktop.open_page()
    page.columnconfigure(0, weight=1)
    page.rowconfigure(3, weight=1)
    ttk.Label(page, text='测量点与平滑', style='Title.TLabel').grid(row=0, sticky='w')
    joints = ttk.LabelFrame(page, text='坐标表显示', padding=(10, 4))
    joints.grid(row=1, sticky='ew', pady=(8, 6))
    # Place the 17 model points and the derived midpoint in six short rows.
    checks = {}
    for index, name in enumerate(DISPLAY_JOINTS):
        variable = tk.BooleanVar(value=name in selected)
        checks[name] = variable
        row, column = divmod(index, 3)
        ttk.Checkbutton(joints, text=JOINT_NAMES[name], variable=variable).grid(
            row=row, column=column, sticky='w', padx=(0, 10))
    presets = ttk.Frame(joints)
    presets.grid(row=6, column=0, columnspan=3, sticky='w', pady=(3, 0))

    def select(names):
        for name, variable in checks.items():
            variable.set(name in names)

    for label, names in (('默认', defaults), ('全选', DISPLAY_JOINTS), ('清空', ())):
        ttk.Button(presets, text=label, command=lambda names=names: select(names)).pack(side='left', padx=(0, 5))

    smoothing = ttk.LabelFrame(page, text='坐标平滑', padding=(10, 4))
    smoothing.grid(row=2, sticky='ew')
    filtering = tk.BooleanVar(value=enabled)
    duration = tk.StringVar(value=f'{window_s:g}')
    ttk.Checkbutton(smoothing, text='启用平滑', variable=filtering).grid(row=0, column=0, sticky='w')
    ttk.Label(smoothing, text='窗口（秒）').grid(row=0, column=1, sticky='w', padx=(12, 4))
    ttk.Entry(smoothing, textvariable=duration, width=7).grid(row=0, column=2)
    ttk.Label(smoothing, text='默认 0.5 秒。时间越长，跟随动作越慢。填 0 使用自适应平滑。',
              wraplength=405).grid(row=1, column=0, columnspan=3, sticky='w')

    footer = ttk.Frame(page)
    footer.grid(row=4, sticky='ew')
    footer.columnconfigure(0, weight=1)
    feedback = ttk.Label(page)
    feedback.grid(row=3, sticky='nw', pady=(4, 0))
    result = None
    finished = False

    def apply():
        nonlocal result, finished
        try:
            seconds = float(duration.get().strip())
        except ValueError:
            seconds = math.nan
        if not math.isfinite(seconds) or seconds < 0:
            feedback.configure(text='请填写大于或等于 0 的秒数。')
            return
        result = MeasurementSettings([name for name in DISPLAY_JOINTS if checks[name].get()],
                                     filtering.get(), seconds)
        finished = True

    def cancel():
        nonlocal finished
        finished = True

    ttk.Button(footer, text='返回测量', command=cancel).grid(row=0, column=1, padx=8)
    ttk.Button(footer, text='保存并应用', style='Accent.TButton', command=apply).grid(row=0, column=2)
    try:
        while not finished and not desktop.closed:
            desktop.pump_preview(None, draw=False)
            time.sleep(.012)
        return result
    finally:
        desktop.close_page(page)
