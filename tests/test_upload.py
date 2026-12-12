"""Exercise the workflow upload shell without package installs or Telegram calls."""
import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest
import zipfile


class TelegramUploadTests(unittest.TestCase):
    def test_upload_inputs_selection_failures_and_secret_cleanup(self):
        workflow = (Path(__file__).resolve().parents[1] / '.github/workflows/build.yml').read_text()
        script = textwrap.dedent(workflow.split('      - name: Upload to Telegram\n', 1)[1]
                                 .split('        run: |\n', 1)[1])
        scenarios = ('success', 'upload failure', 'invalid base64', 'invalid ZIP',
                     'missing config', 'missing session', 'missing secret', 'missing chat')
        for scenario in scenarios:
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                product = root / 'aosp/out/target/product/RMX2185'
                product.mkdir(parents=True)
                ota = 'lineage-test-RMX2185-signed.zip'
                for name in (ota, ota + '.sha256', 'signed-target_files.zip'):
                    (product / name).write_text('fixture')
                archive = io.BytesIO()
                with zipfile.ZipFile(archive, 'w') as config:
                    if scenario != 'missing config':
                        config.writestr('telegram-upload.json', '{"api_id": 1, "api_hash": "fixture"}')
                    if scenario != 'missing session':
                        config.writestr('telegram-upload.session', 'dummy, not a real session')
                conf = base64.b64encode(archive.getvalue()).decode()
                if scenario == 'invalid base64':
                    conf = '!invalid!'
                elif scenario == 'invalid ZIP':
                    conf = base64.b64encode(b'not a ZIP').decode()
                elif scenario == 'missing secret':
                    conf = ''
                temporary = root / 'tmp'
                temporary.mkdir()
                fakebin = root / 'bin'
                fakebin.mkdir()
                # Stub only venv/pip and upload; use real Python ZIP extraction.
                python = fakebin / 'python3.10'
                python.write_text(f'#!{sys.executable}\n' + textwrap.dedent('''\
                    import os
                    from pathlib import Path
                    import sys
                    if sys.argv[1:3] == ['-m', 'pip']:
                        sys.exit(0)
                    if sys.argv[1:3] != ['-m', 'venv']:
                        os.execv(sys.executable, [sys.executable, *sys.argv[1:]])
                    binary = Path(sys.argv[3]) / 'bin'
                    binary.mkdir(parents=True)
                    (binary / 'python').symlink_to(Path(__file__).resolve())
                    upload = binary / 'telegram-upload'
                    upload.write_text('#!' + sys.executable + '\\n' +
                        'import json, os, sys\\nfrom pathlib import Path\\n' +
                        'config = Path(os.environ["TELEGRAM_UPLOAD_CONFIG_DIRECTORY"])\\n' +
                        'assert (config / "telegram-upload.session").is_file()\\n' +
                        'assert config.stat().st_mode & 0o077 == 0\\n' +
                        'assert sys.stdin.read() == ""\\n' +
                        'Path(os.environ["UPLOAD_LOG"]).write_text(json.dumps(sys.argv[1:]))\\n' +
                        'sys.exit(int(os.environ["UPLOAD_STATUS"]))\\n')
                    upload.chmod(0o755)
                    '''))
                python.chmod(0o755)
                log = root / 'upload.json'
                env = dict(os.environ, PATH=str(fakebin) + ':' + os.environ['PATH'],
                           UPLOAD_PYTHON=str(python),
                           AOSP_DIR=str(root / 'aosp'), TMPDIR=str(temporary), TG_CONF=conf,
                           TG_CHAT_ID='' if scenario == 'missing chat' else '-100123',
                           UPLOAD_LOG=str(log), UPLOAD_STATUS='23' if scenario == 'upload failure' else '0')
                result = subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', script],
                                        cwd=product,
                                        env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, scenario == 'success', result.stderr)
                self.assertEqual(list(temporary.iterdir()), [], 'temporary credentials left behind')
                if scenario in ('success', 'upload failure'):
                    self.assertEqual(json.loads(log.read_text()), ['--to', '-100123', ota, ota + '.sha256'])
                else:
                    self.assertFalse(log.exists(), 'invalid inputs reached the uploader')
                if scenario == 'upload failure':
                    self.assertEqual(result.returncode, 23)


if __name__ == '__main__':
    unittest.main()
