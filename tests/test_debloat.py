import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DebloatTests(unittest.TestCase):
    def test_dry_run_reports_docker_image_prune(self):
        result = subprocess.run(
            ['bash', str(ROOT / 'debloat-runner.sh'), '--dry-run'],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertIn('Would prune unused Docker images.', result.stdout)

    def test_node_payloads_are_removed_without_touching_runner_runtimes(self):
        result = subprocess.run(
            ['bash', str(ROOT / 'debloat-runner.sh'), '--dry-run'],
            cwd=ROOT,
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        paths = [
            line.removeprefix('Would remove: ')
            for line in result.stdout.splitlines()
            if line.startswith('Would remove: ')
        ]
        for path in (
            '/usr/local/bin/node',
            '/usr/local/lib/node_modules',
            '/opt/hostedtoolcache/node',
        ):
            self.assertIn(path, paths)
        self.assertFalse(any(path.startswith('/home/runner/actions-runner/') for path in paths))
        self.assertFalse(any(path.startswith('/opt/runner-cache/') for path in paths))
        self.assertNotIn('/opt/hostedtoolcache', paths)


if __name__ == '__main__':
    unittest.main(verbosity=2)
