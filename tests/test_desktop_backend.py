"""Exercise the packaged upgrade path without touching a user's app or port."""
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from workbench import app_update, desktop_backend as launch


# The old process deliberately reads VERSION from disk after a bundle replacement.
SERVER = """
from http.server import BaseHTTPRequestHandler, HTTPServer
import json, os, sys
from pathlib import Path
root = Path(__file__).parent
runtime = Path(sys.argv[3])
version = (root/'VERSION').read_text()
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        health = dict(ok=True, remote_gateway=True, version=(root/'VERSION').read_text())
        if os.getenv('VEECO_DESKTOP_PACKAGED') == '1':
            health.update(version=version, desktop_backend_pid=os.getpid())
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(health).encode())
server = HTTPServer(('127.0.0.1', int(sys.argv[5]) if len(sys.argv)>4 else 0), H)
(runtime/'port').write_text(str(server.server_port))
server.serve_forever()
"""


class DesktopUpgrade(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.runtime = base / 'Application Support' / 'Veeco' / 'runtime'
        self.runtime.mkdir(parents=True)
        self.root = base / ('Veeco.app/Contents/Resources' if sys.platform == 'darwin' else 'resources') / 'backend'
        self.root.mkdir(parents=True)
        (self.root / 'app.py').write_text(SERVER)
        (self.root / 'VERSION').write_text('0.5.0')
        self.db = sqlite3.connect(self.runtime / 'workbench.sqlite3')
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE tasks (status TEXT)')
        self.enterContext(patch.object(app_update, 'ROOT', self.root))
        self.enterContext(patch.object(app_update, 'PACKAGED_VERSION', None))

    def start_old(self, packaged=False):
        old = subprocess.Popen(
            [sys.executable, str(self.root/'app.py'), 'serve', '--data', str(self.runtime)],
            env={**os.environ, 'VEECO_DESKTOP_PACKAGED': '1' if packaged else '0'},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )
        self.addCleanup(self.stop, old)
        # Reap this direct child like the OS reaps a detached process.
        threading.Thread(target=old.wait, daemon=True).start()
        for _ in range(200):
            if (self.runtime/'port').exists() and (port := (self.runtime/'port').read_text()):
                self.port = int(port)
                break
            time.sleep(0.02)
        else:
            self.fail('test listener did not start')
        (self.root/'VERSION').write_text('0.5.4')
        return old

    @staticmethod
    def stop(child):
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=4)

    def test_legacy_and_versioned_handoff(self):
        for packaged in [False, True]:
            with self.subTest(packaged=packaged):
                (self.runtime/'port').unlink(missing_ok=True)
                (self.root/'VERSION').write_text('0.5.0')
                old = self.start_old(packaged)
                self.assertEqual(launch._health(self.port)['version'], '0.5.0' if packaged else '0.5.4')
                child = launch.ensure_backend(self.runtime, '0.5.4', self.port)
                self.addCleanup(self.stop, child)
                self.assertIsNotNone(old.poll())
                health = launch._health(self.port)
                self.assertEqual(health['desktop_backend_pid'], child.pid)
                self.assertEqual(health['version'], '0.5.4')
                self.assertIsNone(launch.ensure_backend(self.runtime, '0.5.4', self.port))
                self.assertIsNone(child.poll())
                self.stop(child)

    def test_busy_foreign_and_downgrade_leave_listener_alive(self):
        old = self.start_old(packaged=True)
        with self.assertRaisesRegex(launch.LaunchError, 'occupied'):
            launch.ensure_backend(self.runtime.parent / 'another', '0.5.4', self.port)
        for status in ['running', 'publishing']:
            self.db.execute('INSERT INTO tasks VALUES (?)', (status,))
            self.db.commit()
            with self.assertRaisesRegex(launch.LaunchError, 'busy'):
                launch.ensure_backend(self.runtime, '0.5.4', self.port)
            self.db.execute('DELETE FROM tasks')
            self.db.commit()
        (self.root/'VERSION').write_text('0.4.0')
        with self.assertRaisesRegex(launch.LaunchError, 'newer'):
            launch.ensure_backend(self.runtime, '0.4.0', self.port)
        (self.root/'VERSION').write_text('0.5.0')
        launch.ensure_backend(self.runtime, '0.5.0', self.port)
        self.assertEqual(launch._health(self.port)['desktop_backend_pid'], old.pid)

    def test_wrong_bundle_and_listener_race_do_not_signal(self):
        old = self.start_old()
        with self.assertRaisesRegex(launch.LaunchError, 'bundle'):
            launch.ensure_backend(self.runtime, '0.5.5', self.port)
        with patch.object(launch, '_owner', side_effect=[old.pid, old.pid + 1]), patch.object(os, 'kill') as kill:
            with self.assertRaisesRegex(launch.LaunchError, 'occupied'):
                launch.ensure_backend(self.runtime, '0.5.4', self.port)
            kill.assert_not_called()
        self.assertIsNone(old.poll())

    def test_packaged_version_frozen_at_import(self):
        script = """
from workbench import app_update
from pathlib import Path
import sys
before = app_update.current_version()
app_update.ROOT = Path(sys.argv[1])
assert app_update.current_version() == before != app_update._read_version()
"""
        (self.root/'VERSION').write_text('99.99.99')
        subprocess.run([sys.executable, '-c', script, str(self.root)], check=True,
                       env={**os.environ, 'VEECO_DESKTOP_PACKAGED': '1'})
