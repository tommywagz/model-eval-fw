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

"""Offline checks for the DevBench GitHub source release (Python 3.11+)."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tomllib
from pathlib import Path
from urllib.parse import unquote_plus

ROOT = Path(__file__).resolve().parents[1]
APACHE = 'c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4'
NOTICE = '305312f62244a74bca0d12d815ff5c26681b6fd7ee090a4c3825d1e78a72c895'
MANIFEST = Path('third_party/MANIFEST.json')
STYLES = {'.css', '.scss', '.sass'}
JS = {'.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx'}
CODE = JS | STYLES | {'.py', '.sh', '.bash', '.html', '.yaml', '.yml', '.toml'}
BUILD = re.compile(r'(?<![\w-])(?:--no-copyright|-nc)(?![\w-])|\b(?:uglifyjs|uglify-js|terser|closure-compiler|cssnano|esbuild)\b|--minify\b', re.I)
LICENSES = {'Apache-2.0', 'MIT', 'OFL-1.1', 'PSF-2.0', 'BSD-2-Clause'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def header_ok(path, text):
    if text.startswith('#!'):
        text = text.partition('\n')[2]
    if path.suffix in JS | STYLES:
        opening = '/*!' if path.suffix in STYLES else '/**'
        block, end, _ = text.partition('*/')
        if not end or not block.startswith(opening) or '@license' not in block:
            return False
    elif path.suffix == '.html':
        block, end, _ = text.partition('-->')
        if not end or not re.match(r'(?:<!DOCTYPE html>\s*)?<!--', block, re.I):
            return False
    else:
        block = '\n'.join(line for line in text.splitlines()[:14] if line.startswith('#'))
        if not text.startswith('#'):
            return False
    # Compare the full notice, ignoring only comment syntax and line wrapping.
    def normalized(value):
        return ' '.join(re.sub(r'(?m)^\s*[#*] ?', '', value).split())

    reference = Path(__file__).read_text().split('\n\n', 1)[0]
    return normalized(reference) in normalized(block)


def documents(components):
    rows = ['# DevBench third-party notices', '',
            'GitHub source only. No third-party code or fonts are bundled. These are reference',
            'snapshots, not a lockfile or a complete inventory of an installed environment.',
            'Python requirements allow other versions; Google Fonts serves changing CSS and',
            'font files remotely. Font commits are from the Google Fonts catalog.', '',
            'See the [manifest](third_party/MANIFEST.json) for checksums and declared requirements.', '',
            '| Component | Reference | Use | License | Original source | Modified? |',
            '| --- | --- | --- | --- | --- | --- |']
    for c in components:
        name, version = c['name'], c['version']
        source, download = c['upstream_source_url'], c['source_download_url']
        rows.append(f"| [{name}]({c['metadata_file']}) | `{version[:12]}` | {c['category']} "
                    f"| [{c['spdx_license']}]({c['license_file']}) | [Download]({download}) | No |")
        yield Path(c['metadata_file']), f"""# {name}

- Reference: `{version}` ({c['category']})
- [Upstream]({source}) · [Distribution]({c['package_url']}) · [Pristine download]({download})
- Archive SHA-256: `{c['source_sha256']}`
- License: [{c['spdx_license']}](LICENSE)
- External, unmodified. No modification repository applies.
"""
    yield Path('THIRD_PARTY_NOTICES.md'), '\n'.join(rows) + '\n'


def inventory(data, files):
    config = tomllib.loads(Path('pyproject.toml').read_text())
    project = config['project']
    groups = {'build': config['build-system']['requires'], 'runtime': project['dependencies'],
              **project['optional-dependencies']}
    if groups != data['requirements']:
        yield 'Dependency declarations changed: review references and update manifest requirements'
    required = {re.split(r'[^a-z0-9._-]', dep.lower())[0].replace('_', '-')
                for deps in groups.values() for dep in deps}
    html = Path('src/devbench/ui/web/static/index.html').read_text()
    for family in re.findall(r'[?&]family=([^:&"]+)', html):
        required.add('google-fonts-' + unquote_plus(family).lower().replace(' ', ''))
    seen = set()
    expected = {MANIFEST}
    for c in data['third_party_components']:
        slug = c['slug']
        if not re.fullmatch('[a-z0-9-]+', slug) or slug in seen:
            yield f'Bad or duplicate component: {slug}'
            continue
        seen.add(slug)
        if (c['modified_by_vendor'] is not False or c['vendored_source'] is not False
                or c['modifications_repo_url'] is not None):
            yield f'{slug}: external unmodified sources only; separate patch repository and review required'
        if c['spdx_license'] not in LICENSES:
            yield f'{slug}: license requires review'
        for field, name in [('license_file', 'LICENSE'), ('metadata_file', 'METADATA.md')]:
            path = Path('third_party', slug, name)
            expected.add(path)
            if c[field] != str(path) or path.is_symlink():
                yield f'{slug}: invalid {field}'
            if name == 'LICENSE' and (not path.is_file() or not path.stat().st_size
                                      or digest(path) != c['license_sha256']):
                yield f'{slug}: missing or changed license text'
        url = c['source_download_url']
        if (not re.fullmatch(r'https://(?:files\.pythonhosted\.org/packages|codeload\.github\.com)/[\w./-]+', url)
                or not c['version'] or c['version'] not in url.rsplit('/', 1)[-1]
                or not re.fullmatch('[0-9a-f]{64}', c['source_sha256'])
                or not c['upstream_source_url'].startswith('https://github.com/')):
            yield f'{slug}: invalid pristine source record'
    for slug in sorted(required - seen):
        yield f'{slug}: missing dependency or font'
    for path in sorted(files - expected):
        if path.parts[0] == 'third_party':
            yield f'{path}: unreviewed third-party file'


def history_checks():
    """Review path names only; never read past environment file contents."""
    if subprocess.check_output(['git', 'rev-parse', '--is-shallow-repository']).strip() != b'false':
        yield 'History check requires a full checkout'
        return
    paths = subprocess.check_output(['git', 'log', '--all', '--format=', '--name-only', '-z'])
    for path in sorted(set(paths.decode().split('\0'))):
        name = Path(path).name
        if (name == '.env' or (name.startswith('.env.') and name != '.env.example')
                or name.endswith(('.pem', '.key', '.p12', '.pfx'))):
            yield f'Publication blocked: review sensitive filename in Git history: {path}'


def check(write=False, *, files=None):
    # Export validation supplies the exact files of a Git-free snapshot.
    if files is None:
        raw = subprocess.check_output(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'])
        files = {Path(p) for p in raw.decode().split('\0') if p}
    for name in ('LICENSE', 'NOTICE', 'README.md', 'CONTRIBUTING.md', 'SECURITY.md'):
        if not Path(name).is_file() or not Path(name).stat().st_size:
            yield f'{name}: missing release document'
    if digest(Path('LICENSE')) != APACHE or digest(Path('NOTICE')) != NOTICE:
        yield 'Check Apache license or owner notice'
    for path in sorted(files):
        if path.name in {'.env', 'package.json'} or path.name.endswith(('.pem', '.key')):
            yield f'{path}: unexpected private file or new frontend dependency manifest'
        if path.is_symlink() or not path.is_file():
            yield f'{path}: missing or non-regular source file'
            continue
        if path.parts[0] == 'third_party':
            continue
        if ('vendor' in path.parts or 'node_modules' in path.parts or '.min.' in path.name
                or path.suffix in {'.woff', '.woff2', '.ttf', '.otf', '.whl', '.zip', '.wasm'}):
            yield f'{path}: bundled or transformed asset requires review'
        code = path.suffix in CODE or path.name.startswith('Dockerfile') or path.parent == Path('.agents/scripts')
        if not code and path.suffix != '.json' and path.name != 'Makefile':
            continue
        text = path.read_text()
        if code and not header_ok(path, text):
            yield f'{path}: missing leading Apache copyright block or preservation marker'
        if path != Path('scripts/check_oss_compliance.py') and BUILD.search(text):
            yield f'{path}: prohibited flag or new frontend build step; review output notices'
    data = json.loads(MANIFEST.read_text())
    errors = list(inventory(data, files))
    if errors:
        yield from errors
        return
    for path, text in documents(data['third_party_components']):
        if write and not path.is_symlink():
            path.write_text(text)
        if not path.is_file() or path.read_text() != text:
            yield f'{path}: refresh using --write-notices'


if __name__ == '__main__':
    os.chdir(ROOT)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write-notices', action='store_true', help='Regenerate notices from reviewed records')
    parser.add_argument('--release', action='store_true', help='Also check full local history for sensitive filenames')
    args = parser.parse_args()
    try:
        problems = list(check(args.write_notices))
        if args.release:
            problems.extend(history_checks())
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f'Invalid compliance input: {exc}') from exc
    if problems:
        raise SystemExit('\n'.join(problems))
    print('DevBench source compliance checks passed.')
