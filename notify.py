import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

ROOT = Path(__file__).resolve().parent
API = 'https://api.telegram.org'
INTERVAL = 60
MAX_LOG_BYTES = 45 * 1024 * 1024


def redact(text):
    for name, value in os.environ.items():
        if value and re.search(r'TOKEN|SECRET|PASSWORD|KEY|^PAT$|^TG_CONF$', name, re.I):
            text = text.replace(value, '[REDACTED]')
    return re.sub(r'\b\d{6,}:[A-Za-z0-9_-]{20,}', '[REDACTED]', text)


def log_data(path):
    with path.open('rb') as stream:
        stream.seek(max(0, path.stat().st_size - MAX_LOG_BYTES))
        return redact(stream.read().decode(errors='replace')).encode()[-MAX_LOG_BYTES:]


def api(method, fields, document=None):
    token = os.environ.get('TELEGRAM_BOT_TOKEN', '')
    chat = os.environ.get('TELEGRAM_CHAT_ID', '')
    if not token or not chat:
        return None
    try:
        fields = dict(fields, chat_id=chat)
        if document:
            boundary = uuid.uuid4().hex
            body = b''
            for name, value in fields.items():
                body += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
            body += f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{document.name}"\r\nContent-Type: text/plain\r\n\r\n'.encode()
            body += log_data(document) + f'\r\n--{boundary}--\r\n'.encode()
            content_type = f'multipart/form-data; boundary={boundary}'
        else:
            body = json.dumps(fields).encode()
            content_type = 'application/json'
        request = urllib.request.Request(f'{API}/bot{token}/{method}', data=body, headers={'Content-Type': content_type})
        with urllib.request.urlopen(request, timeout=8) as response:
            result = json.load(response)
        return result.get('result') if result.get('ok') else None
    except Exception:
        print('Telegram notification unavailable; continuing.', file=sys.stderr)
        return None


def load_state():
    try:
        return json.loads((ROOT / '.notify-state.json').read_text())
    except (OSError, ValueError):
        return {'started': time.time(), 'stage': 'Preparing'}


def save_state(state):
    (ROOT / '.notify-state.json').write_text(json.dumps(state))


def cpu_ticks():
    values = list(map(int, Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
    return sum(values), values[3] + values[4]


def resources():
    before, idle_before = cpu_ticks()
    time.sleep(0.2)
    after, idle_after = cpu_ticks()
    cpu = 100 * (1 - (idle_after - idle_before) / max(1, after - before))
    memory = {line.split(':')[0]: int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines()}
    used = (memory['MemTotal'] - memory['MemAvailable']) / 1024 / 1024
    total = memory['MemTotal'] / 1024 / 1024
    disk = shutil.disk_usage(ROOT)
    return f'CPU {cpu:.0f}% | RAM {used:.1f}/{total:.1f} GiB\nDisk {disk.used / 2**30:.1f}/{disk.total / 2**30:.1f} GiB ({disk.free / 2**30:.1f} GiB free)'


def update(state, status):
    if not os.environ.get('TELEGRAM_BOT_TOKEN') or not os.environ.get('TELEGRAM_CHAT_ID'):
        return
    try:
        now = time.time()
        elapsed = max(0, int(now - state['started']))
        stage_elapsed = max(0, int(now - state.get('stage_started', state['started'])))
        link = f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{os.environ.get('GITHUB_REPOSITORY', '')}/actions/runs/{os.environ.get('GITHUB_RUN_ID', '')}"
        text = redact(f"RMX2185 | LineageOS 18.1\n{status}: {state['stage']}\nBranch: {os.environ.get('GITHUB_REF_NAME', 'local')}\nTotal elapsed: {elapsed // 3600:02d}:{elapsed // 60 % 60:02d}:{elapsed % 60:02d}\nStage elapsed: {stage_elapsed // 3600:02d}:{stage_elapsed // 60 % 60:02d}:{stage_elapsed % 60:02d}\n{resources()}\n{link}")
        if state['stage'] == 'Build' and state.get('compile'):
            text = text.replace('\nBranch:', f"\nCompile: {state['compile']}\nBranch:", 1)
        if state.get('message_id'):
            api('editMessageText', {'message_id': state['message_id'], 'text': text, 'link_preview_options': {'is_disabled': True}})
        else:
            message = api('sendMessage', {'text': text, 'link_preview_options': {'is_disabled': True}})
            if message:
                state['message_id'] = message['message_id']
        save_state(state)
    except Exception:
        print('Telegram status update unavailable; continuing.', file=sys.stderr)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['start', 'run', 'finish'])
    parser.add_argument('args', nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        state = load_state()
    except Exception:
        state = {'started': time.time(), 'stage': 'Preparing'}
    if args.action == 'start':
        state = {'started': time.time(), 'stage': 'Preparing'}
        state['stage_started'] = state['started']
        update(state, 'Started')
        return 0
    if args.action == 'finish':
        status = args.args[0] if args.args else 'failure'
        update(state, status.upper())
        return 0
    if len(args.args) < 3 or args.args[1] != '--':
        parser.error('run requires STAGE -- COMMAND [ARGS...]')
    stage, command = args.args[0], args.args[2:]
    state['stage'] = stage
    state['stage_started'] = time.time()
    state.pop('compile', None)
    update(state, 'Running')
    stop = threading.Event()

    def monitor():
        while not stop.wait(INTERVAL):
            update(state, 'Running')

    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    log = None
    code = 1
    interrupted = 0
    try:
        try:
            directory = ROOT / 'notify-logs'
            directory.mkdir(exist_ok=True)
            log = directory / (re.sub(r'[^A-Za-z0-9_-]', '_', stage) + '.log')
            stream = log.open('w')
        except OSError:
            stream = None
            log = None
        try:
            with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace', start_new_session=True) as process:
                def terminate(signum, frame):
                    nonlocal interrupted
                    interrupted = signum
                    try:
                        os.killpg(process.pid, signum)
                        deadline = time.monotonic() + 5
                        while time.monotonic() < deadline:
                            process.poll()
                            os.killpg(process.pid, 0)
                            time.sleep(0.05)
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait()

                handlers = {sig: signal.signal(sig, terminate) for sig in (signal.SIGTERM, signal.SIGINT)}
                try:
                    assert process.stdout is not None
                    for line in process.stdout:
                        line = redact(line)
                        if stage == 'Build':
                            progress = re.search(r'\[\s*\d+%\s+\d+/\d+\]', re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', line))
                            if progress:
                                state['compile'] = progress.group()
                        print(line, end='', flush=True)
                        if stream:
                            try:
                                stream.write(line)
                            except OSError:
                                try:
                                    stream.close()
                                except OSError:
                                    pass
                                stream = None
                    code = process.wait()
                finally:
                    for sig, handler in handlers.items():
                        signal.signal(sig, handler)
        except OSError as error:
            print(f'Cannot run build command: {redact(str(error))}', file=sys.stderr)
            code = 127
        finally:
            if stream:
                try:
                    stream.close()
                except OSError:
                    pass
    finally:
        stop.set()
        thread.join(timeout=10)
    if interrupted:
        return 128 + interrupted
    if not code and state.get('compile'):
        update(state, 'Completed')
    if code:
        update(state, f'FAILED (exit {code})')
        if log and log.is_file():
            api('sendDocument', {'caption': f'{stage}: redacted log (last 45 MiB if larger)'}, log)
        error_log = Path.cwd() / 'out/error.log'
        if stage == 'Build' and error_log.is_file():
            api('sendDocument', {'caption': 'Build error.log: redacted (last 45 MiB if larger)'}, error_log)
    return code if code >= 0 else 128 - code


if __name__ == '__main__':
    sys.exit(main())
