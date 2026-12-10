"""Camera selection inside the desktop window, with I/O off the Tk thread."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import cv2

from stereo_pose.app.desktop import ImagePair
from stereo_pose.capture.camera import SIDE_BY_SIDE, split_side_by_side
from stereo_pose.capture.selection import CameraChoice, discover_cameras, open_probe_camera, release_all


def _preview(handles, indexes, mode, swap):
    frames = {}
    for index in dict.fromkeys(indexes):
        cap = handles.get(index)
        if cap is not None:
            try:
                ok, frame = cap.read()
            except (cv2.error, OSError, RuntimeError) as error:
                print(f'[camera-pick] CAM {index}: {error}')
            else:
                if ok and frame is not None and frame.size:
                    frames[index] = frame
    if mode == SIDE_BY_SIDE:
        frame = frames.get(indexes[0])
        return split_side_by_side(frame, swap=swap) if frame is not None and frame.shape[1] >= 2 else (None, None)
    return tuple(frames.get(index) for index in indexes)


class CameraPage:
    def __init__(self, desktop, camera, notice=''):
        self.desktop = desktop
        self.camera = camera
        self.action = None
        self.indexes = []
        tk, ttk = desktop.tk, desktop.ttk
        self.frame = desktop.open_page()
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(3, weight=1)

        ttk.Label(self.frame, text='选择相机', style='Title.TLabel').grid(row=0, sticky='w', pady=(0, 5))
        ttk.Label(self.frame, text=notice or '选择输入方式和设备。遮住一侧镜头，核对左右预览。', wraplength=460,
                  justify='left').grid(row=1, sticky='w')
        controls = ttk.Frame(self.frame, padding=(0, 8))
        controls.grid(row=2, sticky='ew')
        self.mode = tk.StringVar(value=camera['mode'])
        self.swap = tk.BooleanVar(value=camera['side_by_side']['swap'])
        self.dual_radio = ttk.Radiobutton(controls, text='两台独立相机', variable=self.mode, value='dual',
                                         command=self._selection_changed)
        self.dual_radio.grid(row=0, column=0, columnspan=2, sticky='w')
        self.module_radio = ttk.Radiobutton(controls, text='单台并排双目', variable=self.mode, value=SIDE_BY_SIDE,
                                           command=self._selection_changed)
        self.module_radio.grid(row=0, column=2, columnspan=2, sticky='w')
        self.left_label = ttk.Label(controls, text='左相机')
        self.left_label.grid(row=1, column=0, sticky='w', padx=(0, 5), pady=6)
        self.left = ttk.Combobox(controls, state='disabled', width=11)
        self.left.grid(row=1, column=1, sticky='w', padx=(0, 12))
        self.right_label = ttk.Label(controls, text='右相机')
        self.right_label.grid(row=1, column=2, sticky='w', padx=(0, 5))
        self.right = ttk.Combobox(controls, state='disabled', width=11)
        self.right.grid(row=1, column=3, sticky='w')
        self.swap_button = ttk.Checkbutton(controls, text='交换左右画面', variable=self.swap,
                                           command=self._selection_changed)
        self.swap_button.grid(row=1, column=2, columnspan=2, sticky='w')
        for box in (self.left, self.right):
            box.bind('<<ComboboxSelected>>', self._selection_changed)

        self.pair = ImagePair(self.frame, tk, ttk)
        self.pair.frame.grid(row=3, sticky='nsew')
        self.status = ttk.Label(self.frame, padding=(0, 8), wraplength=460)
        self.status.grid(row=4, sticky='w')
        footer = ttk.Frame(self.frame)
        footer.grid(row=5, sticky='ew')
        footer.columnconfigure(1, weight=1)
        self.rescan = ttk.Button(footer, text='重新扫描', command=lambda: self._request('rescan'))
        self.rescan.grid(row=0, column=0, sticky='w')
        ttk.Button(footer, text='退出软件', command=desktop._request_close).grid(row=0, column=2, padx=8)
        self.start = ttk.Button(footer, text='进入测量', style='Accent.TButton',
                                command=lambda: self._request('start'))
        self.start.grid(row=0, column=3)
        self._selection_changed()

    def _request(self, action):
        self.action = action

    def _selection_changed(self, _event=None):
        module = self.mode.get() == SIDE_BY_SIDE
        self.left_label.configure(text='双目模组' if module else '左相机')
        for widget in (self.right_label, self.right):
            widget.grid_remove() if module else widget.grid()
        self.swap_button.grid() if module else self.swap_button.grid_remove()
        self.start.state(['disabled'])
        self.pair.render((None, None))

    def _select_devices(self, indexes, previous):
        self.indexes = indexes
        labels = [f'CAM {index}' for index in indexes]
        for box, preferred in zip((self.left, self.right), previous):
            box.configure(values=labels, state='readonly' if indexes else 'disabled')
            box.set(f'CAM {preferred}' if preferred in indexes else '')
        if len(indexes) == 1:
            self.left.current(0)
        self._selection_changed()

    def _selected(self):
        def camera_index(box):
            position = box.current()
            return self.indexes[position] if position >= 0 else None

        left = camera_index(self.left)
        mode = self.mode.get()
        right = left if mode == SIDE_BY_SIDE else camera_index(self.right)
        return (left, right), mode, bool(self.swap.get())

    def _wait(self, future, stop=None):
        while not future.done() and not self.desktop.closed:
            self.desktop.pump_preview(None, draw=False)
            time.sleep(.012)
        if self.desktop.closed and stop is not None:
            stop.set()
        return future.result()

    def run(self):
        chosen = self.camera['side_by_side']['index'] if self.mode.get() == SIDE_BY_SIDE else self.camera['left']
        previous = chosen, self.camera['right']
        selection = self.camera['selection']
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix='stereo-camera-picker') as worker:
            while not self.desktop.closed:
                self.action = None
                self._select_devices([], previous)
                self.status.configure(text='正在扫描摄像头…')
                self.rescan.state(['disabled'])
                stop = Event()
                probe = self._wait(worker.submit(
                    discover_cameras, selection['probe_max_index'],
                    lambda index: open_probe_camera(index, self.camera),
                    lambda cap: cap.read(), lambda cap: cap.release(),
                    first_frame_attempts=selection['first_frame_attempts'],
                    cancelled=stop.is_set,
                ), stop)
                try:
                    self._select_devices(probe.usable_indexes, previous)
                    self.rescan.state(['!disabled'])
                    while not self.desktop.closed and self.action != 'rescan':
                        selected = self._selected()
                        indexes, mode, swap = selected
                        self.desktop.pump_preview(None, draw=False)
                        if self.desktop.closed or self.action == 'rescan':
                            break
                        images = self._wait(worker.submit(_preview, probe.handles, indexes, mode, swap))
                        if self.desktop.closed or self.action == 'rescan':
                            break
                        if selected != self._selected():
                            self.action = None
                            continue
                        valid = all(image is not None for image in images) and (
                            mode == SIDE_BY_SIDE or indexes[0] != indexes[1])
                        self.pair.render(images)
                        self.start.state(['!disabled'] if valid else ['disabled'])
                        if not probe.usable_indexes:
                            status = '没有可用的相机。接好设备后点击「重新扫描」。'
                        elif valid:
                            status = '已得到两路画面。确认左右顺序后点击「进入测量」。'
                        elif mode != SIDE_BY_SIDE and len(probe.usable_indexes) == 1:
                            status = '只发现一路视频。若使用的是并排双目模组，请选「单台并排双目」。'
                        elif mode != SIDE_BY_SIDE and indexes[0] is not None and indexes[0] == indexes[1]:
                            status = '两台独立相机需要选择不同的编号。'
                        else:
                            status = '请选择设备，待两路预览都出现后确认。'
                        self.status.configure(text=status)
                        if self.action == 'start':
                            self.action = None
                            if valid and not self.desktop.closed:
                                return CameraChoice(*indexes, mode=mode, swap=swap)
                        time.sleep(.012)
                    previous = self._selected()[0]
                finally:
                    release_all(probe.handles, lambda cap: cap.release())
        return None
