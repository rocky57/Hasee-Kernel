#!/usr/bin/env python3
"""Cache only completed regular download files; no mutable VCS trees or secrets."""
import argparse
from pathlib import Path
import shutil
import stat
import tempfile

LIMIT = 1536 * 1024 * 1024


def eligible(src):
    if not src.is_dir() or src.is_symlink():
        return []
    out = []
    for p in sorted(src.iterdir()):
        if p.name.startswith('.') or p.name.endswith(('.part', '.tmp', '.lock', '.download')):
            continue
        s = p.lstat()
        if stat.S_ISREG(s.st_mode) and s.st_size > 0:
            out.append((p, s.st_size))
    return out


def copy_downloads(src, dst, limit=LIMIT):
    if dst.is_symlink():
        raise ValueError('Refusing symlink destination')
    dst.mkdir(parents=True, exist_ok=True)
    count = size = 0
    for p, n in eligible(src):
        if size+n > limit:
            continue
        target = dst/p.name
        if target.exists() or target.is_symlink():
            continue
        shutil.copy2(p, target, follow_symlinks=False)
        count += 1
        size += n
    return count, size


def snapshot(src, dst, limit=LIMIT):
    if dst.is_symlink():
        raise ValueError('Refusing symlink cache directory')
    dst.parent.mkdir(parents=True, exist_ok=True)
    # Atomic staging of the new cache set; never cache incomplete directories.
    with tempfile.TemporaryDirectory(dir=dst.parent, prefix='sources-stage-') as tmp:
        stage = Path(tmp)/'sources'
        result = copy_downloads(src, stage, limit)
        if dst.exists():
            shutil.rmtree(dst)
        stage.rename(dst)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['restore', 'snapshot'])
    p.add_argument('source', type=Path)
    p.add_argument('destination', type=Path)
    args = p.parse_args()
    count, size = (snapshot if args.action == 'snapshot' else copy_downloads)(args.source, args.destination)
    print(f'{args.action}: files={count} bytes={size}')


if __name__ == '__main__':
    main()
