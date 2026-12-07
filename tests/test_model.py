import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app import model


class _Handler(BaseHTTPRequestHandler):
    mode = "ok"
    response_model = "served-model"
    seen = []

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        type(self).seen.append(
            {"path": self.path, "authorization": self.headers.get("Authorization", ""), "body": json.loads(body)}
        )
        if type(self).mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://example.invalid/steal")
            self.end_headers()
            return
        if type(self).mode == "error":
            payload = b'{"error":"boom"}'
            self.send_response(500)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if type(self).mode == "oversize":
            payload = b"{" + b"x" * model.MAX_RESPONSE_BYTES
        elif type(self).mode == "bad-json":
            payload = b"not json"
        else:
            payload = json.dumps(
                {
                    "model": type(self).response_model,
                    "choices": [{"message": {"content": " hello "}}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                }
            ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):
        return


class ModelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=2)

    def setUp(self):
        _Handler.mode = "ok"
        _Handler.response_model = "served-model"
        _Handler.seen = []

    def complete(self):
        return model.complete(
            base_url=f"http://127.0.0.1:{self.port}/v1",
            api_key="sk-test",
            model="m",
            messages=[{"role": "user", "content": "hi"}],
            max_tokens=10,
            timeout=5,
        )

    def test_success_and_endpoint_normalization(self):
        result = self.complete()
        self.assertEqual(result.content, "hello")
        self.assertEqual((result.input_tokens, result.output_tokens), (3, 2))
        self.assertEqual(_Handler.seen[0]["path"], "/v1/chat/completions")
        self.assertEqual(_Handler.seen[0]["authorization"], "Bearer sk-test")
        self.assertEqual(_Handler.seen[0]["body"]["model"], "m")
        self.assertFalse(_Handler.seen[0]["body"]["stream"])
        self.assertEqual(result.requested_model, "m")
        self.assertEqual(result.response_model, "served-model")
        self.assertEqual(result.actual_model, "served-model")

    def test_missing_response_model_is_unknown_not_request_echo(self):
        _Handler.response_model = None
        result = self.complete()
        self.assertEqual(result.requested_model, "m")
        self.assertIsNone(result.response_model)
        self.assertEqual(result.actual_model, "unknown")

    def test_redirect_is_refused_to_protect_key(self):
        _Handler.mode = "redirect"
        with self.assertRaisesRegex(model.ModelError, "重定向"):
            self.complete()

    def test_http_error_is_reported(self):
        _Handler.mode = "error"
        with self.assertRaisesRegex(model.ModelError, "HTTP 500"):
            self.complete()

    def test_response_size_and_json_validation(self):
        _Handler.mode = "oversize"
        with self.assertRaisesRegex(model.ModelError, "1 MiB"):
            self.complete()
        _Handler.mode = "bad-json"
        with self.assertRaisesRegex(model.ModelError, "有效 JSON"):
            self.complete()


if __name__ == "__main__":
    unittest.main()
