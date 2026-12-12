#!/usr/bin/env python3
"""Audited Android 11/RMX2185 pruning. Dry-run by default. Never prune RBE."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil

OLD_CLANG = ('r370808', 'r370808b', 'r377782b', 'r377782c', 'r377782d')
KEEP_CLANG = ('r383902b1', 'r353983c1', 'r383902b', 'r383902', '3289846',
              'r353983c', 'r365631c')
# Whole projects are excluded by the pinned local manifest before sync.
WHOLE = tuple('prebuilts/clang/host/linux-x86/clang-' + v for v in OLD_CLANG) + (
    'prebuilts/rust/linux-x86/1.34.2', 'tools/dexter/testdata',
)
LICENSE = re.compile(r'license|licence|notice|copying|copyright', re.I)
BUILD = {'Android.bp', 'Android.mk', 'Blueprint', 'METADATA', 'OWNERS'}


def files(directory):
    for base, dirs, names in os.walk(directory, followlinks=False):
        for name in names:
            yield Path(base) / name
        for name in dirs[:]:
            p = Path(base) / name
            if p.is_symlink():
                yield p
                dirs.remove(name)


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def prune(root, apply=False, report=None):
    root = root.resolve()
    required = ['build/soong/cc/config/global.go',
                'device/realme/RMX2185/BoardConfig.mk',
                'prebuilts/gradle-plugin/Android.bp']
    if not all((root / p).is_file() for p in required):
        raise ValueError('Not the expected Android 11/RMX2185 source tree')
    # Lexical root checks alone do not protect against a linked parent directory.
    def check_path(path):
        if not path.is_relative_to(root):
            raise ValueError('Outside source root: ' + str(path))
        for parent in (path, *path.parents):
            if parent == root:
                break
            if parent.is_symlink():
                raise ValueError('Linked cleanup/required directory: ' + str(parent))

    for directory in ('prebuilts', 'prebuilts/gradle-plugin'):
        check_path(root / directory)
    protected = ['prebuilts/clang/host/linux-x86/clang-' + v for v in KEEP_CLANG]
    protected += ['prebuilts/clang/host/linux-x86/' + v
                  for v in ('clang-stable', 'llvm-binutils-stable', 'soong')]
    protected += [f'prebuilts/jdk/jdk{v}/linux-x86' for v in (8, 9, 11)]
    protected += ['prebuilts/rust/linux-x86/1.40.0']
    for name in protected:
        check_path(root / name)
        if not (root / name).is_dir():
            raise ValueError('Required toolchain missing: ' + name)
    rbe = root / 'prebuilts/remoteexecution-client'
    check_path(rbe)
    rbe_before = {str(p.relative_to(rbe)): (p.lstat().st_size, p.lstat().st_mtime_ns)
                  for p in files(rbe)}
    if not all((rbe / v / 'rewrapper').is_file() for v in ('live', 'latest')):
        raise ValueError('RBE live/latest missing')

    wrapper_hashes = {v: sha(rbe / v / 'rewrapper') for v in ('live', 'latest')}
    gradle = root / 'prebuilts/gradle-plugin'
    jars = re.findall(r'"([^"\n]+\.jar)"', (gradle / 'Android.bp').read_text())
    if len(jars) != 12:
        raise ValueError('Unexpected Gradle module definition; refusing to prune')
    keep = {gradle / name for name in jars} | {gradle / 'Android.bp'}
    if not all(p.is_file() and not p.is_symlink() for p in keep):
        raise ValueError('Required Gradle payload missing or linked')
    for p in keep:
        check_path(p)
    hashes = {str(p.relative_to(root)): sha(p) for p in keep}
    selective = [gradle]
    # Shared projects still contain Darwin payloads after Darwin-only exclusions.
    for base, dirs, _ in os.walk(root / 'prebuilts', followlinks=False):
        for name in dirs[:]:
            path = Path(base) / name
            if name == '.git' or path == rbe:
                dirs.remove(name)
            elif name in ('darwin-x86', 'darwin-x86_64'):
                check_path(path)
                selective.append(path)
                dirs.remove(name)
    remove = []
    for directory in selective:
        for p in files(directory):
            relative = p.relative_to(directory)
            metadata = p.name in BUILD or p.name.startswith('MODULE_LICENSE_')
            license_file = any(LICENSE.search(part) for part in relative.parts)
            if p not in keep and p.name != '.git' and not metadata and not license_file:
                remove.append(p)
    whole = []
    for name in WHOLE:
        p = root / name
        check_path(p)
        if p.is_dir():
            whole.append(p)
    for p in whole:
        # Bundled pip/setuptools METADATA is not Android build metadata.
        if any(f.name in BUILD and not f.relative_to(p).match(
                'python3/lib/python*/site-packages/*.dist-info/METADATA')
               for f in files(p)):
            raise ValueError('Unexpected metadata in candidate: ' + str(p))
    for p in remove + whole:
        if not p.is_relative_to(root) or p.is_relative_to(rbe):
            raise ValueError('Unsafe cleanup path: ' + str(p))
    result = {'apply': apply, 'root': str(root),
              'whole_directories': [str(p.relative_to(root)) for p in whole],
              'selective_roots': [str(p.relative_to(root)) for p in selective],
              'selective_files': len(remove), 'retained_gradle_hashes': hashes,
              'rbe_files_retained': len(rbe_before), 'rbe_wrapper_hashes': wrapper_hashes}
    print(json.dumps(result, indent=2))
    if apply:
        for p in remove:
            p.unlink()
        for directory in selective:
            for base, dirs, _ in os.walk(directory, topdown=False):
                for name in dirs:
                    p = Path(base) / name
                    if not p.is_symlink():
                        try:
                            p.rmdir()
                        except OSError:
                            pass
        for p in whole:
            shutil.rmtree(p)
        for name, expected in hashes.items():
            if sha(root / name) != expected:
                raise RuntimeError('Required Gradle file changed: ' + name)
        after = {str(p.relative_to(rbe)): (p.lstat().st_size, p.lstat().st_mtime_ns)
                 for p in files(rbe)}
        if after != rbe_before or any(sha(rbe / v / 'rewrapper') != digest
                                      for v, digest in wrapper_hashes.items()):
            raise RuntimeError('RBE changed')
        if not all((root / name).is_dir() for name in protected):
            raise RuntimeError('Required toolchain changed')
    if report:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(result, indent=2) + '\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    prune(args.root, args.apply, args.report)
