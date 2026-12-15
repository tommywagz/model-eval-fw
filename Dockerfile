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

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    PORT=8080 \
    HOST=0.0.0.0 \
    DEVBENCH_STATE_DIR=/tmp/devbench_state \
    GOOGLE_CLOUD_PROJECT="" \
    VERTEX_PROJECT_ID=""

WORKDIR /app

# Copy license notices, package metadata, and source code
COPY LICENSE NOTICE THIRD_PARTY_NOTICES.md pyproject.toml README.md SCENARIOS.MD /app/
COPY third_party/ /app/third_party/
COPY configs/ /app/configs/
COPY src/ /app/src/
COPY tests/ /app/tests/

# Install DevBench in editable mode so /app source and static assets are directly served
RUN pip install --no-cache-dir -e . google-auth

EXPOSE 8080

CMD ["python3", "-m", "devbench.ui.web.server"]
