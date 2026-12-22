"""Desktop sidebar and separate workspaces for each kind of task."""
import tkinter as tk
from tkinter import ttk

from licensing import asset_path
from models import VERSION
from ui_theme import NAVY, apply_theme, set_icon


def workspace_styles(style):
    style.configure('Surface.TFrame', background='white')
    style.configure('Surface.TLabel', background='white')
    style.configure('Muted.Surface.TLabel', background='white', foreground='#506781')
    style.configure('Surface.TCheckbutton', background='white')
    style.map('Surface.TCheckbutton', background=[('active', 'white')])
    style.configure('Rail.TFrame', background=NAVY)
    style.configure('RailTitle.TLabel', background=NAVY, foreground='white',
                    font=('Microsoft YaHei UI', 14, 'bold'))
    style.configure('Rail.TLabel', background=NAVY, foreground='#B9CFDF')
    for name, background, foreground in [('Rail.TButton', NAVY, '#E5EFF6'),
                                          ('RailActive.TButton', '#146070', 'white'),
                                          ('RailTool.TButton', NAVY, '#B9CFDF')]:
        style.configure(name, background=background, foreground=foreground,
                        anchor='w', padding=(12, 8), borderwidth=0)
        style.map(name, background=[('active', '#24536D'), ('!active', background)],
                  foreground=[('disabled', '#8EA7BB'), ('!disabled', foreground)])
    style.layout('Workspace.Vertical.TScrollbar', [
        ('Vertical.Scrollbar.trough', {'sticky': 'ns', 'children': [
            ('Vertical.Scrollbar.thumb', {'expand': '1', 'sticky': 'nswe'}),
        ]}),
    ])
    style.configure('Workspace.Vertical.TScrollbar', background='#93ABB9',
                    troughcolor='#E9F0F5', borderwidth=0, arrowsize=12)
    style.map('Workspace.Vertical.TScrollbar', background=[('active', '#5B8599')])


def task_table(parent, columns):
    panel = ttk.Frame(parent, style='Surface.TFrame')
    panel.pack(fill='both', expand=True)
    panel.columnconfigure(0, weight=1)
    panel.rowconfigure(0, weight=1)
    tree = ttk.Treeview(panel, columns=[col[0] for col in columns], show='headings',
                        selectmode='extended', height=4)
    for key, title, width, stretch in columns:
        tree.heading(key, text=title, anchor='w')
        tree.column(key, width=width, minwidth=width if not stretch else 95, stretch=stretch)
    tree.grid(row=0, column=0, sticky='nsew')
    scroll = ttk.Scrollbar(panel, style='Workspace.Vertical.TScrollbar', command=tree.yview)
    scroll.grid(row=0, column=1, sticky='ns')
    tree.configure(yscrollcommand=scroll.set)
    return tree


def pending_workspace(app, page):
    toolbar = ttk.Frame(page, style='Surface.TFrame')
    toolbar.pack(fill='x', pady=(0, 8))
    app.button(toolbar, '一键登录并读取队列', lambda: app.send('login_read')).configure(style='Accent.TButton')
    app.button(toolbar, '读取当前待办', lambda: app.send('read'))
    ttk.Label(toolbar, text='播放倍速', style='Surface.TLabel').pack(side='left', padx=(12, 6))
    app.rate = ttk.Combobox(toolbar, values=['0.5', '1', '1.25', '1.5', '2', '4', '8'],
                            state='readonly', width=5)
    app.rate.set('4')
    app.rate.pack(side='left')
    app.experimental = tk.BooleanVar(value=False)
    app.speed_check = ttk.Checkbutton(toolbar, text='实验倍速（超过4倍）',
                                     variable=app.experimental, style='Surface.TCheckbutton')
    app.speed_check.pack(side='left', padx=10)

    edit = ttk.Frame(page, style='Surface.TFrame')
    edit.pack(fill='x', pady=(0, 8))
    app.button(edit, '选中未完成自主观看', app.select_pending)
    for title, action in [('移除所选', 'remove'), ('恢复移除项', 'restore'), ('重新核实所选', 'reset')]:
        app.button(edit, title, lambda action=action: app.edit(action))

    actions = ttk.Frame(page, style='Surface.TFrame')
    actions.pack(side='bottom', fill='x', pady=(9, 0))
    app.button(actions, '开始所选自主观看', app.start_selected).configure(style='Accent.TButton')
    app.button(actions, '从所选处继续', app.start_from)
    app.button(actions, '继续上次任务', app.resume)
    app.button(actions, '10秒测试第一项', lambda: app.start_selected(preview=True))

    app.tree = task_table(page, [('order', '顺序', 50, False), ('title', '任务名称', 255, True),
                                 ('course', '所属课程', 145, True), ('kind', '类型', 92, False),
                                 ('progress', '平台进度', 95, False), ('status', '当前状态', 138, False)])
    app.tree.tag_configure('manual', foreground='#63768A')
    app.tree.tag_configure('review', foreground='#94601F')


def history_workspace(app, page):
    toolbar = ttk.Frame(page, style='Surface.TFrame')
    toolbar.pack(fill='x', pady=(0, 8))
    app.button(toolbar, '复查已完成', app.review_completed)
    app.history_tree = task_table(page, [('title', '已完成任务', 300, True), ('course', '所属课程', 180, True),
                                         ('completed', '完成时间', 145, False), ('verified', '核验状态', 150, False)])
    app.history_tree.tag_configure('verified', foreground='#148262')


def footer(app, parent):
    frame = ttk.Frame(parent)
    frame.pack(fill='x', pady=(10, 0))
    app.status = tk.StringVar(value='准备就绪。选择工作区后读取队列。')
    status = ttk.Label(frame, textvariable=app.status, wraplength=565, style='Muted.TLabel')
    status.grid(row=0, column=0, sticky='ew', padx=(0, 6))
    status.bind('<Configure>', lambda event: status.configure(wraplength=max(150, event.width)))
    frame.columnconfigure(0, weight=1)
    show_log = tk.BooleanVar(value=False)

    def toggle_log():
        if show_log.get():
            app.log_panel.grid()
        else:
            app.log_panel.grid_remove()

    ttk.Checkbutton(frame, text='运行日志', variable=show_log, command=toggle_log).grid(row=0, column=1, padx=8)
    app.stop_button = ttk.Button(frame, text='停止并保留断点', command=app.stop)
    app.stop_button.grid(row=0, column=2)
    app.stop_button.state(['disabled'])
    app.progress = ttk.Progressbar(frame, maximum=100)
    app.progress.grid(row=1, column=0, columnspan=3, sticky='ew', pady=(6, 0))
    app.log_panel = ttk.Frame(frame)
    app.log_panel.grid(row=2, column=0, columnspan=3, sticky='ew', pady=(7, 0))
    app.log_text = tk.Text(app.log_panel, height=4, width=1, state='disabled', wrap='word',
                           font=('Microsoft YaHei UI', 9), background='white', foreground='#455B73',
                           relief='flat', padx=8, pady=5)
    app.log_text.pack(side='left', fill='both', expand=True)
    scroll = ttk.Scrollbar(app.log_panel, style='Workspace.Vertical.TScrollbar', command=app.log_text.yview)
    scroll.pack(side='right', fill='y')
    app.log_text.configure(yscrollcommand=scroll.set)
    app.log_panel.grid_remove()


def build_ui(app, root, instance):
    workspace_styles(apply_theme(root))
    set_icon(root)
    root.title(f'XyaFlow 学习工作台 v{VERSION} · 单账号模式')
    root.geometry('1180x820')
    root.minsize(1000, 700)
    root.protocol('WM_DELETE_WINDOW', app.close)

    rail = ttk.Frame(root, padding=(13, 18), style='Rail.TFrame')
    rail.pack(side='left', fill='y')
    try:
        app.logo = tk.PhotoImage(file=str(asset_path('app.png'))).subsample(8, 8)
        ttk.Label(rail, image=app.logo, style='Rail.TLabel').pack(anchor='w', padx=8)
    except tk.TclError:
        pass
    ttk.Label(rail, text='XyaFlow', style='RailTitle.TLabel').pack(anchor='w', padx=8, pady=(8, 20))
    app.nav_buttons, app.nav_labels = {}, {}
    app.page_titles = {'pending': '待办队列', 'history': '已完成', 'quiz': 'AI答题'}
    for name, title in app.page_titles.items():
        label = tk.StringVar(value=title if name == 'quiz' else f'{title}  0')
        button = ttk.Button(rail, textvariable=label, style='Rail.TButton',
                            command=lambda name=name: app.show_page(name))
        button.pack(fill='x', pady=(0, 4))
        app.nav_buttons[name], app.nav_labels[name] = button, label

    utilities = ttk.Frame(rail, style='Rail.TFrame')
    utilities.pack(side='bottom', fill='x')
    for title, command in [('登录设置', app.login_settings), ('保留队列重新核验', app.rebind_account),
                           ('授权信息', app.show_license)]:
        button = ttk.Button(utilities, text=title, command=command, style='RailTool.TButton')
        button.pack(fill='x')
        app.buttons.append(button)

    main = ttk.Frame(root, padding=(15, 12))
    main.pack(side='left', fill='both', expand=True)
    header = ttk.Frame(main)
    header.pack(fill='x', pady=(0, 10))
    app.page_heading = tk.StringVar(value='待办队列')
    ttk.Label(header, textvariable=app.page_heading, style='Title.TLabel').pack(side='left')
    ttk.Label(header, text=f'单账号模式 · v{VERSION}', style='Muted.TLabel').pack(side='right')

    footer_frame = ttk.Frame(main)
    footer_frame.pack(side='bottom', fill='x')
    footer(app, footer_frame)

    workspace = ttk.Frame(main, style='Surface.TFrame')
    workspace.pack(fill='both', expand=True)
    workspace.columnconfigure(0, weight=1)
    workspace.rowconfigure(0, weight=1)
    app.pages = {name: ttk.Frame(workspace, padding=12, style='Surface.TFrame') for name in app.page_titles}
    for page in app.pages.values():
        page.grid(row=0, column=0, sticky='nsew')
        page.grid_remove()
    app.active_page = None
    pending_workspace(app, app.pages['pending'])
    history_workspace(app, app.pages['history'])
    from quiz_ui import build_quiz_ui
    build_quiz_ui(app, app.pages['quiz'])
    app.show_page('pending')
