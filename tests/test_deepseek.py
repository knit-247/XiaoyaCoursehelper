from dataclasses import replace
import json
from pathlib import Path
import tempfile
import threading
import unittest
from types import SimpleNamespace

from browser_adapter import Stopped
from deepseek_client import AISettings, AISettingsStore, DeepSeekClient
from fixtures.quiz import response_for
from quiz_models import Answer, Option, Question, QuizError, QuizStore, Paper
from fixtures.quiz import PAPER_URL
from quiz_workflow import QuizWorkflow
from worker import Worker


def questions():
    return [Question('question_1', 1, 'single_choice', '2+2?', (Option('o0', '3'), Option('o1', '4'))),
            Question('question_4', 2, 'fill_blank', '首府与首都', blank_count=2)]


class DeepSeekTests(unittest.TestCase):
    def test_json_fast_batch_and_cache_without_student_session(self):
        seen = []
        def transport(payload):
            seen.append(payload)
            return response_for(payload)
        client = DeepSeekClient(AISettings('fixture-secret'), threading.Event(), transport)
        qs = questions()
        result = client.solve(qs)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]['thinking'], {'type': 'disabled'})
        self.assertEqual(seen[0]['response_format'], {'type': 'json_object'})
        self.assertNotIn('fixture-secret', json.dumps(seen))
        self.assertEqual(result['question_4'].blank_answers, ('杭州', '北京'))
        client.solve(qs, cached=result)
        self.assertEqual(len(seen), 1)
        changed = replace(qs[0], options=tuple(reversed(qs[0].options)))
        client.solve([changed], cached=result)
        self.assertEqual(len(seen), 2)

    def test_two_bounded_batches_can_run_concurrently(self):
        barrier = threading.Barrier(2)
        def transport(payload):
            barrier.wait(timeout=3)
            return response_for(payload)
        client = DeepSeekClient(AISettings('fixture', batch_size=1, concurrency=2), threading.Event(), transport)
        self.assertEqual(len(client.solve(questions())), 2)
        self.assertEqual(client.request_count, 2)

    def test_wrong_option_wrong_blank_count_and_stale_fingerprint_are_rejected(self):
        q, blank = questions()
        base = {'question_id': q.id, 'content_fingerprint': q.fingerprint,
                'selected_option_ids': ['o1'], 'blank_answers': []}
        for changes in [{'selected_option_ids': ['missing']}, {'selected_option_ids': ['o0', 'o1']},
                        {'content_fingerprint': 'stale'}, {'selected_option_ids': ['o1', 'o1']}]:
            with self.assertRaises(QuizError):
                Answer.validate(dict(base, **changes), q)
        with self.assertRaises(QuizError):
            Answer.validate({'question_id': blank.id, 'content_fingerprint': blank.fingerprint,
                             'blank_answers': ['只有一个空']}, blank)

    def test_invalid_json_truncated_missing_or_duplicate_answers_rejected(self):
        qs = questions()
        def checked(response):
            client = DeepSeekClient(AISettings('fixture'), threading.Event(), lambda _: response)
            with self.assertRaises(QuizError):
                client.solve(qs)
        checked({'choices': [{'finish_reason': 'length', 'message': {'content': '{}'}}]})
        checked({'choices': [{'finish_reason': 'stop', 'message': {'content': 'not-json'}}]})
        checked({'choices': [{'finish_reason': 'stop', 'message': {'content': '{"answers":[]}'}}]})
        row = {'question_id': qs[0].id, 'content_fingerprint': qs[0].fingerprint, 'selected_option_ids': ['o1']}
        checked({'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps({'answers': [row, row]})}}]})

    def test_cancelled_run_never_sends_request(self):
        stop = threading.Event()
        stop.set()
        client = DeepSeekClient(AISettings('fixture'), stop, lambda _: self.fail('request after stop'))
        with self.assertRaises(Stopped):
            client.solve(questions())

    def test_encrypted_settings_do_not_contain_api_key(self):
        with tempfile.TemporaryDirectory() as d:
            store = AISettingsStore(Path(d) / 'deepseek.dat')
            config = AISettings('fixture-test-key')
            store.save(config)
            self.assertNotIn(config.api_key, store.path.read_text())
            self.assertNotIn(config.api_key, repr(config))
            self.assertEqual(store.load(), config)

    def test_paper_records_require_same_account_and_keep_blank_order(self):
        with tempfile.TemporaryDirectory() as d:
            qs = questions()
            client = DeepSeekClient(AISettings('fixture'), threading.Event(), response_for)
            answers = client.solve(qs)
            store = QuizStore(Path(d) / 'quiz.json')
            store.save(Paper(PAPER_URL, '合成题卷', 'account-A', qs), answers)
            loaded, old = store.load('account-A')
            self.assertEqual(loaded.signature, Paper(PAPER_URL, '', 'account-A', qs).signature)
            self.assertEqual(old['question_4'].blank_answers, ('杭州', '北京'))
            with self.assertRaises(QuizError):
                store.load('account-B')


class WorkflowCacheTests(unittest.TestCase):
    def test_switching_model_does_not_reuse_other_questions_old_model_answers(self):
        with tempfile.TemporaryDirectory() as d:
            worker = Worker(Path(d) / 'instance-1')
            flow = QuizWorkflow(worker)
            qs = questions()
            flow.paper = Paper(PAPER_URL, '合成题卷', 'fixture', qs, model='old-model')
            flow.answers = DeepSeekClient(AISettings('fixture'), worker.stop_event, response_for).solve(qs)
            flow.store = QuizStore(Path(d) / 'quiz.json')
            flow.page = SimpleNamespace(wait_for_timeout=lambda _: None)
            flow.browser = lambda: SimpleNamespace(verify_paper=lambda _: flow.paper, checkpoint=lambda: None)
            flow.account = lambda _: 'fixture'
            flow.settings.save(AISettings('fixture', model='new-model'))
            requests = []
            def transport(payload):
                requests.append(payload)
                return response_for(payload)
            flow.client_factory = lambda config, stop: DeepSeekClient(config, stop, transport)
            flow.generate([qs[0].id])
            flow.generate([qs[1].id])
            self.assertEqual(len(requests), 2)


if __name__ == '__main__':
    unittest.main()
