"""Run the unified build pipeline offline; only network/build tools are faked."""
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
                    workspace=True):
        self.assertTrue((BOT / 'build.sh').is_file(), 'Missing unified root build.sh')
        with tempfile.TemporaryDirectory(prefix='rom build ') as directory:
            root = Path(directory)
            bot = root / 'bot'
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
                    return "$BUILD_STATUS"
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
                f'#!{sys.executable}\nimport pathlib, shutil, sys\n'
                'assert not pathlib.Path("out/soong/.intermediates").exists()\n'
                'assert not pathlib.Path("out/target/product/RMX2185/symbols").exists()\n'
                'shutil.copyfile(sys.argv[-2], sys.argv[-1])\n', True)
            put('out/host/linux-x86/bin/ota_from_target_files',
                f'#!{sys.executable}\nimport sys, zipfile\n'
                'with zipfile.ZipFile(sys.argv[-1], "w") as z:\n'
                '    z.writestr("META-INF/com/android/metadata", "fixture")\n', True)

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
                        '    if int(os.environ["SYNC_STATUS"]): sys.exit(int(os.environ["SYNC_STATUS"]))\n'
                        '    shutil.copytree(os.environ["TEMPLATE"], pathlib.Path.cwd(), dirs_exist_ok=True)\n'
                        'elif args[0] == "manifest":\n'
                        '    pathlib.Path(args[args.index("-o") + 1]).write_text("<manifest/>\\n")\n',
                'curl': 'shutil.copyfile(os.environ["CLIENT"], args[args.index("-o") + 1])\n',
                'git': 'if args[0] == "init": pathlib.Path(args[-1]).mkdir(parents=True, exist_ok=True)\n'
                       'elif "rev-parse" in args: print("a" * 40)\n'
                       'elif "checkout" in args:\n'
                       '    dest = pathlib.Path(args[1])\n'
                       '    if dest.name == "rom":\n'
                       '        p = dest / "lineageos-18.1"\n'
                       '        (p / "patches").mkdir(parents=True)\n'
                       '        (p / "setup_device.xml").write_text("<manifest/>\\n")\n'
                       '        (p / "patches/patches_apply.sh").write_text("cat <<EOF\\n\\nEOF\\n")\n'
                       '    elif dest.name == "extra":\n'
                       '        (dest / "vendorsetup.sh").write_text("export BB_API_KEY=upstream-placeholder\\n")\n',
            }
            for name, script in commands.items():
                path = fakebin / name
                path.write_text(prelude + script)
                path.chmod(0o755)
            stages = root / 'stages'
            env = dict(os.environ, HOME=str(root / 'unused home'), GITHUB_WORKSPACE=str(root),
                       PREP_REPORT_DIR=str(root / 'reports'),
                       REMOVE_REPO_METADATA='1', PATH=str(fakebin) + ':' + os.environ['PATH'],
                       TEMPLATE=str(template), CLIENT=str(client), EVENTS=str(events), STAGES=str(stages),
                       BUILD_STATUS=str(build_status), SYNC_STATUS=str(sync_status),
                       BREAKFAST_STATUS=str(breakfast_status), JOBS='99', SYNC_JOBS='99',
                       LUNCH_TARGET='invalid-ignored')
            env.pop('AOSP_DIR', None)
            env.pop('KEYS_DIR', None)
            if not workspace:
                env.pop('GITHUB_WORKSPACE', None)
            result = subprocess.run(['bash', str(bot / 'build.sh')],
                                    cwd=bot if workspace else root, env=env,
                                    capture_output=True, text=True)
            self.assertFalse((root / 'unused home').exists(), 'Source was created under HOME')
            if not any((build_status, sync_status, breakfast_status)) and valid_zip:
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertFalse((source / 'build.sh').exists(), 'Build entry point was copied into source')
            if not sync_status:
                self.assertEqual((source / target_rel).read_bytes(), original)
                self.assertEqual((source / 'prebuilts/remoteexecution-client/live/payload').read_text(),
                                 'unverified fixture client')
                self.assertIn('BB_API_KEY="${BB_API_KEY:-}"',
                              (source / 'vendor/extra/vendorsetup.sh').read_text())
                self.assertTrue((root / 'reports/manifest-resolved.xml').is_file())
                self.assertTrue((root / 'reports/prune.json').is_file())
                for key in keys.glob('*.pk8'):
                    self.assertEqual((source / 'vendor/lineage-priv/keys' / key.name).read_text(),
                                     'private fixture', 'Checked-out signing keys were not used')
                self.assertEqual((keys / '.git/HEAD').read_text(), 'private checkout fixture')
            calls = [json.loads(line) for line in events.read_text().splitlines()]
            self.assertFalse(any('https://github.com/bimuafaq/keys.git' in args
                                 for tool, args in calls if tool == 'git'))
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
        self.assertEqual(stages, ['breakfast', 'build'])

    def test_local_build_defaults_to_pwd_aosp_without_github_workspace(self):
        result, preserved, signed, stages = self.run_fixture(workspace=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(preserved)
        self.assertEqual(len(signed), 1)
        self.assertEqual(stages, ['breakfast', 'build'])

    def test_build_failure_never_cleans_or_signs(self):
        result, preserved, signed, stages = self.run_fixture(build_status=23)
        self.assertEqual(result.returncode, 23, result.stdout + result.stderr)
        self.assertTrue(preserved)
        self.assertEqual(signed, [])
        self.assertEqual(stages, ['breakfast', 'build'])

    def test_corrupt_archive_never_cleans_or_signs(self):
        result, preserved, signed, _ = self.run_fixture(valid_zip=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(preserved)
        self.assertEqual(signed, [])

    def test_breakfast_failure_never_builds_cleans_or_signs(self):
        result, preserved, signed, stages = self.run_fixture(breakfast_status=24)
        self.assertEqual(result.returncode, 24, result.stdout + result.stderr)
        self.assertTrue(preserved)
        self.assertEqual(signed, [])
        self.assertEqual(stages, ['breakfast'])

    def test_sync_failure_never_builds_or_signs(self):
        result, _, signed, stages = self.run_fixture(sync_status=25)
        self.assertEqual(result.returncode, 25, result.stdout + result.stderr)
        self.assertEqual(signed, [])
        self.assertEqual(stages, [])
