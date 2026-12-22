# Copyright 2026-2027 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Create or verify a Git-free DevBench delivery bundle (Python 3.11+)."""

import argparse
import json
import re
import shutil
import stat
import subprocess
from contextlib import chdir
from pathlib import Path

import check_oss_compliance as policy

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = 'delivery-manifest.json'
ROOT_FILES = {
    '.dockerignore', '.env.example', '.gitignore', 'CONTRIBUTING.md', 'Dockerfile',
    'LICENSE', 'NOTICE', 'README.md', 'SCENARIOS.MD', 'SECURITY.md',
    'THIRD_PARTY_NOTICES.md', 'USER_GUIDE.md', 'pyproject.toml', 'test_runner.py',
    '.github/workflows/oss-compliance.yml',
}
TREES = {'configs', 'fixtures', 'harbor', 'scripts', 'src', 'tests', 'third_party'}
EXCLUDE = {'.agents', '.devbench', '.idea', '.venv', '.vscode', '.worktrees',
           '__pycache__', 'artifacts', 'build', 'dist', 'jobs', 'node_modules',
           'reports', 'runs', 'venv', 'jetski.json', '.pytest_cache'}
EXTENSIONS = {'.py', '.sh', '.js', '.html', '.css', '.json', '.jsonl', '.yaml',
              '.yml', '.txt', '.md'}


def approved(path):
    """Fail closed on new file types and unknown roots rather than losing source."""
    if str(path) in ROOT_FILES:
        return True
    parts = [part.lower() for part in path.parts]
    if EXCLUDE.intersection(parts):
        return False
    if (parts[0] not in TREES or any(part.startswith('.') for part in parts)
            or any(ord(char) < 32 or char == '\\' for char in str(path))
            or path.name.lower() in {'credentials.json', 'service-account.json', 'secrets.json'}
            or (path.suffix.lower() not in EXTENSIONS and path.name not in {'Dockerfile', 'LICENSE'})):
        raise ValueError(f'Unreviewed release path: {path}')
    return True


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def copy_commit(commit, source):
    # Read only immutable blobs. No worktree files, checkout filters or Git metadata.
    records = git('ls-tree', '-rz', commit).split(b'\0')
    selected = []
    for record in filter(None, records):
        meta, name = record.split(b'\t', 1)
        mode, kind, oid = meta.split()
        path = Path(name.decode())
        if not approved(path):
            continue
        if kind != b'blob' or mode not in (b'100644', b'100755'):
            raise ValueError(f'Symlink, submodule or unsupported file: {path}')
        selected.append((path, oid, mode))
    with subprocess.Popen(['git', 'cat-file', '--batch'], cwd=ROOT,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        for path, oid, mode in selected:
            proc.stdin.write(oid + b'\n')
            proc.stdin.flush()
            actual, kind, size = proc.stdout.readline().split()
            if actual != oid or kind != b'blob':
                raise ValueError(f'Invalid Git blob: {path}')
            content = proc.stdout.read(int(size))
            if len(content) != int(size) or proc.stdout.read(1) != b'\n':
                raise ValueError(f'Incomplete Git blob: {path}')
            if b'\0' in content or content.startswith(b'version https://git-lfs.github.com/spec/'):
                raise ValueError(f'Binary or unresolved LFS file: {path}')
            target = source / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as out:
                out.write(content)
            target.chmod(int(mode, 8) & 0o777)
        proc.stdin.close()
        if proc.wait():
            raise ValueError('Git failed to read the source snapshot')
    return len(selected)


def inventory(source):
    if source.is_symlink() or not source.is_dir():
        raise ValueError('Expected a regular source directory')
    entries = {}
    with chdir(source):
        for path in sorted(Path('.').rglob('*')):
            if path.is_symlink() or path.name.lower() == '.git':
                raise ValueError(f'Unexpected link or repository: {path}')
            if path.is_dir():
                continue
            if not path.is_file() or not approved(path):
                raise ValueError(f'Unexpected delivery file: {path}')
            entries[str(path)] = {'sha256': policy.digest(path),
                                  'mode': oct(stat.S_IMODE(path.stat().st_mode))}
        files = set(map(Path, entries))
        missing = (ROOT_FILES | {'scripts/check_oss_compliance.py', 'scripts/test_oss_compliance.py'}) - entries.keys()
        if missing:
            raise ValueError(f'Missing required release files: {sorted(missing)}')
        errors = list(policy.check(files=files))
        if errors:
            raise ValueError('\n'.join(errors))
    return entries


def verify(bundle):
    manifest = bundle / MANIFEST
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError('Missing or unsafe delivery manifest')
    data = json.loads(manifest.read_text())
    if data['format'] != 1 or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', data['commit']):
        raise ValueError('Invalid delivery metadata')
    actual = inventory(bundle / 'source')
    if actual != data['files']:
        changed = sorted(p for p in actual.keys() | data['files'].keys()
                         if actual.get(p) != data['files'].get(p))
        raise ValueError(f'Delivery manifest mismatch: {changed}')
    return len(actual)


def export(bundle):
    if bundle == ROOT or ROOT in bundle.parents:
        raise ValueError('Choose a new directory outside the development checkout')
    commit = git('rev-parse', '--verify', 'HEAD^{commit}').decode().strip()
    if git('status', '--porcelain', '--untracked-files=all'):
        raise ValueError('Commit or set aside pending changes before exporting HEAD')
    bundle.mkdir(mode=0o700)  # Never merge into, overwrite or clean an existing path.
    try:
        source = bundle / 'source'
        source.mkdir()
        count = copy_commit(commit, source)
        files = inventory(source)
        if len(files) != count:
            raise ValueError('Incomplete source inventory')
        data = {'format': 1, 'commit': commit, 'files': files}
        (bundle / MANIFEST).write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')
        return verify(bundle)
    except BaseException:
        shutil.rmtree(bundle)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path, help='New delivery directory outside this checkout')
    parser.add_argument('--verify', action='store_true', help='Only check an existing delivery')
    args = parser.parse_args()
    try:
        bundle = args.bundle.expanduser().absolute()
        if bundle.is_symlink():
            raise ValueError('Do not use a symlink as the delivery directory')
        bundle = bundle.resolve()
        total = verify(bundle) if args.verify else export(bundle)
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f'Delivery failed: {exc}') from exc
    print(f'Verified {total} files in {bundle / "source"}')
    print(f'Manifest SHA-256: {policy.digest(bundle / MANIFEST)}')
