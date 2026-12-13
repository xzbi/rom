import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]


class BuildTests(unittest.TestCase):
    def test_android_environment_allows_unset_optional_variables(self):
        self.run_build(0)

    def test_build_failure_still_stops_before_cleanup(self):
        self.run_build(7)

    def run_build(self, build_exit):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copy2(ROOT / 'build.sh', root)
            (root / 'build').mkdir()
            (root / 'build/envsetup.sh').write_text(
                'if [ -z "$BASH_VERSION" -a -z "$ZSH_VERSION" ]; then return; fi\n'
                'breakfast() { test -z "$ANDROID_OPTIONAL_BREAKFAST"; }\n'
                f'm() {{ test -z "$ANDROID_OPTIONAL_BUILD"; return {build_exit}; }}\n'
            )
            out = root / 'out/target/product/RMX2185'
            target = out / 'obj/PACKAGING/target_files_intermediates/test-target_files-test.zip'
            target.parent.mkdir(parents=True)
            with zipfile.ZipFile(target, 'w') as archive:
                for name in ('META/misc_info.txt', 'META/apkcerts.txt', 'IMAGES/system.img', 'IMAGES/boot.img', 'IMAGES/recovery.img'):
                    archive.writestr(name, 'fixture')
            intermediates = root / 'out/soong/.intermediates'
            intermediates.mkdir(parents=True)
            env = dict(os.environ)
            for name in ('ZSH_VERSION', 'ANDROID_OPTIONAL_BREAKFAST', 'ANDROID_OPTIONAL_BUILD'):
                env.pop(name, None)
            result = subprocess.run(['bash', './build.sh', 'build'], cwd=root, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, build_exit, result.stdout + result.stderr)
            self.assertNotIn('unbound variable', result.stderr)
            self.assertEqual(intermediates.exists(), bool(build_exit))


if __name__ == '__main__':
    unittest.main()
