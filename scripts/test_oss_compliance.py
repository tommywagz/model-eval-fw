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

"""Regression tests for the offline source policy, run from the checkout root."""

import json
import unittest
from pathlib import Path

import check_oss_compliance as policy


class SourceChecks(unittest.TestCase):
    def test_first_comment_must_be_complete(self):
        static = Path('src/devbench/ui/web/static')
        for name, marker in [('app.js', '@license'), ('styles.css', '/*!')]:
            path = static / name
            text = path.read_text()
            self.assertTrue(policy.header_ok(path, text))
            for broken in ('/* banner */' + text, text.replace(marker, ''),
                           text.replace('WITHOUT WARRANTIES', '')):
                self.assertFalse(policy.header_ok(path, broken))
        self.assertTrue(policy.header_ok(Path('example.scss'), (static / 'styles.css').read_text()))

    def test_unsafe_flags(self):
        for flag in ('n' + 'c', '-no-' + 'copyright'):
            self.assertRegex('tool -' + flag + ' app.js', policy.BUILD)

    def test_reject_unreviewed_changes(self):
        for field, value in [('source_download_url', 'https://example.org/'),
                             ('license_sha256', '0' * 64), ('modified_by_vendor', True),
                             ('modifications_repo_url', 'https://github.com/google/devbench'),
                             ('vendored_source', True)]:
            with self.subTest(field=field):
                data = json.loads(policy.MANIFEST.read_text())
                data['third_party_components'][0][field] = value
                self.assertTrue(list(policy.inventory(data, set())))

    def test_missing_dependency(self):
        data = json.loads(policy.MANIFEST.read_text())
        data['third_party_components'] = []
        problems = list(policy.inventory(data, set()))
        for name in ('rich', 'pytest', 'google-auth', 'google-fonts-robotomono'):
            self.assertIn(f'{name}: missing dependency or font', problems)


if __name__ == '__main__':
    unittest.main()
