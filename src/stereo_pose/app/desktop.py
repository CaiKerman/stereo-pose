"""Tk desktop shell and resizable OpenCV compatibility display."""
from __future__ import annotations

import base64
import os
import sys
import subprocess
import time
from pathlib import Path
from collections import deque

import cv2

from stereo_pose.app.presentation import PendingAction, fit_size, initial_size


HELP = '''相机与实时测量
选择两台独立相机或一台并排双目模组。遮住一侧镜头，核对左右预览。
使用「程序 → 更换相机」返回设备选择。拖动画面与下方表格之间的分隔条可调整比例。
「测量设置 → 测量点与平滑」可设置坐标表项目和时间窗口。默认使用过去 0.5 秒有效坐标的中位数。
只有状态为「有效」的坐标可用于测量。双眼中点取两个眼点的几何中点。

双目标定
让完整棋盘同时出现在左右画面中。每换一个明显不同的姿态，保持静止，程序自动采样。
「打开棋盘采样」和「保存棋盘采样」用于保留角点观测，之后可用同一批数据比较投影模型。
选择投影模型并点击「计算所选方案」，然后「启用所选标定」。标定内的「返回测量」回到测量页。

坐标与原点
「只改原点」使用一个图码参考点，保持现有轴向。
「完整坐标系」至少使用三个不共线、具有实测 XYZ 的图码特征点。
坐标设置会冻结当前左右画面。「保存坐标系并启用」把双目标定、原点和轴向一起存入用户数据。
下次启动会恢复上次启用的文件。也可从测量页「读取运行标定」选择另一份档案。
默认相机中点的 +Z 向上依赖相机水平正立安装。

录制
在测量页开始、停止录制后，点击「保存录制」将本次坐标记录存入用户数据。
'''


def desktop_available():
    return os.name == 'nt' or sys.platform == 'darwin' or bool(os.environ.get('DISPLAY'))


def enable_dpi_awareness():
    if os.name != 'nt':
        return
    try:
        import ctypes
        # Must precede the first Tk/HighGUI window. Ignore an already-set context.
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        pass


def work_area(root=None):
    if os.name == 'nt':
        try:
            import ctypes
            from ctypes import wintypes
            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(rect), 0):
                return rect.right-rect.left, rect.bottom-rect.top
        except (AttributeError, OSError):
            pass
    if root is not None:
        return root.winfo_screenwidth(), root.winfo_screenheight()
    return 1280, 720


def configure_fonts(root):
    from tkinter import font
    families={str(name).lower():str(name) for name in font.families(root)}
    preferred=('Microsoft YaHei UI','Microsoft YaHei','PingFang SC','Noto Sans CJK SC',
               'WenQuanYi Zen Hei','WenQuanYi Bitmap Song')
    family=next((families[name.lower()] for name in preferred if name.lower() in families),None)
    if family is not None:
        for name in ('TkDefaultFont','TkTextFont','TkMenuFont','TkHeadingFont'):
            font.nametofont(name,root=root).configure(family=family)
    heading=font.nametofont('TkDefaultFont',root=root).copy()
    heading.configure(size=16,weight='bold')
    return heading


def configure_highgui(name, shape):
    """Make compatibility/picker windows resizable without opening tests' GUI."""
    if not desktop_available():
        return False
    enable_dpi_awareness()
    cv2.namedWindow(name, cv2.WINDOW_NORMAL | cv2.WINDOW_KEEPRATIO)
    width, height = initial_size(*work_area())
    width, height = fit_size((shape[1], shape[0]), (width, height))
    cv2.resizeWindow(name, width, height)
    return True


class HighGuiDisplay:
    native = False
    def __init__(self, name='Stereo Pose 3D'):
        self.name = name
        self.initialized = False
        self.check_close = False

    def show(self, canvas, *, pair=None, view=None):
        if not self.initialized:
            self.check_close = configure_highgui(self.name, canvas.shape)
            self.initialized = True
        cv2.imshow(self.name, canvas)
        key = cv2.waitKey(1) & 0xff
        if self.check_close:
            try:
                if cv2.getWindowProperty(self.name, cv2.WND_PROP_VISIBLE) < 1:
                    return ord('q')
            except cv2.error:
                return ord('q')
        return key

    def notify(self, message):
        print('[ui]', message)

    def close(self):
        if self.initialized:
            try:
                cv2.destroyWindow(self.name)
            except cv2.error:
                pass


def encode_tk_png(frame):
    """Encode OpenCV BGR preview to portable PNG bytes for Tk PhotoImage.

    Base64-encoded PNG avoids the binary PPM path that may render blank with
    some Windows/Tk builds; no third-party GUI dependencies are needed.
    """
    ok, encoded = cv2.imencode('.png', frame, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    if not ok:
        raise RuntimeError('could not encode camera preview as PNG')
    return base64.b64encode(encoded.tobytes())


def focus_peaking(image):
    """Highlight fine high-contrast edges on a display copy for manual focus."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    high_frequency = cv2.Laplacian(gray, cv2.CV_16S, ksize=3)
    edges = cv2.convertScaleAbs(high_frequency) >= 54
    preview = image.copy()
    preview[edges] = (0, 175, 255)
    return preview


def ellipsize(text, width, measure):
    if width <= 0:
        return ""
    if measure(text) <= width:
        return text
    if measure("…") > width:
        return ""
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if measure(text[:middle] + "…") <= width:
            low = middle
        else:
            high = middle - 1
    return text[:low].rstrip() + "…"


class ImagePair:
    """Aspect-preserving live/frozen pair; only display copies are resized."""
    def __init__(self, parent, tk, ttk):
        self.tk = tk
        # Without a requested height the video pane can start at 1 pixel on
        # Windows Tk, even though the image renderer receives live frames.
        self.frame = ttk.Frame(parent, height=180)
        self.images = None
        self.peaking = False
        self.photos = [None, None]
        self.rendered_bounds = [None, None]
        self.cells = []
        self.labels = []
        for name in ['左相机 / LEFT', '右相机 / RIGHT']:
            cell = ttk.Frame(self.frame)
            cell.pack_propagate(False)
            ttk.Label(cell, text=name).pack(anchor='w', padx=8, pady=(4,0))
            label = tk.Label(cell, background='#101827', borderwidth=0)
            label.pack(fill='both', expand=True)
            self.cells.append(cell)
            self.labels.append(label)
            index = len(self.labels) - 1
            label.bind('<Configure>', lambda event, i=index: self._on_label_resize(i, event))
        self.frame.bind('<Configure>', self._reflow)

    def _reflow(self, event=None):
        wide = self.frame.winfo_width() >= 760 * self.frame.winfo_fpixels('1i') / 96
        for i, cell in enumerate(self.cells):
            cell.grid(row=0 if wide else i, column=i if wide else 0, sticky='nsew', padx=2)
        for i in range(2):
            self.frame.columnconfigure(i, weight=1 if wide or i==0 else 0)
            self.frame.rowconfigure(i, weight=1 if not wide or i==0 else 0)
        if self.images is not None:
            self.render(self.images)

    def _on_label_resize(self, index, event):
        # Parent layout can complete before the video label has real dimensions.
        # Draw the latest image as soon as the label becomes visible.
        bounds = (event.width, event.height)
        if self.images is not None and min(bounds) >= 2 and bounds != self.rendered_bounds[index]:
            self._render_one(index, self.images[index])

    def _render_one(self, index, image):
        label = self.labels[index]
        bounds = (label.winfo_width(), label.winfo_height())
        if min(bounds) < 2:
            return
        if image is None:
            label.configure(image='')
            self.photos[index] = None
            self.rendered_bounds[index] = bounds
            return
        size = fit_size((image.shape[1], image.shape[0]), bounds)
        scaled = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
        if self.peaking:
            scaled = focus_peaking(scaled)
        photo = self.tk.PhotoImage(master=label, data=encode_tk_png(scaled), format='png')
        label.configure(image=photo)
        self.photos[index] = photo  # Tk needs a live Python reference.
        self.rendered_bounds[index] = bounds

    def render(self, images):
        self.images = images
        for index, image in enumerate(images):
            self._render_one(index, image)


def scroll_text(parent, tk, ttk, *, editable=False):
    frame = ttk.Frame(parent)
    frame.rowconfigure(0,weight=1); frame.columnconfigure(0,weight=1)
    text = tk.Text(frame,wrap='word',height=6,borderwidth=0,padx=12,pady=10,
                   background='#f6f8fc',font='TkDefaultFont',state='normal' if editable else 'disabled')
    bar = ttk.Scrollbar(frame,orient='vertical',command=text.yview)
    text.configure(yscrollcommand=bar.set)
    text.grid(row=0,column=0,sticky='nsew');bar.grid(row=0,column=1,sticky='ns')
    return frame,text


def set_text(widget, value):
    if getattr(widget,'_last_value',None) == value:
        return
    widget.configure(state='normal');widget.delete('1.0','end');widget.insert('1.0',value)
    widget.configure(state='disabled');widget._last_value=value


class DesktopDisplay:
    native = True
    realtime_preview = True
    def __init__(self):
        import tkinter as tk
        from tkinter import ttk
        self.tk,self.ttk = tk,ttk
        self.root = tk.Tk()
        self.heading_font=configure_fonts(self.root)
        self.root.title('Stereo Pose · 双目三维测量')
        self.root.resizable(True,True)
        self.scale=max(.75,min(3.,self.root.winfo_fpixels('1i')/96))
        width,height = initial_size(*work_area(self.root),self.scale)
        self.root.geometry(f'{width}x{height}')
        self.root.minsize(min(round(520*self.scale),width),min(round(420*self.scale),height))
        self.closed = False
        self.root.protocol('WM_DELETE_WINDOW',self._request_close)
        self.pending = PendingAction()
        self.notice = ''
        self._preview_index = None
        self.preview_age_ms = None
        self._status_summary = ''
        self.mode = None
        self._preview_split_initialized = False
        self.button_signature = None
        self.menu_signature = None
        self.buttons = []
        style=ttk.Style(self.root)
        if 'clam' in style.theme_names():style.theme_use('clam')
        self.root.configure(background='#eef3f9')
        style.configure('TFrame',background='#eef3f9')
        style.configure('TLabel',background='#eef3f9',foreground='#172b45')
        style.configure('TButton',padding=(12,7),background='#ffffff',foreground='#172b45',borderwidth=1)
        style.map('TButton',background=[('active','#e2ecfb')],foreground=[('disabled','#7e8da1')])
        style.configure('Accent.TButton',background='#2563b8',foreground='#ffffff')
        style.map('Accent.TButton',background=[('disabled','#e4eaf3'),('active','#1c4d94')],foreground=[('disabled','#7e8da1')])
        style.configure('TNotebook',background='#eef3f9',borderwidth=0)
        style.configure('TNotebook.Tab',padding=(12,6),background='#e2eaf4')
        style.map('TNotebook.Tab',background=[('selected','#ffffff')])
        style.configure('Title.TLabel',font=self.heading_font)
        style.configure('Treeview',rowheight=int(self.root.winfo_fpixels('1p')*22))
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        self.dashboard = ttk.Frame(self.root)
        self.dashboard.grid(row=0, column=0, sticky='nsew')
        self.dashboard.columnconfigure(0, weight=1)
        self.dashboard.rowconfigure(3, weight=1)
        self.header=ttk.Frame(self.dashboard,padding=(16,10))
        self.header.grid(row=0,column=0,sticky='ew');self.header.columnconfigure(0,weight=1)
        self.title=ttk.Label(self.header,style='Title.TLabel');self.title.grid(row=0,column=0,sticky='w')
        self.summary=ttk.Label(self.header);self.summary.grid(row=1,column=0,sticky='w',pady=(4,0))
        self.calibration_controls = True
        self.projection_bar = ttk.Frame(self.header)
        self.projection_bar.grid(row=2, column=0, sticky='w', pady=(5, 0))
        from stereo_pose.geometry.projection import MODEL_LABELS
        self.model_options = tuple(MODEL_LABELS)
        self.model_box = ttk.Combobox(self.projection_bar, values=tuple(MODEL_LABELS.values()),
                                     state='readonly', width=10)
        self.framing_box = ttk.Combobox(self.projection_bar, values=('裁切取满', '保留视野'),
                                       state='readonly', width=10)
        self.preview_box = ttk.Combobox(self.projection_bar, values=('原始完整画面', '矫正预览'),
                                       state='readonly', width=13)
        for column, (label, box) in enumerate(zip(('投影模型', '矫正取景', '预览'),
                                                 (self.model_box, self.framing_box, self.preview_box))):
            ttk.Label(self.projection_bar, text=label).grid(row=0, column=column * 2, padx=(0, 4))
            box.grid(row=0, column=column * 2 + 1, padx=(0, 8))
            box.current(0)
        self.projection_bar.grid_remove()
        self.toolbar=ttk.Frame(self.dashboard,padding=(12,0));self.toolbar.grid(row=1,column=0,sticky='ew')
        self.toolbar.bind('<Configure>',self._wrap_buttons)
        self.info=ttk.Label(self.dashboard,padding=(16,8),wraplength=900,justify='left')
        self.info.grid(row=2,column=0,sticky='ew')
        self.panes=ttk.Panedwindow(self.dashboard,orient='vertical')
        self.panes.grid(row=3,column=0,sticky='nsew',padx=12)
        self.pair=ImagePair(self.panes,tk,ttk);self.panes.add(self.pair.frame,weight=3)
        self.tabs=ttk.Notebook(self.panes);self.panes.add(self.tabs,weight=2)
        table=ttk.Frame(self.tabs);table.rowconfigure(1,weight=1);table.columnconfigure(0,weight=1)
        self.frame_label=ttk.Label(table,padding=(8,6),wraplength=900)
        self.frame_label.grid(row=0,column=0,columnspan=2,sticky='ew')
        self.tree=ttk.Treeview(table,columns=('joint','x','y','z','state','reason'),show='headings',height=6)
        for name,label,w in [('joint','测量点',120),('x','X / mm',90),('y','Y / mm',90),('z','Z / mm',90),('state','状态',150),('reason','说明',220)]:
            self.tree.heading(name,text=label);self.tree.column(name,width=w,minwidth=60,stretch=True)
        self.tree.tag_configure('bad',foreground='#9a5e00');self.tree.tag_configure('ok',foreground='#12633b')
        self.tree.grid(row=1,column=0,sticky='nsew')
        vs=ttk.Scrollbar(table,orient='vertical',command=self.tree.yview);vs.grid(row=1,column=1,sticky='ns')
        hs=ttk.Scrollbar(table,orient='horizontal',command=self.tree.xview);hs.grid(row=2,column=0,sticky='ew')
        self.tree.configure(yscrollcommand=vs.set,xscrollcommand=hs.set)
        self.table_scrollbars=(vs,hs)
        self.calibration_help,calibration_help_text=scroll_text(table,tk,ttk)
        set_text(calibration_help_text,
            '① 完整棋盘格同时出现在左右画面，保持静止，等待自动采样。\n\n'
            '② 采样成功后，明显移动或倾斜棋盘格，再保持静止。\n\n'
            '③ 样本足够后点击「计算标定」。覆盖不同位置、距离和角度。\n\n'
            '手动采样保留强制采样能力；重复姿态会提示。返回测量不会替换已有标定。\n'
            '具体检测频率、角点运动及阻塞原因可在「详细诊断」中查看。')
        details,self.detail_text=scroll_text(self.tabs,tk,ttk)
        help_frame,self.help_text=scroll_text(self.tabs,tk,ttk);set_text(self.help_text,HELP)
        self.tabs.add(table,text='实时坐标');self.tabs.add(details,text='详细诊断');self.tabs.add(help_frame,text='使用帮助')
        from tkinter import font
        self.status_font = font.nametofont('TkDefaultFont', root=self.root)
        bottom_height = self.status_font.metrics('linespace') + round(16 * self.scale)
        self.bottom = ttk.Frame(self.dashboard, height=bottom_height, padding=(16, 0))
        self.bottom.grid(row=4, column=0, sticky='ew')
        self.bottom.grid_propagate(False)
        self.bottom.columnconfigure(0, weight=1)
        self.bottom.rowconfigure(0, weight=1)
        self.status = ttk.Label(self.bottom, font=self.status_font, anchor='w')
        self.status.grid(row=0, column=0, sticky='nsew')
        self.status.bind('<Configure>', self._refresh_status)
        self.progress = ttk.Progressbar(self.bottom, maximum=100, length=140)
        self.progress.grid(row=0, column=1, padx=(8, 0))
        self.menu = tk.Menu(self.root)
        self.program = tk.Menu(self.menu, tearoff=False)
        self.settings = tk.Menu(self.menu, tearoff=False)
        self.advanced = tk.Menu(self.menu, tearoff=False)
        self.program.add_command(label='更换相机', state='disabled', command=lambda: self.pending.offer(ord('z')))
        self.program.add_command(label='退出软件', command=self._request_close)
        self.menu.add_cascade(label='程序', menu=self.program)
        self.menu.add_cascade(label='测量设置', menu=self.settings, state='disabled')
        self.menu.add_cascade(label='高级工具', menu=self.advanced, state='disabled')
        self.menu.add_command(label='使用帮助', command=lambda: self.tabs.select(2), state='disabled')
        self.root.configure(menu=self.menu)
        self.root.bind('<Configure>', self._wrap_info)
        self.root.update_idletasks()
        # Initial sash placement is deferred until the first real frame: Tk can
        # replace an eager sash position during native window layout.

    def _initialize_preview_split(self):
        """Allocate visible height to the cameras after native layout settles.

        Run once only; subsequent splitter changes belong to the operator.
        Both the camera view and the data table remain resizable.
        """
        if self._preview_split_initialized:
            return
        pane_height = self.panes.winfo_height()
        if pane_height < 180:
            return
        try:
            self.panes.sashpos(0, int(pane_height * .52))
            self.root.update_idletasks()
            self._preview_split_initialized = True
        except self.tk.TclError:
            pass

    def _request_close(self):
        self.closed = True
        self.root.withdraw()

    def open_page(self):
        self.pending.configure('operator_page', [])
        self.program.entryconfigure(0, state='disabled')
        for entry in ('测量设置', '高级工具', '使用帮助'):
            self.menu.entryconfigure(entry, state='disabled')
        self.dashboard.grid_remove()
        page = self.ttk.Frame(self.root, padding=16)
        page.grid(row=0, column=0, sticky='nsew')
        return page

    def close_page(self, page):
        page.destroy()
        self.dashboard.grid()

    def choose_cameras(self, camera, notice=''):
        from stereo_pose.app.camera_page import CameraPage

        picker = CameraPage(self, camera, notice)
        try:
            return picker.run()
        finally:
            self.close_page(picker.frame)

    def show_starting(self):
        self.pending.configure('starting', [])
        self.title.configure(text='正在启动实时测量')
        self.summary.configure(text='正在连接相机并加载人体姿态模型…')
        self.info.configure(text='')
        self.frame_label.configure(text='')
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.projection_bar.grid_remove()
        self.pair.render((None, None))
        self._preview_index = None
        self.preview_age_ms = None
        self.pair.peaking = False
        self.progress.grid_remove()
        self._status_summary = ''
        self._refresh_status()
        self._actions({'actions': [], 'extra_actions': []})
        self.pump_preview(None, draw=False)

    def edit_measurement_settings(self, selected, defaults, enabled, window_s):
        from stereo_pose.app.measurement_settings import edit_measurement_settings

        return edit_measurement_settings(self, selected, defaults, enabled, window_s)

    def _wrap_info(self,event=None):
        width=max(200,self.root.winfo_width()-40)
        self.info.configure(wraplength=width)
        self.frame_label.configure(wraplength=width)

    def _wrap_buttons(self,event=None):
        available=max(1,self.toolbar.winfo_width()-24)
        x=0;row=0;col=0
        for button in self.buttons:
            width=button.winfo_reqwidth()+8
            if x and x+width>available:row+=1;col=0;x=0
            button.grid(row=row,column=col,sticky='w',padx=4,pady=3)
            x+=width;col+=1

    def _command(self,key):
        if key == ord('q'):
            self._request_close()
            return
        if key==ord('m'):
            self.tabs.select(1)
        if key==ord('x'):
            from tkinter import messagebox
            if not messagebox.askyesno('丢弃本次采样','确认丢弃当前采集会话的图片和样本？已有标定文件不受影响。',parent=self.root):return
        self.pending.offer(key)

    def _actions(self, view):
        actions = view['actions']
        signature = tuple((a.key, a.label, a.enabled) for a in actions)
        if signature != self.button_signature:
            if self.button_signature is None or [a.key for a in actions] != [old[0] for old in self.button_signature]:
                for button in self.buttons:
                    button.destroy()
                self.buttons = [
                    self.ttk.Button(self.toolbar, style='Accent.TButton' if action.key in (ord('w'), ord('r')) else 'TButton',
                                    command=lambda key=action.key: self._command(key))
                    for action in actions
                ]
            for action, button in zip(actions, self.buttons):
                button.configure(text=action.label, state='normal' if action.enabled else 'disabled')
            self.button_signature = signature
            self._wrap_buttons()
        advanced = tuple(view['extra_actions'])
        settings = tuple(view.get('setting_actions', ()))
        if (advanced, settings) != self.menu_signature:
            for menu, menu_actions in ((self.advanced, advanced), (self.settings, settings)):
                menu.delete(0, 'end')
                for action in menu_actions:
                    menu.add_command(label=action.label, state='normal' if action.enabled else 'disabled',
                                     command=lambda key=action.key: self._command(key))
            self.menu_signature = advanced, settings
        self.program.entryconfigure(0, state='normal' if view.get('mode') == 'tracking' else 'disabled')
        for entry, available in (('测量设置', settings), ('高级工具', advanced), ('使用帮助', view.get('mode'))):
            self.menu.entryconfigure(entry, state='normal' if available else 'disabled')

    def show(self,canvas=None,*,pair,view):
        if self.closed:return ord('q')
        self.pending.configure(view['mode'], [*view['actions'], *view['extra_actions'],
                                              *view.get('setting_actions', ()), *view.get('program_actions', ())])
        self._actions(view)
        if view['mode']!=self.mode:
            self.mode=view['mode'];self.tabs.select(0)
            calibration=self.mode=='calibration'
            self.tabs.tab(0,text='采样指导' if calibration else '实时坐标')
            if calibration:
                self.tree.grid_remove()
                for bar in self.table_scrollbars:bar.grid_remove()
                self.calibration_help.grid(row=1,column=0,sticky='nsew')
            else:
                self.calibration_help.grid_remove();self.tree.grid()
                for bar in self.table_scrollbars:bar.grid()
        if view.get('projection_options') is None:
            self.projection_bar.grid_remove()
        else:
            self.projection_bar.grid()
        self.title.configure(text=view['title']);self.summary.configure(text=view['summary'])
        self.info.configure(text=view['hint']);self.frame_label.configure(text=view['frame'])
        notices = [text for text in (self.notice, view.get('notice', ''), view['warnings']) if text]
        record_status = view['record_status']
        short_status = record_status.split(' | ', 1)[0]
        self._status_summary = {'REC ON': '正在录制', 'REC OFF': '未录制'}.get(short_status, short_status)
        if notices:
            self._status_summary += '  ·  ' + ' '.join(notices[0].splitlines()[0].split())
        if view['progress'] is None:
            self.progress.grid_remove()
        else:
            self.progress.grid()
            self.progress.configure(value=view['progress'])
        self._refresh_status()
        set_text(self.detail_text, '\n'.join([record_status, *notices, view['details']]))
        cells=view['rows']
        children=self.tree.get_children()
        while len(children)<len(cells):
            self.tree.insert('','end');children=self.tree.get_children()
        for item,values in zip(children,cells):self.tree.item(item,values=values,tags=('ok' if values[4]=='有效' else 'bad',))
        for item in children[len(cells):]:self.tree.delete(item)
        if pair is not None:
            self.pair.render(pair)
        try:
            self.root.update()
            self._initialize_preview_split()
        except self.tk.TclError:self.closed=True
        return ord('q') if self.closed else self.pending.take()

    def _refresh_status(self, event=None):
        width = self.status.winfo_width()
        self.status.configure(text=ellipsize(self._status_summary, width, self.status_font.measure))

    def pump_preview(self, packet, *, draw=True, transform=None):
        """Run Tk on its owning thread while capture and measurement work independently."""
        if self.closed:
            return
        try:
            if draw and packet is not None and packet.index != self._preview_index:
                images = (packet.left, packet.right)
                self.pair.render(transform(images) if transform else images)
                self._preview_index = packet.index
                stamp = packet.timing.get("host_midpoint_perf_ns")
                self.preview_age_ms = None if stamp is None else max(0, (time.perf_counter_ns()-stamp)/1e6)
            self.root.update()
            self._initialize_preview_split()
        except self.tk.TclError:
            self.closed = True

    def toggle_focus(self):
        self.pair.peaking = not self.pair.peaking
        self._preview_index = None
        return self.pair.peaking

    def choose_archive_name(self, title, initial):
        from tkinter import simpledialog
        return simpledialog.askstring(title, '名称（子文件夹会自动加上日期与时间）',
                                      initialvalue=initial, parent=self.root)

    def open_user_folder(self, path):
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        if os.name == 'nt':
            os.startfile(path)
        else:
            subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', str(path)])

    def projection_options(self):
        return (self.model_options[self.model_box.current()], self.framing_box.current(),
                bool(self.preview_box.current()))

    def choose_observation_file(self, initialdir):
        from tkinter import filedialog
        return filedialog.askopenfilename(parent=self.root, initialdir=str(initialdir),
            title='打开棋盘采样以重新计算标定',
            filetypes=[('棋盘采样档案', ('棋盘观测.npz', 'observations.npz')), ('所有 NPZ 档案', '*.npz')])

    def edit_camera_settings(self, modes):
        from stereo_pose.calibration.camera_settings import MANUAL_FIELDS
        frame = self.open_page()
        self.ttk.Label(frame, text='相机输出设置', style='Title.TLabel').grid(row=0, column=0, columnspan=3, sticky='w')
        self.ttk.Label(frame, text='请在相机本机核对。无法确认的字段留空。').grid(
            row=1, column=0, columnspan=3, sticky='w', pady=(4, 8))
        fields = {}
        inputs = (('left', '双目模组'),) if 'side_by_side' in modes else (('left', '左相机'), ('right', '右相机'))
        for col, (side, label) in enumerate(inputs, 1):
            mode = modes[side]
            self.ttk.Label(frame, text=f'{label} #{mode["index"]}｜{mode["reported_size"]}').grid(row=2, column=col)
            fields[str(mode['index'])] = entries = {}
            for row, key in enumerate(MANUAL_FIELDS, 3):
                variable = self.tk.StringVar(value=mode['operator_confirmed'][key] or '')
                self.ttk.Entry(frame, textvariable=variable, width=22).grid(row=row, column=col, pady=2)
                entries[key] = variable
        for row, label in enumerate(('设备标识', 'Webcam FOV 档', 'EIS 状态', '固件版本', '成像模式'), 3):
            self.ttk.Label(frame, text=label).grid(row=row, column=0, sticky='w', padx=(0, 8))
        result = None
        finished = False

        def save():
            nonlocal result, finished
            result = {i: {k: v.get().strip() for k, v in entries.items()} for i, entries in fields.items()}
            finished = True

        def cancel():
            nonlocal finished
            finished = True

        self.ttk.Button(frame, text='保存记录', command=save).grid(row=8, column=1, pady=(8, 0))
        self.ttk.Button(frame, text='返回测量', command=cancel).grid(row=8, column=2, pady=(8, 0))
        try:
            while not finished and not self.closed:
                self.pump_preview(None, draw=False)
                time.sleep(.012)
            return result
        finally:
            self.close_page(frame)

    def save_calibration_file(self, current):
        """Choose a location for a byte-identical backup of the active NPZ."""
        from tkinter import filedialog
        p=Path(current)
        picked=filedialog.asksaveasfilename(
            parent=self.root,
            title='另存运行标定（含已设置的坐标系与原点）',
            initialdir=str(p.parent),
            initialfile=p.stem+'_backup.npz',
            defaultextension='.npz',
            filetypes=[('运行标定档案', '*.npz')],
        )
        return picked or None

    def confirm_npz_overwrite(self, path):
        from tkinter import messagebox
        return messagebox.askyesno(
            '确认覆盖已有 NPZ',
            f'目标文件已存在：\n{path}\n\n覆盖后旧文件内容将丢失。确定覆盖吗？',
            parent=self.root,
        )

    def choose_calibration_file(self, initialdir=None):
        """Choose an existing NPZ; file validation and activation live in runner."""
        from tkinter import filedialog
        picked = filedialog.askopenfilename(
            parent=self.root,
            title='读取运行标定（同时恢复档案内的坐标系与原点）',
            initialdir=str(initialdir or Path.cwd()),
            filetypes=[('标定档案', '双目标定.npz'), ('所有 NPZ 档案', '*.npz')],
        )
        return picked or None

    def confirm_calibration_file(self, path, warnings=()):
        from tkinter import messagebox
        notes='\n'.join(str(x) for x in warnings)
        message=(
            f'准备加载双目标定文件：\n{path}\n\n'
            '必须确认当前 LEFT/RIGHT 对应原来同一对物理摄像头，'
            '且它们的安装位置和方向未改变。\n'
            '编号相同不代表安装一定相同。'
        )
        if notes:
            message+=f'\n\n需要注意：\n{notes}'
        message+='\n\n确认切换为这份标定并立即应用吗？'
        return messagebox.askyesno('确认加载 NPZ 标定',message,parent=self.root)

    def notify(self,message):
        self.notice=str(message)

    def close(self):
        self.closed=True
        try:self.root.destroy()
        except self.tk.TclError:pass


def create_display(mode='auto'):
    if mode=='auto':mode=os.environ.get('STEREO_POSE_UI','auto').lower()
    if mode not in ('auto','tk','opencv'):
        raise ValueError('ui mode must be auto, tk or opencv')
    if mode != 'opencv' and desktop_available():
        enable_dpi_awareness()
        display=DesktopDisplay.__new__(DesktopDisplay)
        try:
            DesktopDisplay.__init__(display)
            print('[ui] 中文桌面界面已启用。')
            return display
        except Exception as error:
            if hasattr(display,'root'):
                display.close()
            # Toolkit initialization only. Processing failures are never hidden.
            print(f'[ui] desktop unavailable ({error}); using resizable OpenCV compatibility view')
    return HighGuiDisplay()
