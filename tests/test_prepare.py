import contextlib
import importlib.util
import io
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
spec = importlib.util.spec_from_file_location('pruning', SCRIPTS / 'prune-source.py')
pruning = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pruning)


class PruningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for name in ('build/soong/cc/config/global.go',
                     'device/realme/RMX2185/BoardConfig.mk'):
            self.put(name, 'config')
        for version in pruning.KEEP_CLANG:
            self.put('prebuilts/clang/host/linux-x86/clang-' + version + '/bin/clang', 'compiler')
        for name in ('clang-stable', 'llvm-binutils-stable', 'soong'):
            (self.root / 'prebuilts/clang/host/linux-x86' / name).mkdir()
        for version in (8, 9, 11):
            self.put(f'prebuilts/jdk/jdk{version}/linux-x86/bin/java', 'java')
        self.put('prebuilts/rust/linux-x86/1.40.0/bin/rustc', 'rust')
        for variant in ('live', 'latest'):
            self.put('prebuilts/remoteexecution-client/' + variant + '/rewrapper', 'RBE')
        jars = [f'required/{n}.jar' for n in range(12)]
        self.put('prebuilts/gradle-plugin/Android.bp', '\n'.join('"' + p + '"' for p in jars))
        for p in jars:
            self.put('prebuilts/gradle-plugin/' + p, 'required')
        self.put('prebuilts/gradle-plugin/unused/old.jar', 'remove')
        self.put('prebuilts/gradle-plugin/unused/LICENSE', 'legal')
        self.put('prebuilts/jdk/jdk11/darwin-x86/Android.bp', 'filegroups')
        self.put('prebuilts/jdk/jdk11/darwin-x86/NOTICE', 'legal')
        self.put('prebuilts/jdk/jdk11/darwin-x86/bin/java', 'macOS')
        self.put('prebuilts/clang/host/linux-x86/clang-r370808/bin/clang', 'old')
        self.put('tools/dexter/testdata/golden', 'fixture')

    def put(self, name, value):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(value)
        return p

    def run_prune(self, apply):
        with contextlib.redirect_stdout(io.StringIO()):
            return pruning.prune(self.root, apply)

    def test_dry_run_does_not_delete(self):
        self.run_prune(False)
        self.assertTrue((self.root / 'tools/dexter/testdata/golden').is_file())
        self.assertTrue((self.root / 'prebuilts/gradle-plugin/unused/old.jar').is_file())

    def test_apply_preserves_required_files_and_rbe(self):
        self.run_prune(True)
        self.assertFalse((self.root / 'tools/dexter/testdata').exists())
        self.assertFalse((self.root / 'prebuilts/gradle-plugin/unused/old.jar').exists())
        self.assertFalse((self.root / 'prebuilts/jdk/jdk11/darwin-x86/bin/java').exists())
        for name in ('prebuilts/jdk/jdk11/darwin-x86/Android.bp',
                     'prebuilts/jdk/jdk11/darwin-x86/NOTICE',
                     'prebuilts/gradle-plugin/unused/LICENSE',
                     'prebuilts/remoteexecution-client/live/rewrapper'):
            self.assertTrue((self.root / name).is_file(), name)
        self.assertEqual(len(list((self.root / 'prebuilts/gradle-plugin').rglob('*.jar'))), 12)
        # A second run must remain safe.
        self.run_prune(True)

    def test_unknown_gradle_layout_aborts_before_delete(self):
        self.put('prebuilts/gradle-plugin/Android.bp', 'unknown module')
        with self.assertRaises(ValueError):
            self.run_prune(True)
        self.assertTrue((self.root / 'tools/dexter/testdata/golden').is_file())

    def test_candidate_with_build_metadata_aborts(self):
        for name in ('Android.bp', 'Android.mk', 'Blueprint', 'METADATA', 'OWNERS'):
            with self.subTest(name=name):
                metadata = self.put('tools/dexter/testdata/' + name, 'new dependency')
                with self.assertRaises(ValueError):
                    self.run_prune(True)
                self.assertTrue((self.root / 'prebuilts/gradle-plugin/unused/old.jar').is_file())
                metadata.unlink()

    def test_old_clang_python_package_metadata_does_not_block_pruning(self):
        for version in ('r377782c', 'r377782d'):
            for package in ('pip-19.2.3', 'setuptools-41.2.0'):
                self.put(f'prebuilts/clang/host/linux-x86/clang-{version}/'
                         f'python3/lib/python3.8/site-packages/{package}.dist-info/METADATA',
                         'Python package metadata')
        self.run_prune(True)
        for version in ('r377782c', 'r377782d'):
            self.assertFalse((self.root / 'prebuilts/clang/host/linux-x86' /
                              ('clang-' + version)).exists())

    def test_only_subproject_payloads_remain_whole_pruning_candidates(self):
        expected = {
            'prebuilts/clang/host/linux-x86/clang-' + v
            for v in ('r370808', 'r370808b', 'r377782b', 'r377782c', 'r377782d')
        } | {'prebuilts/rust/linux-x86/1.34.2', 'tools/dexter/testdata'}
        self.assertEqual(set(pruning.WHOLE), expected)
        for name in expected:
            self.put(name + '/payload', 'unused')
        self.run_prune(True)
        for name in expected:
            self.assertFalse((self.root / name).exists(), name)

    def test_missing_required_jdk_aborts_before_cleanup(self):
        import shutil
        shutil.rmtree(self.root / 'prebuilts/jdk/jdk8/linux-x86')
        with self.assertRaises(ValueError):
            self.run_prune(True)
        self.assertTrue((self.root / 'tools/dexter/testdata/golden').is_file())

    def test_linked_cleanup_parent_aborts(self):
        import shutil
        with tempfile.TemporaryDirectory() as directory:
            outside = Path(directory)
            (outside / 'testdata').mkdir()
            marker = outside / 'testdata/keep'
            marker.write_text('outside')
            shutil.rmtree(self.root / 'tools/dexter')
            (self.root / 'tools/dexter').symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ValueError):
                self.run_prune(True)
            self.assertEqual(marker.read_text(), 'outside')

    def test_rbe_payload_is_never_a_pruning_candidate(self):
        payload = self.put('prebuilts/remoteexecution-client/darwin-x86/payload', 'keep RBE')
        self.run_prune(True)
        self.assertEqual(payload.read_text(), 'keep RBE')


class SafetyTests(unittest.TestCase):
    def test_setup_pins_manifest_with_build_only_and_darwin_exclusions(self):
        setup = (SCRIPTS.parent / 'setup_rom.sh').read_text()
        self.assertIn(
            'clone https://github.com/bimuafaq/local_manifests.git '
            '29ce28719d7c7bc2dd29008e4de49d28772a9341 rom', setup)
        self.assertLess(setup.index('cp rom/lineageos-18.1/*.xml'),
                        setup.index('repo sync -c'))

    def test_setup_rejects_nonempty_checkout(self):
        import os
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            aosp = root / 'aosp'
            aosp.mkdir()
            marker = aosp / 'keep-me'
            marker.write_text('existing source')
            fakebin = root / 'bin'
            fakebin.mkdir()
            repo = fakebin / 'repo'
            repo.write_text('#!/bin/sh\nexit 99\n')
            repo.chmod(0o755)
            env = dict(os.environ, AOSP_DIR=str(aosp), PREP_REPORT_DIR=str(root / 'reports'),
                       PATH=str(fakebin) + ':' + os.environ['PATH'])
            result = subprocess.run(['bash', str(SCRIPTS.parent / 'setup_rom.sh')],
                                    env=env, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('must be empty', result.stderr)
            self.assertEqual(marker.read_text(), 'existing source')

    def test_debloat_rejects_non_hosted_runner(self):
        import os
        env = dict(os.environ, GITHUB_ACTIONS='false', RUNNER_ENVIRONMENT='self-hosted')
        result = subprocess.run(['bash', str(SCRIPTS / 'debloat-runner.sh')],
                                env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Refusing cleanup', result.stderr)

    def test_hosted_debloat_plan_without_executing_cleanup(self):
        import os
        env = dict(os.environ, GITHUB_ACTIONS='true', RUNNER_ENVIRONMENT='github-hosted')
        result = subprocess.run(['bash', str(SCRIPTS / 'debloat-runner.sh'), '--dry-run'],
                                env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in ('/opt/actionarchivecache', '/opt/hostedtoolcache/go',
                     '/usr/local/lib/android/sdk', '/opt/pipx/venvs/ansible-core'):
            self.assertIn('Would remove: ' + name, result.stdout)
        for name in ('/opt/runner-cache', '/opt/hca', '/usr/local/bin/node',
                     '/usr/bin/python3'):
            self.assertNotIn('Would remove: ' + name, result.stdout)


class WorkflowTests(unittest.TestCase):
    def test_no_custom_timeout_shortens_the_hosted_job_limit(self):
        workflow = (SCRIPTS.parent / '.github/workflows/build.yml').read_text()
        build = (SCRIPTS / 'build.sh').read_text()
        self.assertNotIn('timeout-minutes:', workflow)
        self.assertNotIn('TIMEOUT', workflow)
        self.assertNotIn('TIMEOUT', build)
        self.assertNotRegex(build, r'(?m)^timeout\s')

    def test_only_manual_build_workflow_remains(self):
        workflows = SCRIPTS.parent / '.github/workflows'
        self.assertEqual({p.name for p in workflows.iterdir()}, {'build.yml'})
        workflow = (workflows / 'build.yml').read_text()
        self.assertIn('  workflow_dispatch:', workflow)
        self.assertNotIn('  push:', workflow)
        self.assertNotIn('  pull_request:', workflow)
        self.assertNotIn('  schedule:', workflow)

    def test_build_uploads_to_telegram_without_release_or_remote(self):
        workflow = (SCRIPTS.parent / '.github/workflows/build.yml').read_text()
        self.assertIn('TG_CONF: ${{ secrets.TELEGRAM_UPLOAD_CONF }}', workflow)
        self.assertIn('TG_CHAT_ID: ${{ secrets.TELEGRAM_CHAT_ID }}', workflow)
        self.assertIn('if: ${{ success() }}', workflow)
        self.assertIn('lineage-*-RMX2185-signed.zip.sha256', workflow)
        self.assertNotIn('softprops/', workflow)
        self.assertNotIn('secrets.PAT', workflow)
        self.assertNotIn('contents: write', workflow)
        self.assertNotIn('actions/github-script', workflow)
        self.assertNotIn('gh release', workflow)
        self.assertIn('./setup_rom.sh', workflow)
        self.assertIn('./build.sh', workflow)
        self.assertNotIn('tailscale/', workflow)
        self.assertNotIn('while true', workflow)

    def test_python_310_is_set_up_only_after_build_and_cleanup(self):
        workflow = (SCRIPTS.parent / '.github/workflows/build.yml').read_text()
        setup = workflow.index('      - name: Set up Python 3.10 for Telegram')
        self.assertLess(workflow.index('      - name: Free disk'), setup)
        self.assertLess(workflow.index('      - name: Validate OTA files'), setup)
        self.assertLess(setup, workflow.index('      - name: Upload to Telegram'))
        self.assertIn('uses: actions/setup-python@v7', workflow)
        self.assertIn("python-version: '3.10'", workflow)
        self.assertIn('update-environment: false', workflow)
        self.assertIn('UPLOAD_PYTHON: ${{ steps.telegram_python.outputs.python-path }}', workflow)
        self.assertIn('"$UPLOAD_PYTHON" -m venv', workflow)
        self.assertNotIn('sudo apt-get', workflow)


class UploadValidationTests(unittest.TestCase):
    def test_upload_validation_accepts_only_one_unchanged_ota_with_checksum(self):
        import hashlib
        import os
        import textwrap

        workflow = (SCRIPTS.parent / '.github/workflows/build.yml').read_text()
        script = textwrap.dedent(workflow.split('      - name: Validate OTA files\n', 1)[1]
                                 .split('        run: |\n', 1)[1].split('      - name:', 1)[0])
        for scenario in ('valid', 'missing OTA', 'multiple OTAs', 'missing checksum', 'corrupt OTA', 'empty OTA'):
            with self.subTest(scenario=scenario), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                product = root / 'out/target/product/RMX2185'
                product.mkdir(parents=True)
                ota = product / 'lineage-test-RMX2185-signed.zip'
                ota.write_bytes(b'fixture OTA bytes' if scenario != 'empty OTA' else b'')
                checksum = product / (ota.name + '.sha256')
                checksum.write_text(f'{hashlib.sha256(ota.read_bytes()).hexdigest()}  {ota.name}\n')
                if scenario == 'missing OTA':
                    ota.unlink()
                elif scenario == 'multiple OTAs':
                    (product / 'lineage-other-RMX2185-signed.zip').write_bytes(b'other')
                elif scenario == 'missing checksum':
                    checksum.unlink()
                elif scenario == 'corrupt OTA':
                    ota.write_bytes(b'changed')
                result = subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', script],
                                        cwd=product,
                                        env=dict(os.environ, AOSP_DIR=str(root)),
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, scenario == 'valid', result.stderr)


class BuildPipelineTests(unittest.TestCase):
    def run_fixture(self, build_status, valid_zip):
        import os
        import shutil
        import zipfile
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copy(SCRIPTS / 'build.sh', root / 'build.sh')
            intermediates = root / 'out/soong/.intermediates'
            intermediates.mkdir(parents=True)
            marker = intermediates / 'keep-on-failure'
            marker.write_text('compiled')
            product = root / 'out/target/product/RMX2185'
            target = product / 'obj/PACKAGING/target_files_intermediates/rom-target_files-test.zip'
            target.parent.mkdir(parents=True)
            if valid_zip:
                with zipfile.ZipFile(target, 'w') as archive:
                    for name in ('META/misc_info.txt', 'META/apkcerts.txt', 'IMAGES/system.img',
                                 'IMAGES/boot.img', 'IMAGES/recovery.img'):
                        archive.writestr(name, 'fixture')
            else:
                target.write_text('bad ZIP')
            original = target.read_bytes()
            build = root / 'build'
            build.mkdir()
            (build / 'envsetup.sh').write_text(
                'lunch() { [[ "$1" == lineage_RMX2185-user ]]; }\n'
                'm() {\n'
                '    [[ "$*" == "target-files-package otatools -j2" ]] || return 97\n'
                f'    return {build_status}\n'
                '}\n')
            hostbin = root / 'out/host/linux-x86/bin'
            hostbin.mkdir(parents=True)
            for name in ('sign_target_files_apks', 'ota_from_target_files'):
                tool = hostbin / name
                tool.write_text('#!/bin/sh\nexit 0\n')
                tool.chmod(0o755)
            resign = root / 'resign-ota.sh'
            resign.write_text('#!/bin/sh\ntouch signing-started\n')
            resign.chmod(0o755)
            env = dict(os.environ, JOBS='2', LUNCH_TARGET='lineage_RMX2185-user')
            result = subprocess.run(['bash', str(root / 'build.sh')], env=env,
                                    capture_output=True, text=True)
            self.assertEqual(target.read_bytes(), original)
            return result.returncode, marker.exists(), (root / 'signing-started').exists()

    def test_build_failure_never_cleans_or_signs(self):
        self.assertEqual(self.run_fixture(1, True), (1, True, False))

    def test_corrupt_archive_never_cleans_or_signs(self):
        status, preserved, signed = self.run_fixture(0, False)
        self.assertNotEqual(status, 0)
        self.assertTrue(preserved)
        self.assertFalse(signed)

    def test_success_validates_before_cleanup_and_signing(self):
        self.assertEqual(self.run_fixture(0, True), (0, False, True))


if __name__ == '__main__':
    unittest.main()
