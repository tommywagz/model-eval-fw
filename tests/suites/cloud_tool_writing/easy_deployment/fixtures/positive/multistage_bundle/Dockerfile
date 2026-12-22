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

# syntax=docker/dockerfile:1
ARG PY_VERSION=3.12

# Stage 1: resolve dependencies (none today, but keeps the image reproducible).
FROM python:${PY_VERSION}-slim AS deps
WORKDIR /build
COPY requirements.txt .
RUN pip wheel --no-cache-dir -r requirements.txt -w /wheels

# Stage 2: minimal distroless runtime (ENTRYPOINT is the Python interpreter).
FROM gcr.io/distroless/python3-debian12:nonroot
WORKDIR /app
COPY --from=deps /build/requirements.txt ./requirements.txt
COPY --chown=nonroot:nonroot main.py ./
COPY --chown=nonroot:nonroot inventory ./inventory
COPY --chown=nonroot:nonroot config/settings.json ./config/settings.json
ENV APP_ENV=production
USER nonroot
EXPOSE 8080
CMD ["main.py"]
