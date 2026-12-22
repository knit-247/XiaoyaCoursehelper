from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from browser_adapter import NeedsAttention, Stopped
from models import Task, TaskQueue
from quiz_models import Paper, QuizError
from quiz_workflow import QuizWorkflow
from worker import Worker


PAPER_URL = 'https://example.ai-augmented.com/app/jx-web/course_paper/mycourse/1/2/3/4'


class QuizCommandTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.worker = Worker(Path(self.temp.name) / 'instance-1')
        self.flow = QuizWorkflow(self.worker)

    def test_missing_settings_rejects_generation_before_opening_browser(self):
        self.flow.paper = Paper(PAPER_URL, '测试题卷', 'fixture-owner', [])
        self.worker.ensure_browser = Mock(side_effect=AssertionError('should not access browser'))
        for command in ('quiz_generate', 'quiz_fast'):
            with self.subTest(command=command), self.assertRaisesRegex(QuizError, 'DeepSeek设置'):
                self.flow.handle(command, None)
        self.worker.ensure_browser.assert_not_called()

    def test_manual_read_cannot_silently_reuse_bound_page_with_multiple_quiz_tabs(self):
        previous = Mock(url=PAPER_URL)
        other = Mock(url=PAPER_URL.replace('/3/4', '/3/5'))
        for page in (previous, other):
            page.is_closed.return_value = False
        self.flow.page = previous
        self.flow.account = Mock(side_effect=QuizError('bound page was used'))
        self.worker.context = Mock(pages=[previous, other])
        self.worker.ensure_browser = Mock()
        with self.assertRaisesRegex(QuizError, '只保留一个答题标签'):
            self.flow.handle('quiz_read', None)
        self.flow.account.assert_not_called()
        with self.assertRaisesRegex(QuizError, 'bound page was used'):
            self.flow.handle('quiz_read', 'bound')
        self.flow.account.assert_called_once_with(previous)

    def test_quiz_queue_collapses_duplicate_cards_marks_ambiguity_and_preserves_order(self):
        first = Task('第一章测验', '测试课程', kind='测验')
        duplicate = Task('第一章测验', '测试课程', kind='测验')
        second = Task('第二章测验', '测试课程', kind='测验')
        video = Task('视频.mp4', '测试课程', kind='自主观看')
        site = Mock()
        site.account_key.return_value = 'fixture-owner'
        site.read_completable_tasks.return_value = [first, video, second, duplicate]
        self.worker.ensure_browser = Mock(return_value=site)
        self.flow.handle('quiz_tasks', None)
        event, tasks = self.worker.events.get_nowait()
        self.assertEqual(event, 'quiz_tasks')
        self.assertEqual([row['uid'] for row in tasks], [first.uid, second.uid])
        self.assertTrue(tasks[0]['ambiguous'])
        self.assertFalse(tasks[1]['ambiguous'])
        self.worker.ensure_browser.reset_mock()
        with self.assertRaisesRegex(QuizError, '手动打开'):
            self.flow.handle('quiz_open', first.uid)
        self.worker.ensure_browser.assert_not_called()

    def test_combined_refresh_preserves_an_open_paper_and_both_lists_on_account_mismatch(self):
        video = Task('第一讲.mp4', '离线课程', kind='自主观看', progress=40)
        quiz = Task('原测验', '离线课程', kind='测验')
        paper = Paper(PAPER_URL, '原题卷', 'fixture-owner', [])
        current_site, list_site = Mock(), Mock()
        new_quiz = Task('新测验', '离线课程', kind='测验')
        list_site.read_completable_tasks.return_value = [new_quiz]
        list_site.account_key.side_effect = ['fixture-owner', 'other-user']
        self.worker.queue = TaskQueue([video], video.uid, 'fixture-owner')
        self.worker.quiz = self.flow
        self.flow.tasks = [quiz]
        self.flow.paper, self.flow.page = paper, current_site.page
        self.worker.context = Mock()
        self.worker.ensure_browser = Mock(return_value=current_site)

        with patch('quiz_workflow.SiteAdapter', return_value=list_site), self.assertRaises(NeedsAttention):
            self.worker.read_queues()

        current_site.navigate.assert_not_called()
        self.worker.context.new_page.return_value.close.assert_called_once_with()
        self.assertEqual(self.worker.queue.tasks, [video])
        self.assertEqual(self.worker.queue.current_id, video.uid)
        self.assertEqual(self.flow.tasks, [quiz])
        self.assertIs(self.flow.paper, paper)
        self.assertIs(self.flow.page, current_site.page)

    def run_quiz_command(self, outcome, *, bad_publish=False, state='已读取'):
        task = Task('视频.mp4', '测试课程', kind='自主观看', progress=40, state='已暂停')
        self.worker.store.save(TaskQueue([task], task.uid, 'fixture-owner'))
        self.flow.paper = Paper(PAPER_URL, '测试题卷', 'fixture-owner', [], state=state)
        self.worker.quiz = self.flow
        self.worker.handle = Mock(side_effect=outcome)
        if bad_publish:
            self.worker.publish = Mock(side_effect=[None, OSError('fixture disk failure')])
        self.worker.commands.put(('quiz_fast', None))

        def cleanup():
            self.worker.quit_event.set()
            self.worker.commands.put(('quit', None))
            self.worker.join(timeout=3)

        self.worker.start()
        self.addCleanup(cleanup)
        events = []
        while not events or events[-1] not in (('busy', False), ('closed', None)):
            events.append(self.worker.events.get(timeout=3))
        self.assertEqual(events[-1], ('busy', False))
        self.assertEqual(self.worker.queue.tasks[0].state, task.state)
        self.assertEqual(self.worker.queue.current_id, task.uid)
        return events

    def test_quiz_configuration_failure_preserves_read_paper_and_releases_busy(self):
        msg = '请先在DeepSeek设置中保存有效的API密钥。'
        events = self.run_quiz_command(QuizError(msg))
        self.assertIn(('quiz_error', msg), events)
        self.assertEqual(self.flow.paper.state, '已读取')
        self.assertFalse(any(event == 'error' for event, _ in events))

    def test_stopping_in_progress_quiz_preserves_video_and_releases_busy(self):
        self.run_quiz_command(Stopped(), state='正在生成建议')
        self.assertIn('已暂停', self.flow.paper.state)

    def test_quiz_queue_save_error_still_releases_busy(self):
        events = self.run_quiz_command(None, bad_publish=True)
        self.assertTrue(any(event == 'quiz_error' for event, _ in events))
        self.assertTrue(self.worker.is_alive())


if __name__ == '__main__':
    unittest.main()
