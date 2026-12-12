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

    def test_pruning_does_not_require_or_validate_reclient(self):
        import shutil
        rbe = self.root / 'prebuilts/remoteexecution-client'
        shutil.rmtree(rbe)
        result = self.run_prune(True)
        self.assertFalse(rbe.exists())
        self.assertFalse(any(name.startswith('rbe_') for name in result))

    def test_rbe_payload_is_never_a_pruning_candidate(self):
        payload = self.put('prebuilts/remoteexecution-client/darwin-x86/payload', 'keep RBE')
        self.run_prune(True)
        self.assertEqual(payload.read_text(), 'keep RBE')


class SafetyTests(unittest.TestCase):
    def test_setup_uses_direct_commands_without_preflight_or_helpers(self):
        setup = (SCRIPTS.parent / 'build.sh').read_text()
        self.assertIn(
            'git clone --depth=1 -b main https://github.com/bimuafaq/local_manifests.git '
            '.repo/local_manifests', setup)
        self.assertLess(setup.index('cp .repo/local_manifests/lineageos-18.1/*.xml'),
                        setup.index('repo sync -c'))
        self.assertIn('.repo/local_manifests/lineageos-18.1/patches/patches_apply.sh',
                      [line.strip() for line in setup.splitlines()])
        self.assertIn('rm -rf prebuilts/remoteexecution-client/{latest,live}', setup)
        self.assertIn('wget -qO- https://github.com/bimuafaq/android_vendor_extra/releases/'
                      'download/reclient/reclient.tar.gz | tar -xz -C prebuilts/remoteexecution-client/',
                      setup)
        for removed in ('clone() {', 'apply-patches.py', 'aosp_path', 'free_kib',
                        'must be empty', 'Check out signing keys', 'tarfile', 'mktemp'):
            self.assertNotIn(removed, setup)
        self.assertFalse((SCRIPTS / 'apply-patches.py').exists())
        self.assertIn(' wget ', (SCRIPTS / 'install-deps.sh').read_text())

    def test_build_leaves_source_directory_to_the_caller(self):
        build = (SCRIPTS.parent / 'build.sh').read_text()
        self.assertNotIn('$AOSP_DIR', build)
        self.assertNotIn('export AOSP_DIR=', build)

    def test_dependencies_create_aosp_without_replacing_existing_files(self):
        import os
        import sys

        with tempfile.TemporaryDirectory(prefix='rom deps ') as directory:
            root = Path(directory)
            fakebin = root / 'bin'
            fakebin.mkdir()
            commands = {
                'uname': '#!/usr/bin/env bash\necho x86_64\n',
                'sudo': '#!/usr/bin/env bash\nexit 0\n',
                'sha256sum': '#!/usr/bin/env bash\ncat >/dev/null\n',
                'curl': f'#!{sys.executable}\nimport pathlib, sys\n'
                        'pathlib.Path(sys.argv[sys.argv.index("-o") + 1]).write_text("fixture")\n',
            }
            for name, content in commands.items():
                path = fakebin / name
                path.write_text(content)
                path.chmod(0o755)
            env = dict(os.environ, PATH=str(fakebin) + ':' + os.environ['PATH'], TMPDIR=str(root))
            for existing in (False, True):
                with self.subTest(existing=existing):
                    result = subprocess.run(['bash', str(SCRIPTS / 'install-deps.sh')],
                                            cwd=root, env=env, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertTrue((root / 'aosp').is_dir())
                    marker = root / 'aosp/keep'
                    if existing:
                        self.assertEqual(marker.read_text(), 'preserve')
                    else:
                        marker.write_text('preserve')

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
        build = (SCRIPTS.parent / 'build.sh').read_text()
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
        self.assertNotIn('contents: write', workflow)
        self.assertNotIn('actions/github-script', workflow)
        self.assertNotIn('gh release', workflow)
        self.assertNotIn('setup_rom.sh', workflow)
        self.assertIn('./build.sh', workflow)
        self.assertNotIn('tailscale/', workflow)
        self.assertNotIn('while true', workflow)

    def test_private_keys_checkout_uses_pat_inside_workspace_before_build(self):
        workflow = (SCRIPTS.parent / '.github/workflows/build.yml').read_text()
        self.assertIn('AOSP_DIR: ${{ github.workspace }}/aosp', workflow)
        checkout = workflow.split('      - name: Check out private signing keys\n', 1)[1]
        checkout = checkout.split('      - name:', 1)[0]
        for setting in ('uses: actions/checkout@v7', 'repository: bimuafaq/keys',
                        'path: ${{ env.AOSP_DIR }}/vendor/lineage-priv/keys',
                        'token: ${{ secrets.PAT }}', 'persist-credentials: false',
                        'fetch-depth: 1'):
            self.assertIn(setting, checkout)
        self.assertEqual(workflow.count('secrets.PAT'), 1)
        self.assertLess(workflow.index('      - name: Check out private signing keys\n'),
                        workflow.index('        run: ../build.sh'))
        build = (SCRIPTS.parent / 'build.sh').read_text()
        self.assertNotIn('$HOME', build)
        self.assertNotIn('https://github.com/bimuafaq/keys.git', build)
        self.assertIn('/aosp/', (SCRIPTS.parent / '.gitignore').read_text().splitlines())

    def test_unified_entrypoint_has_fixed_jobs_and_no_legacy_wrappers(self):
        self.assertFalse((SCRIPTS.parent / 'setup_rom.sh').exists())
        self.assertFalse((SCRIPTS / 'build.sh').exists())
        self.assertFalse((SCRIPTS / 'resign-ota.sh').exists())
        build = (SCRIPTS.parent / 'build.sh').read_text()
        workflow = (SCRIPTS.parent / '.github/workflows/build.yml').read_text()
        actions = [line.strip().removeprefix('run: ../build.sh ')
                   for line in workflow.splitlines() if 'run: ../build.sh' in line]
        self.assertEqual(actions, ['sync', 'build', 'signed'])
        build_step = workflow.split('      - name: Build target-files and otatools\n', 1)[1]
        self.assertIn('BB_API_KEY: ${{ secrets.BB_API_KEY }}',
                      build_step.split('      - name:', 1)[0])
        self.assertIn('case "${1:-}" in', build)
        self.assertIn('sign_target_files_apks -o -d "$KEYS"', build)
        self.assertIn('ota_from_target_files --path "$HOST"', build)
        self.assertNotIn('JOBS:', workflow)
        self.assertIn('repo sync -c -j4 ', build)
        self.assertIn('breakfast RMX2185 user', build)
        self.assertIn('m target-files-package otatools -j4', build)
        self.assertNotIn('lunch', build)
        self.assertNotIn('JOBS', build)
        self.assertNotIn('LUNCH_TARGET', build)

    def test_rom_stages_run_from_aosp(self):
        workflow = (SCRIPTS.parent / '.github/workflows/build.yml').read_text()
        for name, action in (('Sync source', 'sync'), ('Build target-files and otatools', 'build'),
                             ('Sign target-files and generate OTA', 'signed')):
            with self.subTest(action=action):
                step = workflow.split(f'      - name: {name}\n', 1)[1].split('      - name:', 1)[0]
                self.assertIn('        working-directory: aosp\n', step)
                self.assertIn(f'        run: ../build.sh {action}\n', step)

    def test_case_dispatches_to_named_stage_functions(self):
        build = (SCRIPTS.parent / 'build.sh').read_text()
        definitions, dispatch = build.split('case "${1:-}" in', 1)
        for action in ('sync', 'build', 'signed'):
            self.assertIn(f'\ndo_{action}() {{\n', definitions)
            self.assertRegex(dispatch, rf'\b{action}\)\s+do_{action}\s+;;')

    def test_build_sources_envsetup_directly_without_child_bash(self):
        build = (SCRIPTS.parent / 'build.sh').read_text()
        stage = build.split('do_build() {\n', 1)[1].split('\n}\n', 1)[0]
        self.assertNotIn('bash -c', stage)
        self.assertIn('\n    source build/envsetup.sh\n', stage)
        self.assertIn('\n    breakfast RMX2185 user\n', stage)
        self.assertIn('\n    m target-files-package otatools -j4', stage)
        self.assertLess(stage.index('source build/envsetup.sh'), stage.index('breakfast RMX2185 user'))
        self.assertLess(stage.index('breakfast RMX2185 user'), stage.index('m target-files-package'))

    def test_build_failure_prints_soong_error_log(self):
        import os
        import textwrap

        workflow = (SCRIPTS.parent / '.github/workflows/build.yml').read_text()
        build_step = workflow.split('      - name: Build target-files and otatools\n', 1)[1]
        build_step = build_step.split('      - name:', 1)[0]
        self.assertIn('id: build_rom', build_step)
        self.assertNotIn('continue-on-error:', workflow)
        diagnostic = workflow.split('      - name: Show build error log\n', 1)[1]
        diagnostic = diagnostic.split('      - name:', 1)[0]
        self.assertIn("if: ${{ failure() && steps.build_rom.outcome == 'failure' }}", diagnostic)
        self.assertLess(workflow.index('      - name: Build target-files and otatools\n'),
                        workflow.index('      - name: Show build error log\n'))
        self.assertLess(workflow.index('      - name: Show build error log\n'),
                        workflow.index('      - name: Sign target-files and generate OTA\n'))
        script = textwrap.dedent(diagnostic.split('        run: |\n', 1)[1])
        for present in (True, False):
            with self.subTest(present=present), tempfile.TemporaryDirectory() as directory:
                source = Path(directory) / 'aosp with spaces'
                (source / 'out').mkdir(parents=True)
                if present:
                    (source / 'out/error.log').write_text('FAILED: fixture compiler error\n')
                result = subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', script],
                                        env=dict(os.environ, AOSP_DIR=str(source)),
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('FAILED: fixture compiler error' if present else 'error.log not found',
                              result.stdout)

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


if __name__ == '__main__':
    unittest.main()
