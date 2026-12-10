#!/usr/bin/env python3
"""Conservative CI routing: only a known userspace/doc allowlist may skip the kernel."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

TOOLS = frozenset({
    '.hasee-kernel-project', 'README.md',
    'scripts/Hasee-GPU.py', 'scripts/Install-Hasee-GPU.sh',
    'scripts/package-gpu-tools.sh', 'tests/test_gpu.py',
    'hardware/fan/hasee_fan.c', 'hardware/fan/Makefile',
    'hardware/build-modules.sh', 'hardware/Install-Hasee-Hardware.sh',
    'hardware/runtime.py', 'tests/test_hardware.py',
    '.github/workflows/hardware.yml',
})


def route(paths):
    # Unknown, empty, deleted or renamed kernel files must never silently skip.
    paths = list(paths)
    # The v1.8 hardware workflow compiles external modules against the existing
    # validated kernel artifact. A route-only edit still triggers a kernel build.
    if 'scripts/ci-route.py' in paths and '.github/workflows/hardware.yml' in paths:
        paths = [p for p in paths if p != 'scripts/ci-route.py']
    if paths and all(p in TOOLS or p.startswith('docs/') for p in paths):
        return 'tools'
    return 'kernel'


def changed(repo, before, head):
    if not all(re.fullmatch(r'[0-9a-f]{40}', x or '') and x != '0'*40
               for x in (before, head)):
        return None
    try:
        # No rename detection: moving a kernel input into docs still counts
        # as deletion of a kernel input. No filename parsing via shell.
        r = subprocess.run(['git', 'diff', '--name-only', '-z', '--no-renames',
                            before, head, '--'], cwd=repo, check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        return [os.fsdecode(p) for p in r.stdout.split(b'\0') if p]
    except (OSError, subprocess.SubprocessError):
        return None


def decide(event_name, event, head, repo):
    if event_name == 'workflow_dispatch':
        inputs = event.get('inputs') or {}
        mode = inputs.get('mode') or 'kernel'
        if mode not in ('tools', 'kernel', 'full'):
            raise ValueError('Unknown manual build mode')
        if mode == 'tools' and inputs.get('manjaro_ref'):
            raise ValueError('manjaro_ref only applies to kernel/full mode')
        return mode, 'manual request'
    if event_name == 'push':
        paths = changed(repo, event.get('before'), head)
        if paths is None:
            return 'kernel', 'missing or unknown diff; conservative full pipeline'
        mode = route(paths)
        return mode, 'known userspace/documentation changes' if mode == 'tools' else 'kernel or unknown input changed'
    return 'kernel', 'unrecognized event; conservative kernel pipeline'


def main():
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
    mode, reason = decide(os.environ['GITHUB_EVENT_NAME'], event, os.environ.get('GITHUB_SHA'), Path.cwd())
    with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
        f.write(f'mode={mode}\nkernel={str(mode != "tools").lower()}\ncold={str(mode == "full").lower()}\n')
    message = f'Build route: {mode} ({reason})'
    print(message)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
            f.write(f'### {message}\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
