# Contributing to DevBench

Use GitHub issues for reproducible bugs and feature requests. For sensitive reports,
follow [SECURITY.md](SECURITY.md) instead. Follow the [Google Open Source Community
Guidelines](https://opensource.google/conduct/).

Before contributing, sign the [Google Contributor License Agreement](https://cla.developers.google.com/)
if you are not already covered by an individual or corporate CLA. Submit focused
pull requests with tests. All changes require review, including those from project members.

## Source release checks

From a Git checkout, run `python3 scripts/check_oss_compliance.py` (Python 3.11+,
standard library only) and run the relevant tests from the [setup guide](README.md).
The check is offline. It does not establish ownership, fetch sources or grant release approval.

- Preserve all existing notices. Use the existing Apache header on new project code.
  For JavaScript retain the initial `/** @license ... */` block. Use `/*!` and
  `@license` for CSS and Sass. Do not strip initial comments. No frontend compilation
  or minification is approved. A new toolchain needs review and a test comparing
  **built and served output** with each required original notice.
- When changing dependencies, record requirements and reference versions in
  [the manifest](third_party/MANIFEST.json). Download the exact original archive,
  verify its publisher digest when available, record SHA-256, and compare its
  license, copyrights and any NOTICE with the checked-in copies. For hosted fonts
  consult the [Google Fonts catalog](https://github.com/google/fonts/tree/main/ofl).
  Refresh generated records with `python3 scripts/check_oss_compliance.py --write-notices`.
- Do not vendor or patch third-party code under the current source-only policy.
  If a modification is needed, stop for licensing review. Retain upstream notices,
  mark each changed file prominently, publish only the changes in a separately approved
  repository, and link both pristine source and that repository, never the full
  DevBench repository. Update the policy and checks before accepting such a change.

## Before publishing source

Run `python3 scripts/check_oss_compliance.py --release` on a full checkout of the
intended release repository. This additional check looks for sensitive file names
in local Git history, not file contents. Separately review all refs and the final
snapshot for secrets, private identifiers and confidential material. Obtain release
approval from the Google sponsor before publishing. Require the `source-compliance`
status check and CLA verification in the destination repository. Reassess notices
and actual resolved dependencies before distributing binaries or containers.
