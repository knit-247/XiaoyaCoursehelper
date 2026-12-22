from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import Mock, patch

from app import App
from credentials import Credentials
from deepseek_client import AISettings
from models import ENTRY_URL, Task
from quiz_ui import render_event, settings_store, show_view
from worker import Worker


class QuizUITests(unittest.TestCase):
    def make_app(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = tk.Tk()

        def close_root():
            for callback in root.tk.call('after', 'info'):
                root.after_cancel(callback)
            root.destroy()

        self.addCleanup(close_root)
        root.withdraw()
        worker = Worker(Path(temporary.name) / 'instance-1')
        with patch('app.Worker', return_value=worker), patch.object(Worker, 'start'):
            return App(root, 1)

    @staticmethod
    def paper(paper_id='fixture-paper', *, title='合成题卷'):
        return {'paper_id': paper_id, 'title': title, 'state': '已读取', 'questions': [
            {'id': 'q1', 'ordinal': 1, 'kind': 'single_choice', 'stem': '请阅读完整题干，然后选择正确的答案。',
             'options': ['第一项选项', '第二项选项'], 'answer': '第二项选项', 'state': '已生成建议'},
            {'id': 'q2', 'ordinal': 2, 'kind': 'fill_blank', 'stem': '请填写对应的空格。',
             'blank_count': 2, 'answer': '第一空；第二空', 'state': '已生成建议'}]}

    @staticmethod
    def button(app, label):
        return next(b for b in app.buttons if b.cget('text') == label)

    def test_duplicate_quiz_queue_does_not_interrupt_event_polling(self):
        app = self.make_app()
        row = {'uid': 'same-task', 'title': '合成测验', 'course': '课程', 'kind': '测验'}
        app.send('quiz_tasks')
        app.worker.events.put(('quiz_tasks', [row, row]))
        app.worker.events.put(('busy', False))
        app.poll()
        self.assertEqual(app.quiz_tasks_tree.get_children(), ('same-task',))
        self.assertFalse(app.busy)
        self.assertEqual(app.quiz_tasks_tree.selection(), ('same-task',))
        self.assertIn('手动打开', app.quiz_tasks_tree.set('same-task', 'kind'))

    def test_one_click_populates_both_lists_without_deepseek(self):
        app = self.make_app()
        learning = Task('测验讲解.mp4', '离线课程', kind='自主观看')
        quiz = Task('第一章练习', '离线课程', kind='测验')
        site = Mock()
        site.account_key.return_value = 'fixture-account'
        site.read_completable_tasks.return_value = [learning, quiz]
        app.worker.ensure_browser = Mock(return_value=site)
        app.worker.authorize = Mock()
        app.worker.credentials.save(Credentials('fixture-account', 'fixture-password'))

        self.button(app, '一键登录并读取队列').invoke()
        self.assertEqual(app.worker.commands.get_nowait(), ('login_read', None))
        app.worker.handle('login_read', None)
        app.worker.events.put(('busy', False))
        app.poll()

        site.navigate.assert_called_once_with(ENTRY_URL)
        app.worker.authorize.assert_called_once_with()
        site.read_completable_tasks.assert_called_once_with()
        site.read_tasks.assert_not_called()
        self.assertEqual(app.tree.get_children(), (learning.uid,))
        self.assertEqual(app.tree.selection(), (learning.uid,))
        self.assertEqual(app.quiz_tasks_tree.get_children(), (quiz.uid,))
        self.assertIn('1 项测验', app.status.get())
        self.assertFalse(app.busy)
        self.assertFalse((app.worker.data_dir.parent / 'deepseek.dat').exists())
        self.assertTrue(app.worker.commands.empty())

    def test_unconfigured_generation_opens_settings_without_busy_worker(self):
        app = self.make_app()
        render_event(app, 'quiz', self.paper())
        generate = self.button(app, '生成答案建议')
        with patch('quiz_ui.settings_dialog') as dialog:
            generate.invoke()
        self.assertEqual(dialog.call_count, 1)
        self.assertFalse(app.busy)
        self.assertTrue(app.worker.commands.empty())

        settings_store(app).save(AISettings('fixture-key'))
        generate.invoke()
        self.assertEqual(app.worker.commands.get_nowait(), ('quiz_generate', []))
        self.assertEqual(app.quiz_settings_status.get(), 'DeepSeek 已配置。')

    def test_quiz_render_error_keeps_controls_responsive_and_quiz_error_is_inline(self):
        app = self.make_app()
        app.send('quiz_tasks')
        app.worker.events.put(('quiz_tasks', []))
        app.worker.events.put(('quiz_error', '请先读取当前题卷。'))
        app.worker.events.put(('busy', False))
        with patch('quiz_ui.render_event', side_effect=tk.TclError('fixture render failure')), \
                patch('app.messagebox.showwarning') as warning:
            app.poll()
        warning.assert_not_called()
        self.assertFalse(app.busy)
        self.assertEqual(app.status.get(), '请先读取当前题卷。')

    def test_queue_search_keeps_all_rows_available_and_uses_full_height(self):
        app = self.make_app()
        app.show_page('quiz')
        self.assertEqual(app.quiz_view, 'queue')
        tasks = [{'uid': f't{n}', 'title': f'第 {n} 章', 'course': ('工程英语' if n == 17 else '大学英语'),
                  'kind': '作业' if n % 2 else '测验'} for n in range(30)]
        render_event(app, 'quiz_tasks', tasks)
        tree = app.quiz_tasks_tree
        self.assertEqual(len(tree.get_children()), 30)
        self.assertTrue(tree.pack_info()['expand'])
        self.assertTrue(tree.cget('yscrollcommand'))
        scrollbar = next(w for w in tree.master.winfo_children() if isinstance(w, ttk.Scrollbar))
        self.assertEqual(scrollbar.cget('style'), 'Workspace.Vertical.TScrollbar')
        app.quiz_search.set('工程英语 作业')
        self.assertEqual(tree.get_children(), ('t17',))
        self.assertEqual(tree.selection(), ('t17',))
        self.assertEqual(app.quiz_task_details.get(), '第 17 章 · 工程英语')
        app.quiz_search.set('')
        self.assertEqual(len(tree.get_children()), 30)
        self.assertEqual(tree.selection(), ('t17',))
        self.assertFalse(app.busy)

    def test_read_success_shows_paper_preview_and_preserves_multi_selection(self):
        app = self.make_app()
        app.show_page('quiz')
        render_event(app, 'quiz', self.paper())
        self.assertEqual(app.quiz_view, 'paper')
        self.assertEqual(app.quiz_views['queue'].winfo_manager(), '')
        self.assertFalse(app.quiz_tree.selection())
        self.assertIn('第一项选项', app.quiz_preview.get('1.0', 'end-1c'))
        self.assertFalse(app.tree.exists('q1'))
        self.assertFalse(app.history_tree.exists('q1'))
        self.assertEqual(str(app.quiz_tree.cget('selectmode')), 'extended')
        app.quiz_tree.selection_set('q1', 'q2')
        app.quiz_tree.focus('q1')
        app.root.update()
        preview = app.quiz_preview.get('1.0', 'end-1c')
        self.assertIn(self.paper()['questions'][0]['stem'], preview)
        self.assertIn('第一项选项', preview)
        self.assertIn('第二项选项', preview)
        self.assertEqual(app.quiz_preview.cget('wrap'), 'word')
        self.assertEqual(app.quiz_preview.cget('state'), 'disabled')
        render_event(app, 'quiz', self.paper())
        self.assertEqual(app.quiz_tree.selection(), ('q1', 'q2'))
        app.quiz_tree.selection_set('q2')
        app.root.update()
        self.assertIn('填空数量  2', app.quiz_preview.get('1.0', 'end-1c'))
        self.assertIn('第一空；第二空', app.quiz_preview.get('1.0', 'end-1c'))
        self.assertLess(app.root.winfo_reqwidth(), 1250)

    def test_failed_open_prevents_actions_on_previous_paper(self):
        app = self.make_app()
        render_event(app, 'quiz', self.paper())
        show_view(app, 'queue')
        render_event(app, 'quiz_tasks', [
            {'uid': 'next', 'title': '另一份测验', 'course': '课程', 'kind': '测验'}])
        self.button(app, '打开所选测验').invoke()
        self.assertEqual(app.worker.commands.get_nowait(), ('quiz_open', 'next'))
        app.worker.events.put(('quiz_error', '读取失败'))
        app.worker.events.put(('busy', False))
        app.poll()
        self.assertEqual(app.quiz_view, 'queue')
        self.assertFalse(app.quiz_tree.get_children())
        self.assertIn('disabled', app.quiz_paper_button.state())
        self.button(app, '填写已生成答案').invoke()
        self.assertTrue(app.worker.commands.empty())
        render_event(app, 'quiz', self.paper('next'))
        self.assertEqual(app.quiz_view, 'paper')
        self.assertEqual(app.quiz_tree.selection(), ())

    def test_queue_reads_unique_open_paper_and_paper_rereads_bound_tab(self):
        app = self.make_app()
        self.button(app, '读取当前题卷').invoke()
        self.assertEqual(app.worker.commands.get_nowait(), ('quiz_read', None))
        app.worker.events.put(('quiz', self.paper()))
        app.worker.events.put(('busy', False))
        app.poll()
        self.assertEqual(app.quiz_view, 'paper')
        self.button(app, '重新读取题卷').invoke()
        self.assertEqual(app.worker.commands.get_nowait(), ('quiz_read', 'bound'))


if __name__ == '__main__':
    unittest.main()
