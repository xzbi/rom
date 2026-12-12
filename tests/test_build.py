"""Run sync/build/signed separately; only network/build tools are faked."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import unittest
import zipfile

from test_prepare import pruning

BOT = Path(__file__).resolve().parents[1]


class BuildPipelineTests(unittest.TestCase):
    def run_fixture(self, build_status=0, valid_zip=True, sync_status=0, breakfast_status=0,
                    workspace=True, download_status=0, patch_status=0,
                    sign_status=0, ota_status=0, valid_ota=True, signed_only=False,
                    pipeline_build=False):
        self.assertTrue((BOT / 'build.sh').is_file(), 'Missing unified root build.sh')
        with tempfile.TemporaryDirectory(prefix='rom build ') as directory:
            root = Path(directory)
            bot = root if workspace else root / 'bot'
            shutil.copytree(BOT / 'scripts', bot / 'scripts')
            shutil.copy(BOT / 'build.sh', bot / 'build.sh')
            source = root / 'aosp'
            template = root / 'template'
            fakebin = root / 'bin'
            fakebin.mkdir()
            events = root / 'events.jsonl'
            keys = source / 'vendor/lineage-priv/keys'
            keys.mkdir(parents=True)
            (keys / '.git').mkdir()
            (keys / '.git/HEAD').write_text('private checkout fixture')
            for key in ('releasekey', 'platform', 'shared', 'media'):
                for ext in ('pk8', 'x509.pem'):
                    (keys / (key + '.' + ext)).write_text('private fixture')

            def put(name, content, executable=False):
                path = template / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
                if executable:
                    path.chmod(0o755)
                return path

            for name in ('build/soong/cc/config/global.go',
                         'device/realme/RMX2185/BoardConfig.mk'):
                put(name, 'fixture')
            for version in pruning.KEEP_CLANG:
                put(f'prebuilts/clang/host/linux-x86/clang-{version}/bin/clang', 'compiler')
            for name in ('clang-stable', 'llvm-binutils-stable', 'soong'):
                (template / 'prebuilts/clang/host/linux-x86' / name).mkdir()
            for version in (8, 9, 11):
                put(f'prebuilts/jdk/jdk{version}/linux-x86/bin/java', 'java')
            put('prebuilts/rust/linux-x86/1.40.0/bin/rustc', 'rust')
            jars = [f'required/{n}.jar' for n in range(12)]
            put('prebuilts/gradle-plugin/Android.bp', '\n'.join(f'"{p}"' for p in jars))
            for name in jars:
                put('prebuilts/gradle-plugin/' + name, 'required')
            put('tools/dexter/testdata/golden', 'prune me')
            put('prebuilts/remoteexecution-client/latest/stale', 'remove')
            put('prebuilts/remoteexecution-client/live/stale', 'remove')
            put('out/soong/.intermediates/keep-on-failure', 'compiled')
            put('out/target/product/RMX2185/symbols/keep-on-failure', 'symbols')
            put('build/envsetup.sh', textwrap.dedent('''\
                # Android envsetup is not nounset-safe.
                : "$UNSET_ANDROID_VARIABLE"
                breakfast() {
                    [[ "$*" == 'RMX2185 user' ]] || return 96
                    test ! -e tools/dexter/testdata || return 95
                    test ! -e .repo || return 94
                    echo breakfast >> "$STAGES"
                    return "$BREAKFAST_STATUS"
                }
                m() {
                    [[ "$*" == 'target-files-package otatools -j4' ]] || return 97
                    echo build >> "$STAGES"
                    if [[ "$PIPELINE_BUILD" == 1 ]]; then
                        (exit "$BUILD_STATUS") | cat
                    else
                        return "$BUILD_STATUS"
                    fi
                }
                '''))
            target_rel = ('out/target/product/RMX2185/obj/PACKAGING/'
                          'target_files_intermediates/rom-target_files-test.zip')
            target = put(target_rel, 'bad ZIP')
            if valid_zip:
                with zipfile.ZipFile(target, 'w') as archive:
                    for name in ('META/misc_info.txt', 'META/apkcerts.txt', 'IMAGES/system.img',
                                 'IMAGES/boot.img', 'IMAGES/recovery.img'):
                        archive.writestr(name, 'fixture')
            original = target.read_bytes()
            put('out/host/linux-x86/bin/sign_target_files_apks',
                f'#!{sys.executable}\nimport os, pathlib, shutil, sys\n'
                'assert not pathlib.Path("out/soong/.intermediates").exists()\n'
                'assert not pathlib.Path("out/target/product/RMX2185/symbols").exists()\n'
                'root = pathlib.Path.cwd()\n'
                'assert sys.argv[1:4] == ["-o", "-d", str(root / "vendor/lineage-priv/keys")]\n'
                'assert os.environ["JAVA_HOME"] == str(root / "prebuilts/jdk/jdk11/linux-x86")\n'
                'with open(os.environ["STAGES"], "a") as log: log.write("sign\\n")\n'
                'if int(os.environ["SIGN_STATUS"]): sys.exit(int(os.environ["SIGN_STATUS"]))\n'
                'shutil.copyfile(sys.argv[-2], sys.argv[-1])\n', True)
            put('out/host/linux-x86/bin/ota_from_target_files',
                f'#!{sys.executable}\nimport os, pathlib, sys, zipfile\n'
                'root = pathlib.Path.cwd()\n'
                'assert sys.argv[1:5] == ["--path", str(root / "out/host/linux-x86"), '
                '"-k", str(root / "vendor/lineage-priv/keys/releasekey")]\n'
                'with open(os.environ["STAGES"], "a") as log: log.write("ota\\n")\n'
                'if int(os.environ["OTA_STATUS"]): sys.exit(int(os.environ["OTA_STATUS"]))\n'
                'with zipfile.ZipFile(sys.argv[-1], "w") as z:\n'
                '    z.writestr("META-INF/com/android/metadata" if os.environ["VALID_OTA"] == "1" '
                'else "missing-metadata", "fixture")\n', True)

            # Deliberately no live/latest rewrapper: installation must not validate them.
            payload = root / 'payload'
            payload.write_text('unverified fixture client')
            client = root / 'client.tar.gz'
            with tarfile.open(client, 'w:gz') as archive:
                archive.add(payload, arcname='live/payload')

            prelude = (f'#!{sys.executable}\n' +
                       'import json, os, pathlib, shutil, sys\n'
                       'args = sys.argv[1:]\n'
                       'with open(os.environ["EVENTS"], "a") as log:\n'
                       '    log.write(json.dumps([pathlib.Path(__file__).name, args]) + "\\n")\n')
            commands = {
                'df': 'print("Filesystem 1024-blocks Used Available Capacity Mounted on")\n'
                      'print("fixture 999999999 0 999999999 0% /")\n',
                'repo': 'if args[0] == "sync":\n'
                        '    manifest = pathlib.Path(".repo/local_manifests")\n'
                        '    assert {p.name for p in manifest.iterdir()} == {"lineageos-18.1", "setup_device.xml"}\n'
                        '    if int(os.environ["SYNC_STATUS"]): sys.exit(int(os.environ["SYNC_STATUS"]))\n'
                        '    shutil.copytree(os.environ["TEMPLATE"], pathlib.Path.cwd(), dirs_exist_ok=True)\n'
                        'elif args[0] == "manifest":\n'
                        '    pathlib.Path(args[args.index("-o") + 1]).write_text("<manifest/>\\n")\n',
                'wget': 'assert args == ["-qO-", "https://github.com/bimuafaq/android_vendor_extra/releases/download/reclient/reclient.tar.gz"]\n'
                        'sys.stdout.buffer.write(pathlib.Path(os.environ["CLIENT"]).read_bytes())\n'
                        'sys.exit(int(os.environ["DOWNLOAD_STATUS"]))\n',
                'git': 'assert args[0] == "clone", args\n'
                       'dest = pathlib.Path(args[-1])\n'
                       'dest.mkdir(parents=True)\n'
                       'if dest.name == "local_manifests":\n'
                       '        for name in (".git", "lineageos-17.1", "aosp-11"):\n'
                       '            (dest / name).mkdir()\n'
                       '        (dest / "README.md").write_text("remove")\n'
                       '        p = dest / "lineageos-18.1"\n'
                       '        (p / "patches").mkdir(parents=True)\n'
                       '        (p / "setup_device.xml").write_text("<manifest/>\\n")\n'
                       '        patch = p / "patches/patches_apply.sh"\n'
                       '        patch.write_text(\'#!/usr/bin/env bash\\n[[ "$PWD" == "$EXPECTED_SOURCE" ]] || exit 98\\n'
                       'test -f build/soong/cc/config/global.go || exit 99\\n'
                       'echo patch >> "$STAGES"\\nexit "$PATCH_STATUS"\\n\')\n'
                       '        patch.chmod(0o755)\n'
                       'elif dest.name == "extra":\n'
                       '        (dest / "vendorsetup.sh").write_text("export BB_API_KEY=upstream-placeholder\\n")\n',
            }
            for name, script in commands.items():
                path = fakebin / name
                path.write_text(prelude + script)
                path.chmod(0o755)
            stages = root / 'stages'
            env = dict(os.environ, HOME=str(root / 'unused home'), GITHUB_WORKSPACE=str(root),
                       EXPECTED_SOURCE=str(source),
                       PREP_REPORT_DIR=str(root / 'reports'),
                       REMOVE_REPO_METADATA='1', PATH=str(fakebin) + ':' + os.environ['PATH'],
                       TEMPLATE=str(template), CLIENT=str(client), EVENTS=str(events), STAGES=str(stages),
                       BUILD_STATUS=str(build_status), SYNC_STATUS=str(sync_status),
                       BREAKFAST_STATUS=str(breakfast_status), JOBS='99', SYNC_JOBS='99',
                       DOWNLOAD_STATUS=str(download_status), PATCH_STATUS=str(patch_status),
                       SIGN_STATUS=str(sign_status), OTA_STATUS=str(ota_status),
                       VALID_OTA=str(int(valid_ota)), PIPELINE_BUILD=str(int(pipeline_build)),
                       LUNCH_TARGET='invalid-ignored')
            env.pop('AOSP_DIR', None)
            env.pop('KEYS_DIR', None)
            if not workspace:
                env.pop('GITHUB_WORKSPACE', None)
            if signed_only:
                shutil.copytree(template, source, dirs_exist_ok=True)
                shutil.rmtree(source / 'out/soong/.intermediates')
                shutil.rmtree(source / 'out/target/product/RMX2185/symbols')
            for action in (('signed',) if signed_only else ('sync', 'build', 'signed')):
                result = subprocess.run(['bash', '../build.sh' if workspace else str(bot / 'build.sh'), action],
                                        cwd=source, env=env,
                                        capture_output=True, text=True)
                if result.returncode:
                    break
                if action == 'sync':
                    self.assertTrue((source / 'out/soong/.intermediates/keep-on-failure').exists())
                    self.assertFalse(list(source.glob('out/target/product/RMX2185/*signed.zip')))
                    self.assertEqual(stages.read_text().splitlines(), ['patch'])
                elif action == 'build':
                    self.assertFalse((source / 'out/soong/.intermediates').exists())
                    self.assertFalse(list(source.glob('out/target/product/RMX2185/*signed.zip')))
                    self.assertEqual(stages.read_text().splitlines(), ['patch', 'breakfast', 'build'])
            self.assertFalse((root / 'unused home').exists(), 'Source was created under HOME')
            self.assertFalse((source / 'aosp').exists(), 'Nested source directory was created')
            if not any((build_status, sync_status, breakfast_status, download_status, patch_status,
                        sign_status, ota_status)) and valid_zip and valid_ota:
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                product = source / 'out/target/product/RMX2185'
                checksums = list(product.glob('lineage-*-signed.zip.sha256'))
                self.assertEqual(len(checksums), 1)
                checksum = subprocess.run(['sha256sum', '-c', checksums[0].name], cwd=product,
                                          capture_output=True, text=True)
                self.assertEqual(checksum.returncode, 0, checksum.stdout + checksum.stderr)
            self.assertFalse((source / 'build.sh').exists(), 'Build entry point was copied into source')
            self.assertFalse((source / 'resign-ota.sh').exists())
            if not sync_status and not signed_only:
                self.assertEqual((source / target_rel).read_bytes(), original)
                if not patch_status:
                    self.assertEqual((source / 'prebuilts/remoteexecution-client/live/payload').read_text(),
                                     'unverified fixture client')
                    self.assertFalse((source / 'prebuilts/remoteexecution-client/latest/stale').exists())
                    self.assertFalse((source / 'prebuilts/remoteexecution-client/live/stale').exists())
                    self.assertEqual((source / 'vendor/extra/vendorsetup.sh').read_text(),
                                     'export BB_API_KEY=upstream-placeholder\n')
                self.assertTrue((root / 'reports/manifest-resolved.xml').is_file())
                self.assertEqual((root / 'reports/prune.json').is_file(),
                                 not (patch_status or download_status))
                for key in keys.glob('*.pk8'):
                    self.assertEqual((source / 'vendor/lineage-priv/keys' / key.name).read_text(),
                                     'private fixture', 'Checked-out signing keys were not used')
                self.assertEqual((keys / '.git/HEAD').read_text(), 'private checkout fixture')
            calls = [json.loads(line) for line in events.read_text().splitlines()] if events.exists() else []
            self.assertFalse(any('https://github.com/bimuafaq/keys.git' in args
                                 for tool, args in calls if tool == 'git'))
            if signed_only:
                self.assertEqual(calls, [], 'Signing invoked source preparation tools')
            else:
                self.assertIn(['repo', ['sync', '-c', '-j4', '--no-clone-bundle', '--no-tags',
                                        '--optimized-fetch']], calls)
            return (result, (source / 'out/soong/.intermediates/keep-on-failure').exists(),
                    list(source.glob('out/target/product/RMX2185/lineage-*-signed.zip.sha256')),
                    stages.read_text().splitlines() if stages.exists() else [])

    def test_success_prepares_builds_validates_cleans_and_signs(self):
        result, preserved, signed, stages = self.run_fixture()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(preserved)
        self.assertEqual(len(signed), 1)
        self.assertEqual(stages, ['patch', 'breakfast', 'build', 'sign', 'ota'])

    def test_local_stages_use_current_directory_without_github_workspace(self):
        result, preserved, signed, stages = self.run_fixture(workspace=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(preserved)
        self.assertEqual(len(signed), 1)
        self.assertEqual(stages, ['patch', 'breakfast', 'build', 'sign', 'ota'])

    def test_build_failure_never_cleans_or_signs(self):
        result, preserved, signed, stages = self.run_fixture(build_status=23)
        self.assertEqual(result.returncode, 23, result.stdout + result.stderr)
        self.assertTrue(preserved)
        self.assertEqual(signed, [])
        self.assertEqual(stages, ['patch', 'breakfast', 'build'])

    def test_corrupt_archive_never_cleans_or_signs(self):
        result, preserved, signed, _ = self.run_fixture(valid_zip=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(preserved)
        self.assertEqual(signed, [])

    def test_build_pipeline_failure_reports_original_status_and_stops(self):
        result, preserved, signed, stages = self.run_fixture(build_status=23, pipeline_build=True)
        self.assertEqual(result.returncode, 23, result.stdout + result.stderr)
        self.assertIn('Build stage exit status: 23', result.stderr)
        self.assertTrue(preserved)
        self.assertEqual(signed, [])
        self.assertEqual(stages, ['patch', 'breakfast', 'build'])

    def test_breakfast_failure_never_builds_cleans_or_signs(self):
        result, preserved, signed, stages = self.run_fixture(breakfast_status=24)
        self.assertEqual(result.returncode, 24, result.stdout + result.stderr)
        self.assertTrue(preserved)
        self.assertEqual(signed, [])
        self.assertEqual(stages, ['patch', 'breakfast'])

    def test_sync_failure_never_builds_or_signs(self):
        result, _, signed, stages = self.run_fixture(sync_status=25)
        self.assertEqual(result.returncode, 25, result.stdout + result.stderr)
        self.assertEqual(signed, [])
        self.assertEqual(stages, [])

    def test_download_failure_never_builds_cleans_or_signs(self):
        result, preserved, signed, stages = self.run_fixture(download_status=26)
        self.assertEqual(result.returncode, 26, result.stdout + result.stderr)
        self.assertTrue(preserved)
        self.assertEqual(signed, [])
        self.assertEqual(stages, ['patch'])

    def test_upstream_patch_script_failure_stops_the_pipeline(self):
        result, preserved, signed, stages = self.run_fixture(patch_status=27)
        self.assertEqual(result.returncode, 27, result.stdout + result.stderr)
        self.assertTrue(preserved)
        self.assertEqual(signed, [])
        self.assertEqual(stages, ['patch'])

    def test_signed_can_run_without_sync_or_build(self):
        result, _, signed, stages = self.run_fixture(signed_only=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(signed), 1)
        self.assertEqual(stages, ['sign', 'ota'])

    def test_sign_failure_does_not_generate_ota_or_checksum(self):
        result, _, signed, stages = self.run_fixture(sign_status=28)
        self.assertEqual(result.returncode, 28, result.stdout + result.stderr)
        self.assertEqual(signed, [])
        self.assertEqual(stages, ['patch', 'breakfast', 'build', 'sign'])

    def test_ota_failure_does_not_generate_checksum(self):
        result, _, signed, stages = self.run_fixture(ota_status=29)
        self.assertEqual(result.returncode, 29, result.stdout + result.stderr)
        self.assertEqual(signed, [])
        self.assertEqual(stages, ['patch', 'breakfast', 'build', 'sign', 'ota'])

    def test_missing_ota_metadata_does_not_generate_checksum(self):
        result, _, signed, _ = self.run_fixture(valid_ota=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(signed, [])

    def test_missing_or_unknown_action_prints_usage_without_creating_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for arguments in ([], ['unknown']):
                result = subprocess.run(['bash', str(BOT / 'build.sh'), *arguments], cwd=root,
                                        env=dict(os.environ, AOSP_DIR=str(root / 'aosp'),
                                                 PREP_REPORT_DIR=str(root / 'reports')),
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn('sync|build|signed', result.stderr)
                self.assertFalse((root / 'aosp').exists())
                self.assertFalse((root / 'reports').exists())
