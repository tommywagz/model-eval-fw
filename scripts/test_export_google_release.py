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

"""Exercise the delivery workflow in a disposable Git repository."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import export_google_release as release


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / 'checkout'
        self.repo.mkdir()
        self.bundle = Path(temp.name) / 'delivery'
        release.copy_commit('HEAD', self.repo)
        self.git('init', '-q')
        self.git('add', '-f', '.')
        self.commit()

    def git(self, *args):
        subprocess.run(['git', *args], cwd=self.repo, check=True)

    def commit(self):
        self.git('-c', 'user.name=DevBench Test Fixture', '-c', 'user.email=test@example.invalid',
                 'commit', '-qm', 'Test snapshot')

    def invoke(self, *, verify=False, error=None):
        with patch.object(release, 'ROOT', self.repo):
            operation = release.verify if verify else release.export
            if error:
                with self.assertRaisesRegex((OSError, ValueError), error):
                    operation(self.bundle)
            else:
                self.assertGreater(operation(self.bundle), 0)

    def test_handoff(self):
        for name in ['.agents/scripts/private', 'jetski.json', 'reports/output.txt']:
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('not for delivery')
            self.git('add', '-f', name)
        self.commit()
        (self.repo / '.env').write_text('TEST_ONLY=1')
        self.invoke()
        source = self.bundle / 'source'
        for name in ['.git', '.env', '.agents', 'jetski.json', 'reports']:
            self.assertFalse((source / name).exists())
        self.assertTrue((source / '.env.example').is_file())
        self.assertTrue((source / 'scripts/deploy_cloud_run.sh').stat().st_mode & 0o111)
        self.invoke(error='File exists')
        self.invoke(verify=True)
        (source / 'README.md').write_text('changed')
        self.invoke(verify=True, error='manifest mismatch')

    def test_dirty_then_invalid_notice(self):
        (self.repo / 'NOTICE').write_text('invalid')
        self.invoke(error='pending changes')
        self.git('add', 'NOTICE')
        self.commit()
        self.invoke(error='owner notice')
        self.assertFalse(self.bundle.exists())

    def test_symlink(self):
        (self.repo / 'src/link.py').symlink_to('../README.md')
        self.git('add', 'src/link.py')
        self.commit()
        self.invoke(error='Symlink')
        self.assertFalse(self.bundle.exists())

    def test_private_paths(self):
        for name in ['.env', 'src/.env.local', 'configs/credentials.json', 'tests/key.pem']:
            with self.assertRaises(ValueError):
                release.approved(Path(name))


if __name__ == '__main__':
    unittest.main()
