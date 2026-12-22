"""Shared Windows desktop theme and first-run authorization screen."""
from tkinter import ttk
import tkinter as tk
from licensing import asset_path, LicenseError

BG = '#F3F6FB'
NAVY = '#102C4A'
TEAL = '#087F8C'


def apply_theme(root):
    root.configure(background=BG)
    root.option_add('*Font', ('Microsoft YaHei UI', 10))
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', font=('Microsoft YaHei UI', 10), background=BG, foreground='#24364B')
    style.configure('TFrame', background=BG)
    style.configure('TLabel', background=BG)
    style.configure('Title.TLabel', font=('Microsoft YaHei UI', 23, 'bold'), foreground=NAVY)
    style.configure('Muted.TLabel', foreground='#61738B')
    style.configure('TButton', padding=(12, 8), borderwidth=0, background='#E6EDF5')
    style.map('TButton', background=[('active', '#D5E3F0')], foreground=[('disabled', '#95A2B2')])
    style.configure('Accent.TButton', background=TEAL, foreground='white', font=('Microsoft YaHei UI', 10, 'bold'))
    style.map('Accent.TButton', background=[('active', '#076B77'), ('disabled', '#A5BFC4')], foreground=[('disabled', '#F3F6FB')])
    style.configure('Treeview', rowheight=32, borderwidth=0, background='white', fieldbackground='white', foreground='#263B52', font=('Microsoft YaHei UI', 10))
    style.configure('Treeview.Heading', font=('Microsoft YaHei UI', 10, 'bold'), background='#E7EEF6', padding=(8, 9), relief='flat')
    style.map('Treeview', background=[('selected', '#D8EDF1')], foreground=[('selected', '#124B59')])
    style.configure('TNotebook', borderwidth=0, tabmargins=(0, 8, 0, 0))
    style.configure('TNotebook.Tab', padding=(20, 10), background='#E4EBF3')
    style.map('TNotebook.Tab', background=[('selected', 'white')], foreground=[('selected', TEAL)])
    style.configure('TProgressbar', background=TEAL, troughcolor='#DFE8F2', borderwidth=0, thickness=7)
    return style


def set_icon(root):
    try:
        root.iconbitmap(str(asset_path('app.ico')))
    except tk.TclError:
        pass


def choose_local_data(root, program_dir):
    from tkinter import filedialog

    from local_data import LocalDataError, LocalDataStore

    store = LocalDataStore()
    saved = store.load()
    if saved is not None:
        return saved

    initial = ''
    legacy = program_dir / 'data'
    if (legacy / 'authorization.lic').is_file():
        try:
            return store.use_existing(legacy)
        except LocalDataError as exc:
            initial = str(exc)

    window = tk.Toplevel(root)
    window.title('XyaFlow 学习工作台 · 本机资料')
    window.resizable(False, False)
    apply_theme(window)
    set_icon(window)
    frame = ttk.Frame(window, padding=24)
    frame.pack(fill='both', expand=True)
    ttk.Label(frame, text='选择本机资料', style='Title.TLabel').pack(anchor='w')
    ttk.Label(frame, text='升级时可以沿用旧版的授权、登录资料和队列。\n首次使用请选择新建。',
              wraplength=440).pack(anchor='w', pady=(8, 14))
    status = tk.StringVar(master=window, value=initial)
    ttk.Label(frame, textvariable=status, style='Muted.TLabel', wraplength=440).pack(anchor='w')
    selected = None

    def use(create):
        nonlocal selected
        try:
            selected = create()
        except LocalDataError as exc:
            status.set(str(exc))
            return
        window.destroy()

    def choose():
        path = filedialog.askdirectory(parent=window, title='选择旧版解压目录或 data 目录',
                                       initialdir=program_dir.parent, mustexist=True)
        if path:
            use(lambda: store.use_existing(path))

    buttons = ttk.Frame(frame)
    buttons.pack(fill='x', pady=(12, 0))
    ttk.Button(buttons, text='沿用旧版资料', command=choose, style='Accent.TButton').pack(side='left')
    ttk.Button(buttons, text='新建本机资料', command=lambda: use(store.use_default)).pack(side='right')
    root.wait_window(window)
    return selected


def authorize_window(root, manager) -> bool:
    try:
        manager.require()
        return True
    except LicenseError as exc:
        initial = str(exc)
    root.title('XyaFlow 学习工作台 · 本机授权')
    root.geometry('620x590')
    root.minsize(560, 540)
    apply_theme(root)
    set_icon(root)
    body = ttk.Frame(root, padding=28)
    body.pack(fill='both', expand=True)
    ttk.Label(body, text='欢迎使用 XyaFlow 学习工作台', style='Title.TLabel').pack(anchor='w')
    ttk.Label(body, text='首次使用需要软件提供者批准。\n复制本机机器码，获得授权码后在下方激活。', style='Muted.TLabel').pack(anchor='w', pady=(10, 20))
    try:
        machine = manager.machine_provider()
    except LicenseError as exc:
        machine = str(exc)
    ttk.Label(body, text='本机机器码').pack(anchor='w')
    value = tk.StringVar(value=machine)
    ttk.Entry(body, textvariable=value, state='readonly').pack(fill='x', pady=(5, 8))
    def copy():
        root.clipboard_clear()
        root.clipboard_append(machine)
    ttk.Button(body, text='复制机器码', command=copy).pack(anchor='w')
    ttk.Label(body, text='粘贴授权码').pack(anchor='w', pady=(20, 6))
    entry = tk.Text(body, height=5, wrap='word', relief='flat', padx=10, pady=10)
    entry.pack(fill='both', expand=True)
    status = tk.StringVar(value=initial)
    ttk.Label(body, textvariable=status, wraplength=540, style='Muted.TLabel').pack(anchor='w', pady=12)
    result = []
    def activate():
        try:
            manager.activate(entry.get('1.0', 'end'))
        except LicenseError as exc:
            status.set(str(exc))
            return
        result.append(True)
        for child in root.winfo_children():
            child.destroy()
        root.quit()
    ttk.Button(body, text='验证授权并进入', style='Accent.TButton', command=activate).pack(fill='x')
    root.protocol('WM_DELETE_WINDOW', root.quit)
    root.mainloop()
    return bool(result)
