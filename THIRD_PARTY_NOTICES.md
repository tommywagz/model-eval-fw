# Third-Party Software & Asset Notices — DevBench

- **Project**: DevBench (`https://github.com/tommywagz/model-eval-fw`)
- **Project License**: Apache License 2.0 ([`LICENSE`](./LICENSE))
- **Copyright**: Copyright 2026-2027 Google LLC (developed by Actual Agentic Solutions LLC on behalf of Google LLC)
- **OSPO Compliance Status**: Zero AGPL, GPL, LGPL, or restricted licenses detected. All runtime dependencies and assets use permissive licenses (`Apache-2.0`, `MIT`, `BSD-2-Clause`, `PSF-2.0`, `OFL-1.1`).
- **Modifications**: None of the third-party libraries or assets below have been modified by the vendor.
- **Frontend CSS Audit**: [`src/devbench/ui/web/static/styles.css`](./src/devbench/ui/web/static/styles.css) is original custom CSS (no Tailwind CSS or minified third-party JS/CSS bundles are vendored).
- **Machine-Readable Inventory**: [`third_party/MANIFEST.json`](./third_party/MANIFEST.json)

---

## Granular Dependency & Asset License Inventory

| Component | Version / Spec | Category | License (SPDX) | Pristine Upstream Source | Modified? | License Text |
| :--- | :--- | :--- | :---: | :--- | :---: | :--- |
| `pydantic` | `2.13.5` | direct | `MIT` | https://github.com/pydantic/pydantic | No | [`LICENSE`](./third_party/pydantic/LICENSE) |
| `pydantic_core` | `2.46.5` | transitive (pydantic) | `MIT` | https://github.com/pydantic/pydantic-core | No | [`LICENSE`](./third_party/pydantic-core/LICENSE) |
| `annotated-types` | `0.8.0` | transitive (pydantic) | `MIT` | https://github.com/annotated-types/annotated-types | No | [`LICENSE`](./third_party/annotated-types/LICENSE) |
| `typing_extensions` | `4.16.0` | transitive (pydantic) | `PSF-2.0` | https://github.com/python/typing_extensions | No | [`LICENSE`](./third_party/typing-extensions/LICENSE) |
| `typing-inspection` | `0.4.4` | transitive (pydantic) | `MIT` | https://github.com/pydantic/typing-inspection | No | [`LICENSE`](./third_party/typing-inspection/LICENSE) |
| `PyYAML` | `6.0.3` | direct | `MIT` | https://github.com/yaml/pyyaml | No | [`LICENSE`](./third_party/pyyaml/LICENSE) |
| `rich` | `15.0.0` | direct | `MIT` | https://github.com/Textualize/rich | No | [`LICENSE`](./third_party/rich/LICENSE) |
| `markdown-it-py` | `4.2.0` | transitive (rich) | `MIT` | https://github.com/executablebooks/markdown-it-py | No | [`LICENSE`](./third_party/markdown-it-py/LICENSE) |
| `mdurl` | `0.1.2` | transitive (rich) | `MIT` | https://github.com/executablebooks/mdurl | No | [`LICENSE`](./third_party/mdurl/LICENSE) |
| `Pygments` | `2.21.0` | transitive (rich) | `BSD-2-Clause` | https://github.com/pygments/pygments | No | [`LICENSE`](./third_party/pygments/LICENSE) |
| `google-auth` | `>=2.0.0 (optional/Dockerfile runtime)` | optional-runtime (gcp) | `Apache-2.0` | https://github.com/googleapis/google-auth-library-python | No | [`LICENSE`](./third_party/google-auth/LICENSE) |
| `google-genai` | `>=1.0.0 (optional runtime)` | optional-runtime (gcp) | `Apache-2.0` | https://github.com/googleapis/python-genai | No | [`LICENSE`](./third_party/google-genai/LICENSE) |
| `google-cloud-aiplatform (vertexai)` | `>=1.60.0 (optional runtime)` | optional-runtime (gcp) | `Apache-2.0` | https://github.com/googleapis/python-aiplatform | No | [`LICENSE`](./third_party/google-cloud-aiplatform/LICENSE) |
| `anthropic` | `>=0.40.0 (optional runtime)` | optional-runtime (anthropic) | `MIT` | https://github.com/anthropics/anthropic-sdk-python | No | [`LICENSE`](./third_party/anthropic/LICENSE) |
| `harbor` | `>=0.1.0 (optional runtime via uv)` | optional-runtime (harbor) | `Apache-2.0` | https://github.com/harbor-framework/harbor | No | [`LICENSE`](./third_party/harbor/LICENSE) |
| `Google Fonts: Roboto & Roboto Mono` | `Google Fonts CSS2 API` | frontend-font-asset | `Apache-2.0` | https://github.com/googlefonts/roboto-3 | No | [`LICENSE`](./third_party/google-fonts-roboto/LICENSE) |
| `Google Fonts: Inter` | `Google Fonts CSS2 API` | frontend-font-asset | `OFL-1.1` | https://github.com/rsms/inter | No | [`LICENSE`](./third_party/google-fonts-inter/LICENSE) |

---

## Development & Testing Tools (Excluded from Distribution)

Build, test, and local agent-orchestration tooling (`pytest`, `.agents/`, `jetski.json`, `jobs/`, `reports/`, `artifacts/`) are excluded from the distributed runtime package via `.gitignore` and `.dockerignore`.
