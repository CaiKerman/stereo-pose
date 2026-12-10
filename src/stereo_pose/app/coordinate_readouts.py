"""Resizable coordinate tables for one or two currently displayed subjects."""
from __future__ import annotations


class CoordinateTable:
    def __init__(self, parent, ttk):
        self.frame = ttk.Frame(parent)
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(1, weight=1)
        # Size comes from the containing layout, not a table's requested width.
        self.frame.grid_propagate(False)

        self.heading = ttk.Frame(self.frame, padding=(4, 0))
        self.heading.grid(row=0, column=0, columnspan=2, sticky='ew')
        self.title = ttk.Label(self.heading)
        self.title.pack(side='left')

        columns = (
            ('joint', '测量点', 85, 52), ('x', 'X / mm', 66, 52),
            ('y', 'Y / mm', 66, 52), ('z', 'Z / mm', 66, 52),
            ('state', '状态', 110, 52), ('reason', '说明', 160, 70),
        )
        self.tree = ttk.Treeview(self.frame, columns=[item[0] for item in columns], show='headings', height=6)
        for key, label, width, minimum in columns:
            self.tree.heading(key, text=label)
            self.tree.column(key, width=width, minwidth=minimum)
        self.tree.tag_configure('bad', foreground='#9a5e00')
        self.tree.tag_configure('ok', foreground='#12633b')
        self.tree.grid(row=1, column=0, sticky='nsew')
        vertical = ttk.Scrollbar(self.frame, orient='vertical', command=self.tree.yview)
        vertical.grid(row=1, column=1, sticky='ns')
        horizontal = ttk.Scrollbar(self.frame, orient='horizontal', command=self.tree.xview)
        horizontal.grid(row=2, column=0, sticky='ew')
        self.tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        self._last_rows = None

    def show(self, title, rows):
        if title or len(self.heading.pack_slaves()) > 1:
            self.heading.grid()
        else:
            self.heading.grid_remove()
        if self.title.cget('text') != title:
            self.title.configure(text=title)
        if rows == self._last_rows:
            return
        items = list(self.tree.get_children())
        items.extend(self.tree.insert('', 'end') for _ in range(len(rows) - len(items)))
        for item, values in zip(items, rows):
            self.tree.item(item, values=values, tags=('ok' if values[4] == '有效' else 'bad',))
        for item in items[len(rows):]:
            self.tree.delete(item)
        self._last_rows = rows


class CoordinateReadouts:
    def __init__(self, parent, ttk, scale):
        self.frame = ttk.Frame(parent, height=180)
        self.frame.grid_propagate(False)
        self.primary = CoordinateTable(self.frame, ttk)
        self.secondary = CoordinateTable(self.frame, ttk)
        self.selector = ttk.Combobox(self.secondary.heading, state='readonly', width=8)
        self.selector.bind('<<ComboboxSelected>>', self._select_other)
        self.wide_threshold = round(720 * scale)
        self.stack_height = round(130 * scale)
        self.requested_secondary = None
        self._ids = ()
        self._split = False
        self._layout = None
        self.frame.bind('<Configure>', self._reflow)
        self._reflow()

    def _select_other(self, _event):
        index = self.selector.current()
        if index >= 0:
            self.requested_secondary = self._ids[index]
            self.secondary.show('正在切换…', [])

    def _reflow(self, _event=None):
        wide = (self.frame.winfo_width() >= self.wide_threshold or
                self.frame.winfo_height() < self.stack_height)
        layout = (self._split, wide)
        if layout == self._layout:
            return
        self._layout = layout
        self.frame.columnconfigure(0, weight=1, uniform='people')
        self.frame.columnconfigure(1, weight=int(self._split and wide), uniform='people' if self._split and wide else '')
        self.frame.rowconfigure(0, weight=1, uniform='people')
        self.frame.rowconfigure(1, weight=int(self._split and not wide), uniform='people' if self._split and not wide else '')
        self.primary.frame.grid(row=0, column=0, sticky='nsew')
        if self._split:
            self.secondary.frame.grid(row=0 if wide else 1, column=1 if wide else 0,
                                      sticky='nsew', padx=(8, 0) if wide else 0,
                                      pady=0 if wide else (5, 0))
        else:
            self.secondary.frame.grid_remove()

    def show(self, default_rows, people=(), other_ids=()):
        first = people[0] if people else None
        if first is None:
            self.primary.show('', default_rows)
        else:
            title = f'{first.person_id} 号 · 主测量'
            if not first.visible:
                title += ' · 暂未配对'
            self.primary.show(title, first.rows)

        self._split = len(people) > 1
        self._reflow()
        if not self._split:
            self.selector.pack_forget()
            return

        second = people[1]
        ids = tuple(other_ids)
        if len(ids) > 1:
            if ids != self._ids:
                self.selector.configure(values=[f'{person_id} 号' for person_id in ids])
                self._ids = ids
            if not self.selector.winfo_manager():
                self.selector.pack(side='left', padx=(0, 5), before=self.secondary.title)
            if self.requested_secondary in ids and self.requested_secondary != second.person_id:
                self.secondary.show('正在切换…', [])
                return
            if self.selector.get() != f'{second.person_id} 号':
                self.selector.set(f'{second.person_id} 号')
            title = '' if second.visible else '暂未配对'
        else:
            self.selector.pack_forget()
            title = f'{second.person_id} 号' + ('' if second.visible else ' · 暂未配对')
        self.secondary.show(title, second.rows)

    def clear(self):
        self.requested_secondary = None
        self.show([])
