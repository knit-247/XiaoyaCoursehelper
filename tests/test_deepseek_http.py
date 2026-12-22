from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import unittest
from unittest.mock import patch

from deepseek_client import AISettings, DeepSeekClient
from fixtures.quiz import response_for
from quiz_models import QuizError
from test_deepseek import questions


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.statuses = [200]
        outer = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                outer.calls.append((dict(self.headers), payload))
                status = outer.statuses.pop(0) if len(outer.statuses) > 1 else outer.statuses[0]
                body = json.dumps(response_for(payload) if status == 200 else {'error': 'fixture-private-error-data'}).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        patcher = patch('deepseek_client.ENDPOINT', 'http://127.0.0.1:%d/chat/completions' % self.server.server_port)
        patcher.start()
        self.addCleanup(patcher.stop)

    def client(self):
        return DeepSeekClient(AISettings('fixture-api-secret'), threading.Event())

    def test_actual_http_contract_and_minimal_payload(self):
        result = self.client().solve(questions())
        self.assertEqual(len(result), 2)
        headers, body = self.calls[0]
        self.assertEqual(headers['Authorization'], 'Bearer fixture-api-secret')
        self.assertNotIn('Cookie', headers)
        self.assertNotIn('fixture-api-secret', json.dumps(body))
        self.assertEqual(body['thinking']['type'], 'disabled')

    def test_auth_failure_is_safe_and_not_retried(self):
        self.statuses = [401]
        with self.assertRaises(QuizError) as caught:
            self.client().solve(questions())
        self.assertNotIn('fixture-private-error-data', str(caught.exception))
        self.assertNotIn('fixture-api-secret', str(caught.exception))
        self.assertEqual(len(self.calls), 1)

    def test_rate_limit_has_only_one_retry(self):
        self.statuses = [429, 200]
        self.assertEqual(len(self.client().solve(questions())), 2)
        self.assertEqual(len(self.calls), 2)


if __name__ == '__main__':
    unittest.main()
