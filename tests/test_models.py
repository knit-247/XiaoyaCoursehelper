import json
from pathlib import Path
import tempfile
import unittest

from models import (ENTRY_URL, Observation, QueueStore, Task, TaskQueue,
                    completion_confirmed, resource_identity, valid_url)

URL = ENTRY_URL + '/123/resource/456/789'


class QueueTests(unittest.TestCase):
    def video(self, title='一.mp4'):
        return Task(title, '测试课程', '2026-12-27 23:59', '自主观看')

    def test_order_removal_and_completion_survive_reread(self):
        a, b, c = [self.video(n + '.mp4') for n in 'ABC']
        q = TaskQueue([a, b, c])
        q.move([c.uid], -1)
        q.move([c.uid], -1)
        b.removed = True
        q.mark_done(a, '平台刷新后图标')
        q.merge([self.video(n + '.mp4') for n in 'ABCD'])
        self.assertEqual([t.title for t in q.tasks], ['C.mp4', 'A.mp4', 'B.mp4', 'D.mp4'])
        self.assertEqual([t.title for t in q.pending()], ['C.mp4', 'D.mp4'])
        self.assertTrue(b.removed)
        self.assertTrue(a.done)

    def test_missing_from_read_is_not_completed(self):
        a = self.video()
        q = TaskQueue([a], a.uid)
        q.merge([])
        self.assertFalse(a.done)
        self.assertEqual(q.current_id, a.uid)

    def test_multi_move_keeps_relative_order(self):
        tasks = [self.video(n + '.mp4') for n in 'ABCD']
        q = TaskQueue(tasks.copy())
        q.move([tasks[1].uid, tasks[2].uid], -1)
        self.assertEqual([t.title for t in q.tasks], ['B.mp4', 'C.mp4', 'A.mp4', 'D.mp4'])
        q.move([tasks[1].uid, tasks[2].uid], 1)
        self.assertEqual([t.title for t in q.tasks], ['A.mp4', 'B.mp4', 'C.mp4', 'D.mp4'])

    def test_ambiguous_title_never_autoplay(self):
        q = TaskQueue()
        q.merge([self.video(), self.video()])
        self.assertEqual(len(q.tasks), 1)
        self.assertTrue(q.tasks[0].ambiguous)
        self.assertEqual(q.pending(), [])

    def test_move_skips_hidden_removed_rows(self):
        a, b, c = [self.video(n + '.mp4') for n in 'ABC']
        b.removed = True
        q = TaskQueue([a, b, c])
        q.move([c.uid], -1)
        self.assertEqual([t.title for t in q.tasks if not t.removed], ['C.mp4', 'A.mp4'])

    def test_notes_quizzes_discussions_are_manual(self):
        self.assertFalse(Task('新建笔记', '课', kind='自主观看').playable)
        self.assertFalse(Task('考试.mp4', '课', kind='测验').playable)
        self.assertFalse(Task('讨论', '课', kind='讨论').playable)

    def test_store_restart_retains_checkpoint_without_claiming_done(self):
        with tempfile.TemporaryDirectory() as d:
            task = self.video()
            task.url, task.state = URL, '正在播放'
            q = TaskQueue([task], task.uid)
            store = QueueStore(Path(d) / 'queue.json')
            store.save(q)
            loaded = store.load()
            self.assertEqual(loaded.current_id, task.uid)
            self.assertEqual(loaded.tasks[0].state, '待恢复')
            self.assertEqual(loaded.tasks[0].url, URL)
            self.assertFalse(loaded.tasks[0].done)

    def test_store_invalid_completion_and_foreign_url(self):
        with tempfile.TemporaryDirectory() as d:
            store = QueueStore(Path(d) / 'queue.json')
            t = self.video()
            t.state = '已完成'
            store.save(TaskQueue([t]))
            self.assertFalse(store.load().tasks[0].done)
            t.url = 'https://evil.test/app/jx-web/mycourse/123/resource/456/789'
            store.save(TaskQueue([t]))
            with self.assertRaises(ValueError):
                store.load()


class CompletionTests(unittest.TestCase):
    def setUp(self):
        self.task = Task('视频.mp4', '课程', kind='自主观看')

    def obs(self, **kwargs):
        return Observation(title='视频.mp4', course='课程', **kwargs)

    def test_ended_or_100_percent_never_proves_completion(self):
        observation = self.obs(progress=100, ended=True, current=60, duration=60)
        self.assertFalse(completion_confirmed(self.task, [observation, observation]))

    def test_other_task_icon_and_transient_icon_rejected(self):
        done = self.obs(completed=True, complete_evidence='平台完成图标')
        other = Observation(title='其他.mp4', course='课程', completed=True, complete_evidence='完成')
        self.assertFalse(completion_confirmed(self.task, [done]))
        self.assertFalse(completion_confirmed(self.task, [other, other]))
        self.assertFalse(completion_confirmed(self.task, [done, self.obs()]))
        self.assertEqual(completion_confirmed(self.task, [done, done]), '平台完成图标')

    def test_empty_evidence_cannot_mark_done(self):
        with self.assertRaises(ValueError):
            TaskQueue([self.task]).mark_done(self.task, ' ')


class UrlTests(unittest.TestCase):
    def test_exact_origin_and_resource_paths(self):
        self.assertTrue(valid_url(ENTRY_URL))
        self.assertTrue(valid_url(URL, True))
        self.assertEqual(resource_identity(URL), ('123', '789'))
        self.assertEqual(resource_identity(ENTRY_URL + '/123/resource/_/789'), ('123', '789'))
        for bad in ['http://example.ai-augmented.com/app/jx-web/mycourse',
                    'https://example.ai-augmented.com.evil.test/app/jx-web/mycourse',
                    'https://evil@example.ai-augmented.com/app/jx-web/mycourse',
                    'https://example.ai-augmented.com:444/app/jx-web/mycourse',
                    'https://example.ai-augmented.com/app/jx-web/mycourse/../../logout']:
            self.assertFalse(valid_url(bad, True))


if __name__ == '__main__':
    unittest.main()
