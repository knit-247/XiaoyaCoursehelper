"""Quiz queue, paper workspace and local DeepSeek settings."""
import tkinter as tk
from tkinter import ttk

from deepseek_client import AISettings, AISettingsStore
from quiz_models import QuizError
from ui_theme import NAVY, TEAL

LABELS = {'single_choice': '单选', 'multiple_choice': '多选', 'true_false': '判断',
          'fill_blank': '填空', 'unsupported': '其他'}


def settings_store(app):
    return AISettingsStore(app.worker.data_dir.parent / 'deepseek.dat')


def refresh_settings_status(app):
    try:
        configured = bool(settings_store(app).load().api_key)
    except QuizError:
        app.quiz_settings_status.set('本机 DeepSeek 设置无法读取，请重新保存密钥。')
        return False
    app.quiz_settings_status.set('DeepSeek 已配置。' if configured else
                                 'DeepSeek 未配置。可读取测验和题卷，生成答案前请设置 API 密钥。')
    return configured


def settings_dialog(app):
    if app.busy:
        return
    store = settings_store(app)
    try:
        saved = store.load()
    except QuizError:
        saved = AISettings()
    dialog = tk.Toplevel(app.root)
    dialog.title('DeepSeek · 本机设置')
    dialog.transient(app.root)
    dialog.resizable(False, False)
    from ui_theme import set_icon
    set_icon(dialog)
    frame = ttk.Frame(dialog, padding=20)
    frame.pack(fill='both', expand=True)
    fields = {}
    values = [('api_key', 'API密钥', saved.api_key), ('model', '模型', saved.model),
              ('batch_size', '每批题数（1—20）', saved.batch_size),
              ('concurrency', '请求并发（1—3）', saved.concurrency),
              ('timeout', '请求超时（秒）', saved.timeout)]
    for row, (key, label, value) in enumerate(values):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky='w', padx=(0, 15), pady=6)
        variable = tk.StringVar(value=str(value))
        fields[key] = variable
        ttk.Entry(frame, textvariable=variable, width=43, show='●' if key == 'api_key' else '').grid(row=row, column=1)
    ttk.Label(frame, text='默认快速模式，关闭思考输出；仅发送题面和选项。\n密钥按本机Windows用户加密保存；请求使用你的DeepSeek账户。',
              wraplength=470, style='Muted.TLabel').grid(row=5, column=0, columnspan=2, sticky='w', pady=12)
    message = tk.StringVar(value='模型名称可按你的API可用模型修改。')
    ttk.Label(frame, textvariable=message, wraplength=470).grid(row=6, column=0, columnspan=2, sticky='w')

    def close():
        fields['api_key'].set('')
        dialog.destroy()

    def save():
        try:
            config = AISettings(fields['api_key'].get().strip(), fields['model'].get().strip(),
                                int(fields['batch_size'].get()), int(fields['concurrency'].get()), int(fields['timeout'].get()))
            store.save(config)
        except (QuizError, ValueError, OSError):
            message.set('保存失败：检查密钥、模型名称、题数、并发、超时及文件夹写入权限。')
            return
        refresh_settings_status(app)
        app.status.set('DeepSeek 设置已加密保存，可以生成答案。')
        close()

    buttons = ttk.Frame(frame)
    buttons.grid(row=7, column=0, columnspan=2, sticky='e', pady=(15, 0))
    ttk.Button(buttons, text='取消', command=close).pack(side='left', padx=5)
    ttk.Button(buttons, text='保存', command=save).pack(side='left')
    dialog.protocol('WM_DELETE_WINDOW', close)
    dialog.bind('<Escape>', lambda _: close())
    dialog.grab_set()
    return dialog


def add_scrollbar(parent, widget):
    scroll = ttk.Scrollbar(parent, orient='vertical', style='Workspace.Vertical.TScrollbar', command=widget.yview)
    widget.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right', fill='y')


def show_view(app, name):
    if name == 'paper' and not app.quiz_rows:
        return
    current = getattr(app, 'quiz_view', None)
    if current == name:
        return
    if current is not None:
        app.quiz_views[current].grid_remove()
    app.quiz_views[name].grid(row=0, column=0, sticky='nsew')
    app.quiz_view = name


def render_task_details(app):
    selected = app.quiz_tasks_tree.selection()
    task = app.quiz_tasks.get(selected[0]) if selected else None
    app.quiz_task_details.set(f"{task['title']} · {task['course']}" if task else '')


def render_tasks(app):
    tree = app.quiz_tasks_tree
    selected = tree.selection()
    tree.delete(*tree.get_children())
    terms = app.quiz_search.get().casefold().split()
    for uid, task in app.quiz_tasks.items():
        haystack = ' '.join(task[key] for key in ('title', 'course', 'kind')).casefold()
        if not all(term in haystack for term in terms):
            continue
        kind = task['kind']
        if task.get('ambiguous'):
            kind += '（重名，需手动打开）'
        tree.insert('', 'end', iid=uid, values=(task['title'], task['course'], kind))
    rows = tree.get_children()
    if rows:
        current = selected[0] if selected and tree.exists(selected[0]) else rows[0]
        tree.selection_set(current)
        tree.focus(current)
        tree.see(current)
    if not app.quiz_tasks_loaded:
        message = '一键读取后可在这里查看测验，也可单独刷新。'
    elif not rows and terms:
        message = '没有符合搜索条件的测验。'
    elif terms:
        message = f'显示 {len(rows)} / {len(app.quiz_tasks)} 项测验'
    else:
        message = f'共 {len(rows)} 项测验'
    app.quiz_queue_status.set(message)
    render_task_details(app)


def render_question(app):
    tree = app.quiz_tree
    selected = tree.selection()
    focus = tree.focus()
    key = focus if focus in selected else (selected[0] if selected else next(iter(app.quiz_rows), None))
    row = app.quiz_rows.get(key)
    preview = app.quiz_preview
    preview.configure(state='normal')
    preview.delete('1.0', 'end')
    if row is None:
        preview.insert('end', '选择上方题目查看完整内容。')
    else:
        kind = LABELS.get(row['kind'], '其他')
        preview.insert('end', f"第 {row['ordinal']} 题 · {kind}\n", 'heading')
        preview.insert('end', row['stem'])
        if row.get('options'):
            preview.insert('end', '\n\n选项\n', 'heading')
            preview.insert('end', '\n'.join(row['options']))
        if row.get('blank_count'):
            preview.insert('end', f"\n\n填空数量  {row['blank_count']}")
        preview.insert('end', '\n\nAI 建议\n', 'heading')
        preview.insert('end', (row['answer'] or '暂无建议') + '\n', 'answer')
        preview.insert('end', row['state'])
    preview.yview_moveto(0)
    preview.configure(state='disabled')


def clear_paper(app):
    app.quiz_paper_id = ''
    app.quiz_rows = {}
    app.quiz_tree.delete(*app.quiz_tree.get_children())
    app.quiz_summary.set('')
    app.quiz_paper_title.set('当前题卷')
    app.quiz_paper_button.state(['disabled'])
    render_question(app)
    show_view(app, 'queue')


def build_quiz_ui(app, tab):
    app.quiz_tab = tab
    header = ttk.Frame(tab, style='Surface.TFrame')
    header.pack(fill='x', pady=(0, 12))
    settings_actions = ttk.Frame(header, style='Surface.TFrame')
    settings_actions.pack(side='right')
    app.button(settings_actions, 'DeepSeek设置', lambda: settings_dialog(app))
    app.quiz_settings_status = tk.StringVar(value='')
    ttk.Label(header, textvariable=app.quiz_settings_status, style='Muted.Surface.TLabel', wraplength=560).pack(side='left')
    refresh_settings_status(app)

    workspace = ttk.Frame(tab, style='Surface.TFrame')
    workspace.pack(fill='both', expand=True)
    workspace.columnconfigure(0, weight=1)
    workspace.rowconfigure(0, weight=1)
    app.quiz_views = {name: ttk.Frame(workspace, style='Surface.TFrame') for name in ('queue', 'paper')}
    queue_view, paper_view = app.quiz_views['queue'], app.quiz_views['paper']
    app.quiz_tasks = {}
    app.quiz_tasks_loaded = False
    app.quiz_rows = {}
    app.quiz_paper_id = ''

    def read_paper(command, payload=None):
        if app.busy or app.closing:
            return
        clear_paper(app)
        app.status.set('正在读取题卷，读取成功后自动打开。')
        app.send(command, payload)

    top = ttk.Frame(queue_view, style='Surface.TFrame')
    top.pack(fill='x')
    app.button(top, '刷新测验队列', lambda: app.send('quiz_tasks'))

    def open_selected():
        if app.busy or app.closing:
            return
        selected = app.quiz_tasks_tree.selection()
        if len(selected) != 1:
            app.status.set('请选中一项测验或作业。')
            return
        if app.quiz_tasks[selected[0]].get('ambiguous'):
            clear_paper(app)
            app.status.set('请在专用浏览器手动打开重名测验，再点“读取当前题卷”。')
            return
        read_paper('quiz_open', selected[0])

    app.button(top, '打开所选测验', open_selected).configure(style='Accent.TButton')
    app.button(top, '读取当前题卷', lambda: read_paper('quiz_read'))
    app.quiz_paper_button = ttk.Button(top, text='查看当前题卷', command=lambda: show_view(app, 'paper'), state='disabled')
    app.quiz_paper_button.pack(side='right')

    search = ttk.Frame(queue_view, style='Surface.TFrame')
    search.pack(fill='x', pady=(12, 8))
    ttk.Label(search, text='搜索测验', style='Surface.TLabel').pack(side='left', padx=(0, 8))
    app.quiz_search = tk.StringVar()
    ttk.Entry(search, textvariable=app.quiz_search, width=28).pack(side='left')
    app.quiz_queue_status = tk.StringVar()
    ttk.Label(search, textvariable=app.quiz_queue_status, style='Muted.Surface.TLabel').pack(side='right')

    list_area = ttk.Frame(queue_view, style='Surface.TFrame')
    list_area.pack(fill='both', expand=True)
    app.quiz_tasks_tree = ttk.Treeview(list_area, columns=('title', 'course', 'kind'), show='headings', height=1, selectmode='browse')
    for key, text, width, minwidth in [('title', '测验 / 作业', 320, 120), ('course', '课程', 240, 90), ('kind', '类型', 184, 135)]:
        app.quiz_tasks_tree.heading(key, text=text)
        app.quiz_tasks_tree.column(key, width=width, minwidth=minwidth, stretch=key != 'kind')
    app.quiz_tasks_tree.pack(side='left', fill='both', expand=True)
    add_scrollbar(list_area, app.quiz_tasks_tree)
    app.quiz_task_details = tk.StringVar()
    ttk.Label(queue_view, textvariable=app.quiz_task_details, style='Muted.Surface.TLabel', wraplength=680).pack(
        anchor='w', pady=(6, 0))
    app.quiz_tasks_tree.bind('<<TreeviewSelect>>', lambda _: render_task_details(app))
    app.quiz_search.trace_add('write', lambda *_: render_tasks(app))
    render_tasks(app)

    def open_double_clicked(event):
        clicked = app.quiz_tasks_tree.identify_row(event.y)
        if clicked:
            app.quiz_tasks_tree.selection_set(clicked)
            open_selected()

    app.quiz_tasks_tree.bind('<Double-1>', open_double_clicked)
    app.quiz_tasks_tree.bind('<Return>', lambda _: open_selected())

    paper_header = ttk.Frame(paper_view, style='Surface.TFrame')
    paper_header.pack(fill='x')
    ttk.Button(paper_header, text='返回测验队列', command=lambda: show_view(app, 'queue')).pack(side='left', padx=(0, 12))
    app.button(paper_header, '重新读取题卷', lambda: read_paper('quiz_read', 'bound')).pack_configure(side='right', padx=0)
    app.quiz_paper_title = tk.StringVar(value='当前题卷')
    ttk.Label(paper_header, textvariable=app.quiz_paper_title, style='Surface.TLabel', wraplength=420).pack(
        side='left', fill='x', expand=True)

    controls = ttk.Frame(paper_view, style='Surface.TFrame')
    controls.pack(fill='x', pady=(8, 5))

    def answer(command, *, needs_key):
        if app.busy or app.closing or app.quiz_view != 'paper':
            return
        if not app.quiz_rows:
            app.status.set('请选中测验并打开题卷，或在专用浏览器进入答题页后点“读取当前题卷”。')
            return
        if needs_key and not refresh_settings_status(app):
            settings_dialog(app)
            return
        app.send(command, list(app.quiz_tree.selection()))

    app.button(controls, '生成答案建议', lambda: answer('quiz_generate', needs_key=True))
    app.button(controls, '填写已生成答案', lambda: answer('quiz_fill', needs_key=False))
    app.button(controls, '快速答题（生成并填写）', lambda: answer('quiz_fast', needs_key=True)).configure(style='Accent.TButton')
    app.quiz_summary = tk.StringVar(value='')
    ttk.Label(paper_view, textvariable=app.quiz_summary, style='Muted.Surface.TLabel').pack(anchor='w', pady=(0, 5))

    split = ttk.Panedwindow(paper_view, orient='vertical')
    split.pack(fill='both', expand=True)
    area = ttk.Frame(split, style='Surface.TFrame')
    split.add(area, weight=3)
    app.quiz_tree = ttk.Treeview(area, columns=('number', 'kind', 'stem', 'answer', 'state'),
                                show='headings', selectmode='extended', height=2)
    for key, text, width, minwidth in [('number', '题号', 50, 44), ('kind', '题型', 64, 50), ('stem', '题目', 275, 120),
                                        ('answer', 'AI 建议', 162, 120), ('state', '核对状态', 170, 115)]:
        app.quiz_tree.heading(key, text=text)
        app.quiz_tree.column(key, width=width, minwidth=minwidth, stretch=key in ('stem', 'answer', 'state'))
    app.quiz_tree.pack(side='left', fill='both', expand=True)
    add_scrollbar(area, app.quiz_tree)
    app.quiz_tree.tag_configure('review', foreground='#AD6D18')
    app.quiz_tree.tag_configure('filled', foreground='#148262')
    app.quiz_tree.bind('<<TreeviewSelect>>', lambda _: render_question(app))

    preview = ttk.Frame(split, style='Surface.TFrame')
    split.add(preview, weight=2)
    app.quiz_preview = tk.Text(preview, wrap='word', height=5, width=1, padx=12, pady=9, relief='flat',
                               background='#F3F6FB', foreground=NAVY, state='disabled')
    app.quiz_preview.pack(side='left', fill='both', expand=True)
    add_scrollbar(preview, app.quiz_preview)
    app.quiz_preview.tag_configure('heading', font=('Microsoft YaHei UI', 10, 'bold'))
    app.quiz_preview.tag_configure('answer', foreground=TEAL)
    ttk.Label(paper_view, text='Ctrl / Shift 选题。不选时处理全部可用未答题。填写后请核对并手动提交。',
              style='Muted.Surface.TLabel', wraplength=680).pack(anchor='w', pady=(7, 0))
    render_question(app)
    show_view(app, 'queue')


def render_event(app, event, payload):
    if event == 'quiz_tasks':
        tasks = {}
        for task in payload:
            uid = task['uid']
            if uid in tasks:
                tasks[uid]['ambiguous'] = True
            else:
                tasks[uid] = dict(task)
        app.quiz_tasks = tasks
        app.quiz_tasks_loaded = True
        render_tasks(app)
        return

    rows = {q['id']: q for q in payload['questions']}
    if not rows:
        clear_paper(app)
        return
    tree = app.quiz_tree
    paper_id = payload.get('paper_id') or payload['title']
    same_paper = bool(app.quiz_rows) and paper_id == app.quiz_paper_id
    focus = tree.focus() if same_paper else ''
    selected = tree.selection() if same_paper else ()
    yview = tree.yview()[0] if same_paper else 0
    app.quiz_paper_id = paper_id
    app.quiz_rows = rows
    tree.delete(*tree.get_children())
    for q in rows.values():
        tag = 'filled' if q['state'] == '已填写并回读' else 'review'
        tree.insert('', 'end', iid=q['id'], values=(q['ordinal'], LABELS.get(q['kind'], '其他'),
                                                  q['stem'], q['answer'], q['state']), tags=(tag,))
    tree.selection_set([key for key in selected if key in rows])
    if focus in rows:
        tree.focus(focus)
    tree.yview_moveto(yview)
    app.quiz_paper_button.state(['!disabled'])
    app.quiz_paper_title.set(payload['title'] or '当前题卷')
    app.quiz_summary.set(f"{len(rows)} 题 · {payload['state']}")
    render_question(app)
    if not same_paper:
        show_view(app, 'paper')
