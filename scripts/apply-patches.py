#!/usr/bin/env python3
"""Apply only the upstream helper's selected patch list, fail on any mismatch."""
from pathlib import Path
import re
import subprocess
import sys


def apply(patches: Path) -> None:
    script = (patches / 'patches_apply.sh').read_text()
    match = re.search(r'cat <<EOF\n(.*?)\nEOF', script, re.S)
    if not match:
        raise SystemExit('Cannot find static upstream patch list')
    for line in match.group(1).splitlines():
        directory, name = line.strip().split(':', 1)
        dest = Path(directory)
        candidates = [patches / name, patches / 'constify' / name]
        found = [p.resolve() for p in candidates if p.is_file()]
        if len(found) != 1:
            raise SystemExit(f'Expected one patch: {name}')
        patch = str(found[0])
        # The existing manifest deliberately excludes ANT; it is not in the list.
        if not dest.is_dir():
            raise SystemExit(f'Missing patched project: {directory}')
        reverse = subprocess.run(['git', '-C', str(dest), 'apply', '--reverse',
                                  '--check', patch], capture_output=True)
        if reverse.returncode == 0:
            print(f'Already applied: {directory}: {name}', flush=True)
            continue
        print(f'Applying: {directory}: {name}', flush=True)
        result = subprocess.run(['git', '-C', str(dest), 'am', '--3way', patch])
        if result.returncode:
            subprocess.run(['git', '-C', str(dest), 'am', '--abort'], check=False)
            raise SystemExit(f'Patch failed: {directory}: {name}')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Usage: apply-patches.py PATCH_DIRECTORY')
    apply(Path(sys.argv[1]))
