# DevBench third-party notices

GitHub source only. No third-party code or fonts are bundled. These are reference
snapshots, not a lockfile or a complete inventory of an installed environment.
Python requirements allow other versions; Google Fonts serves changing CSS and
font files remotely. Font commits are from the Google Fonts catalog.

See the [manifest](third_party/MANIFEST.json) for checksums and declared requirements.

| Component | Reference | Use | License | Original source | Modified? |
| --- | --- | --- | --- | --- | --- |
| [pydantic](third_party/pydantic/METADATA.md) | `2.13.5` | direct | [MIT](third_party/pydantic/LICENSE) | [Download](https://files.pythonhosted.org/packages/53/ef/fc4f868f4e2cee79f863883abffceff107875f569b848507319842d2a681/pydantic-2.13.5.tar.gz) | No |
| [pydantic_core](third_party/pydantic-core/METADATA.md) | `2.46.5` | transitive (pydantic) | [MIT](third_party/pydantic-core/LICENSE) | [Download](https://files.pythonhosted.org/packages/af/f9/8a06bea35ef8daf588f707784c973a7046e0034c8d8cfb08828eeffb8b75/pydantic_core-2.46.5.tar.gz) | No |
| [annotated-types](third_party/annotated-types/METADATA.md) | `0.8.0` | transitive (pydantic) | [MIT](third_party/annotated-types/LICENSE) | [Download](https://files.pythonhosted.org/packages/5f/56/a8120250d128bed162cd73c76d45f6ef9991f3e068f62a8ee060afa3104a/annotated_types-0.8.0.tar.gz) | No |
| [typing_extensions](third_party/typing-extensions/METADATA.md) | `4.16.0` | transitive (pydantic) | [PSF-2.0](third_party/typing-extensions/LICENSE) | [Download](https://files.pythonhosted.org/packages/f6/cc/6253133b5bb138fc3306cebfbda2c520f545d36b5be2c7255cc528bb45d6/typing_extensions-4.16.0.tar.gz) | No |
| [typing-inspection](third_party/typing-inspection/METADATA.md) | `0.4.4` | transitive (pydantic) | [MIT](third_party/typing-inspection/LICENSE) | [Download](https://files.pythonhosted.org/packages/a3/26/b09b8010994eccc3c09092e6b34058f36a460eea2d4c3e8b910c695975a0/typing_inspection-0.4.4.tar.gz) | No |
| [PyYAML](third_party/pyyaml/METADATA.md) | `6.0.3` | direct | [MIT](third_party/pyyaml/LICENSE) | [Download](https://files.pythonhosted.org/packages/05/8e/961c0007c59b8dd7729d542c61a4d537767a59645b82a0b521206e1e25c2/pyyaml-6.0.3.tar.gz) | No |
| [rich](third_party/rich/METADATA.md) | `15.0.0` | direct | [MIT](third_party/rich/LICENSE) | [Download](https://files.pythonhosted.org/packages/c0/8f/0722ca900cc807c13a6a0c696dacf35430f72e0ec571c4275d2371fca3e9/rich-15.0.0.tar.gz) | No |
| [markdown-it-py](third_party/markdown-it-py/METADATA.md) | `4.2.0` | transitive (rich) | [MIT](third_party/markdown-it-py/LICENSE) | [Download](https://files.pythonhosted.org/packages/06/ff/7841249c247aa650a76b9ee4bbaeae59370dc8bfd2f6c01f3630c35eb134/markdown_it_py-4.2.0.tar.gz) | No |
| [mdurl](third_party/mdurl/METADATA.md) | `0.1.2` | transitive (rich) | [MIT](third_party/mdurl/LICENSE) | [Download](https://files.pythonhosted.org/packages/d6/54/cfe61301667036ec958cb99bd3efefba235e65cdeb9c84d24a8293ba1d90/mdurl-0.1.2.tar.gz) | No |
| [Pygments](third_party/pygments/METADATA.md) | `2.21.0` | transitive (rich) | [BSD-2-Clause](third_party/pygments/LICENSE) | [Download](https://files.pythonhosted.org/packages/49/2e/ced460408999b33da6b31b0021b0f37d329e202d4169aeb164493778f25b/pygments-2.21.0.tar.gz) | No |
| [google-auth](third_party/google-auth/METADATA.md) | `2.0.0` | optional-runtime (gcp) | [Apache-2.0](third_party/google-auth/LICENSE) | [Download](https://files.pythonhosted.org/packages/a9/0a/96f0691211d9293cdd29ade3fb844da92a56baae95dd9417e5ff5fbb6159/google-auth-2.0.0.tar.gz) | No |
| [google-genai](third_party/google-genai/METADATA.md) | `1.0.0` | optional-runtime (gcp) | [Apache-2.0](third_party/google-genai/LICENSE) | [Download](https://files.pythonhosted.org/packages/2f/c3/fba38ba11a9b97b0a6ca6d46ec0dcd3c7bdf3ecf83eec6e6117ac25106c7/google_genai-1.0.0.tar.gz) | No |
| [google-cloud-aiplatform (vertexai)](third_party/google-cloud-aiplatform/METADATA.md) | `1.60.0` | optional-runtime (gcp) | [Apache-2.0](third_party/google-cloud-aiplatform/LICENSE) | [Download](https://files.pythonhosted.org/packages/db/57/41a6e447bb486c2da67629b5399be78952711d21a400b70a9208109c02a9/google-cloud-aiplatform-1.60.0.tar.gz) | No |
| [anthropic](third_party/anthropic/METADATA.md) | `0.40.0` | optional-runtime (anthropic) | [MIT](third_party/anthropic/LICENSE) | [Download](https://files.pythonhosted.org/packages/4d/d9/c39005f04c602607d68d48d1c917b35af8d16b687b7ca427ca787c39d8b9/anthropic-0.40.0.tar.gz) | No |
| [harbor](third_party/harbor/METADATA.md) | `0.23.0` | optional-runtime (harbor) | [Apache-2.0](third_party/harbor/LICENSE) | [Download](https://files.pythonhosted.org/packages/2a/3a/b05d0e8752d5d531e56fbb2955f0e656c0a9b5fbcd202dbad7313b29d4df/harbor-0.23.0.tar.gz) | No |
| [Roboto](third_party/google-fonts-roboto/METADATA.md) | `91d5d3e5b81e` | frontend-font-asset | [OFL-1.1](third_party/google-fonts-roboto/LICENSE) | [Download](https://codeload.github.com/googlefonts/roboto-classic/zip/91d5d3e5b81efa04a77925cc609fdcdd7ee663d1) | No |
| [Inter](third_party/google-fonts-inter/METADATA.md) | `66647c0bbbe4` | frontend-font-asset | [OFL-1.1](third_party/google-fonts-inter/LICENSE) | [Download](https://codeload.github.com/googlefonts/inter/zip/66647c0bbbe41a850d79d9c76fb13add3378940f) | No |
| [Roboto Mono](third_party/google-fonts-robotomono/METADATA.md) | `111eb14e3678` | frontend-font-asset | [OFL-1.1](third_party/google-fonts-robotomono/LICENSE) | [Download](https://codeload.github.com/googlefonts/RobotoMono/zip/111eb14e367888c9374da4da0b018e72cf8ac46d) | No |
| [setuptools](third_party/setuptools/METADATA.md) | `61.0.0` | build | [MIT](third_party/setuptools/LICENSE) | [Download](https://files.pythonhosted.org/packages/cf/68/bc4babfa1f0853d9164ed8f9fc97e3cc8293fa6e77277fb1a72b4de75ba5/setuptools-61.0.0.tar.gz) | No |
| [pytest](third_party/pytest/METADATA.md) | `7.0.0` | development | [MIT](third_party/pytest/LICENSE) | [Download](https://files.pythonhosted.org/packages/68/89/31bf5c9b68f4a99e9c0bfd16131e9756f02b861466d96fae45a168751801/pytest-7.0.0.tar.gz) | No |
| [google-generativeai](third_party/google-generativeai/METADATA.md) | `0.8.5` | legacy optional import | [Apache-2.0](third_party/google-generativeai/LICENSE) | [Download](https://codeload.github.com/google-gemini/deprecated-generative-ai-python/zip/refs/tags/v0.8.5) | No |
