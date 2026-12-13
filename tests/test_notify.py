import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]


class NotifyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('notify', ROOT / 'notify.py')
        assert spec is not None and spec.loader is not None
        cls.notify = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.notify)

    def test_run_preserves_exit_code_and_sends_redacted_failure_log(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append((self.path, self.rfile.read(int(self.headers['Content-Length']))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({'ok': True, 'result': {'message_id': 42}}).encode())

            def log_message(self, format, *args):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                env = dict(os.environ, TELEGRAM_BOT_TOKEN='test-token', TELEGRAM_CHAT_ID='123', BB_API_KEY='private-test-value')
                with patch.dict(os.environ, env), patch.object(self.notify, 'ROOT', Path(directory)), patch.object(self.notify, 'API', f'http://127.0.0.1:{server.server_port}'):
                    self.assertEqual(self.notify.main(['start']), 0)
                    (Path(directory) / 'out').mkdir()
                    (Path(directory) / 'out/error.log').write_text('private-test-value')
                    with patch.object(self.notify, 'INTERVAL', 0.05), patch.object(self.notify.Path, 'cwd', return_value=Path(directory)):
                        self.assertEqual(self.notify.main(['run', 'Build', '--', sys.executable, '-c', "import time; print('private-test-value'); print('[ 66% 63466/95058]', flush=True); time.sleep(0.8); raise SystemExit(7)"]), 7)
                    self.assertEqual(self.notify.main(['finish', 'failure']), 0)
                    log = (Path(directory) / 'notify-logs/Build.log').read_text()
                    self.assertNotIn('private-test-value', log)
                    self.assertIn('[REDACTED]', log)
            self.assertTrue(any(path.endswith('/sendMessage') for path, _ in requests))
            self.assertTrue(any(path.endswith('/editMessageText') for path, _ in requests))
            for path, body in requests:
                if path.endswith('/editMessageText'):
                    self.assertEqual(json.loads(body)['message_id'], 42)
            documents = [body for path, body in requests if path.endswith('/sendDocument')]
            self.assertEqual(len(documents), 2)
            self.assertGreaterEqual(sum(path.endswith('/editMessageText') for path, _ in requests), 3)
            edits = [json.loads(body)['text'] for path, body in requests if path.endswith('/editMessageText')]
            self.assertTrue(any('Running: Build' in text and 'Compile: [ 66% 63466/95058]' in text for text in edits))
            self.assertTrue(any('FAILED (exit 7)' in text and 'Compile: [ 66% 63466/95058]' in text for text in edits))
            self.assertNotIn(b'private-test-value', b''.join(body for _, body in requests))
            text = b''.join(body for _, body in requests).decode(errors='replace')
            for field in ('CPU', 'RAM', 'Disk', 'Build'):
                self.assertIn(field, text)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_missing_credentials_does_not_block_command(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'TELEGRAM_BOT_TOKEN': '', 'TELEGRAM_CHAT_ID': ''}), patch.object(self.notify, 'ROOT', Path(directory)):
            self.assertEqual(self.notify.main(['run', 'Test', '--', sys.executable, '-c', 'pass']), 0)

    def test_compile_progress_uses_latest_ninja_output_and_resets_next_stage(self):
        updates = []
        def capture(state, status):
            updates.append((dict(state), status))
            self.notify.save_state(state)

        with tempfile.TemporaryDirectory() as directory, patch.object(self.notify, 'ROOT', Path(directory)), patch.object(self.notify, 'update', side_effect=capture):
            output = '\x1b[32m[ 12% 120/1000]\x1b[0m first\r[ 66% 63466/95058] compile\nordinary output\n'
            self.assertEqual(self.notify.main(['run', 'Build', '--', sys.executable, '-c', f'print({output!r})']), 0)
            self.assertEqual(updates[-1][0].get('compile'), '[ 66% 63466/95058]')
            self.assertEqual(self.notify.main(['run', 'Signing', '--', sys.executable, '-c', "print('[ 99% 99/100] unrelated')"]), 0)
            self.assertNotIn('compile', updates[-1][0])

    def test_compile_progress_is_in_telegram_message(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(self.notify, 'ROOT', Path(directory)), patch.dict(os.environ, {'TELEGRAM_BOT_TOKEN': 'test', 'TELEGRAM_CHAT_ID': '123'}), patch.object(self.notify, 'api', return_value=None) as api:
            self.notify.update({'started': time.time(), 'stage': 'Build', 'message_id': 42, 'compile': '[ 66% 63466/95058]'}, 'Running')
            self.assertEqual(api.call_args.args[0], 'editMessageText')
            self.assertIn('Compile: [ 66% 63466/95058]', api.call_args.args[1]['text'])
            self.assertEqual(api.call_args.args[1]['message_id'], 42)

    def test_api_failure_does_not_hide_command_failure(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'TELEGRAM_BOT_TOKEN': 'test', 'TELEGRAM_CHAT_ID': '1'}), patch.object(self.notify, 'ROOT', Path(directory)), patch.object(self.notify.urllib.request, 'urlopen', side_effect=OSError('offline')):
            self.assertEqual(self.notify.main(['run', 'Test', '--', sys.executable, '-c', 'raise SystemExit(9)']), 9)

    def test_total_and_stage_elapsed_are_separate(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(self.notify, 'ROOT', Path(directory)), patch.dict(os.environ, {'TELEGRAM_BOT_TOKEN': 'test', 'TELEGRAM_CHAT_ID': '123'}), patch.object(self.notify.time, 'time', return_value=2078), patch.object(self.notify, 'api', return_value=None) as api:
            self.notify.update({'started': 0, 'stage_started': 780, 'stage': 'Build', 'message_id': 42}, 'Running')
            text = api.call_args.args[1]['text']
            self.assertIn('Total elapsed: 00:34:38', text)
            self.assertIn('Stage elapsed: 00:21:38', text)

    def test_stage_timer_resets_without_resetting_total(self):
        updates = []

        def capture(state, status):
            updates.append(dict(state))
            self.notify.save_state(state)

        with tempfile.TemporaryDirectory() as directory, patch.object(self.notify, 'ROOT', Path(directory)), patch.object(self.notify, 'update', side_effect=capture):
            with patch.object(self.notify.time, 'time', return_value=100):
                self.assertEqual(self.notify.main(['start']), 0)
            self.assertEqual(updates[-1].get('stage_started'), 100)
            for stage, started in (('Build', 880), ('Signing', 2200)):
                with patch.object(self.notify.time, 'time', return_value=started):
                    self.assertEqual(self.notify.main(['run', stage, '--', sys.executable, '-c', 'pass']), 0)
                self.assertEqual(updates[-1]['started'], 100)
                self.assertEqual(updates[-1].get('stage_started'), started)
            self.assertEqual(self.notify.main(['finish', 'success']), 0)
            self.assertEqual(updates[-1]['stage_started'], 2200)

    def test_log_attachment_is_bounded_and_redacted(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'BB_API_KEY': 'secret-log-value'}):
            path = Path(directory) / 'error.log'
            path.write_bytes(b'x' * (2 * 1024 * 1024) + b'secret-log-value')
            with patch.object(self.notify, 'MAX_LOG_BYTES', 1024 * 1024):
                data = self.notify.log_data(path)
            self.assertLessEqual(len(data), 1024 * 1024)
            self.assertNotIn(b'secret-log-value', data)

    def test_log_close_failure_preserves_child_exit(self):
        for write_fails in (False, True):
            with self.subTest(write_fails=write_fails), tempfile.TemporaryDirectory() as directory:
                stream = MagicMock()
                stream.close.side_effect = OSError('disk full')
                if write_fails:
                    stream.write.side_effect = OSError('disk full')
                with patch.dict(os.environ, {'TELEGRAM_BOT_TOKEN': '', 'TELEGRAM_CHAT_ID': ''}), patch.object(self.notify, 'ROOT', Path(directory)), patch.object(Path, 'open', return_value=stream):
                    self.assertEqual(self.notify.main(['run', 'Test', '--', sys.executable, '-c', "print('output'); raise SystemExit(9)"]), 9)

    def test_termination_stops_child(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / 'notify.py'
            script.write_text((ROOT / 'notify.py').read_text())
            ready = root / 'ready'
            stopped = root / 'stopped'
            child = "import os,signal,time; from pathlib import Path; signal.signal(signal.SIGTERM, lambda *args: (Path('stopped').touch(), exit(0))); Path('ready').write_text(str(os.getpid())); time.sleep(60)"
            env = dict(os.environ, TELEGRAM_BOT_TOKEN='', TELEGRAM_CHAT_ID='')
            wrapper = subprocess.Popen([sys.executable, str(script), 'run', 'Test', '--', sys.executable, '-c', child], cwd=root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            pid = None
            try:
                deadline = time.monotonic() + 5
                while not ready.exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(ready.exists())
                pid = int(ready.read_text())
                wrapper.terminate()
                wrapper.wait(timeout=10)
                self.assertTrue(stopped.exists())
                self.assertEqual(wrapper.returncode, 143)
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
            finally:
                if wrapper.poll() is None:
                    wrapper.kill()
                    wrapper.wait()
                if pid:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass

    def test_termination_stops_descendant_ignoring_signal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / 'notify.py'
            script.write_text((ROOT / 'notify.py').read_text())
            descendant = "import os,signal,time; from pathlib import Path; signal.signal(signal.SIGTERM, signal.SIG_IGN); Path('ready').write_text(str(os.getpid())); time.sleep(60)"
            child = f'import subprocess,sys,time; subprocess.Popen([sys.executable,"-c",{descendant!r}]); time.sleep(60)'
            env = dict(os.environ, TELEGRAM_BOT_TOKEN='', TELEGRAM_CHAT_ID='')
            wrapper = subprocess.Popen([sys.executable, str(script), 'run', 'Test', '--', sys.executable, '-c', child], cwd=root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            pid = None
            try:
                deadline = time.monotonic() + 5
                while not (root / 'ready').exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue((root / 'ready').exists())
                pid = int((root / 'ready').read_text())
                wrapper.terminate()
                wrapper.wait(timeout=9)
                self.assertEqual(wrapper.returncode, 143)
                status = Path(f'/proc/{pid}/stat')
                self.assertTrue(not status.exists() or status.read_text().split()[2] == 'Z')
            finally:
                if pid:
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                if wrapper.poll() is None:
                    wrapper.kill()
                    wrapper.wait()


if __name__ == '__main__':
    unittest.main()
