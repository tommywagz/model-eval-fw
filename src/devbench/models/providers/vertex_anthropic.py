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

"""Vertex AI Anthropic provider for Claude models served via Vertex AI."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from devbench.models.base import BaseModelClient, ModelResponse, synthesize_mock_response


class VertexAnthropicClient(BaseModelClient):
    """Integrates Anthropic Claude models served via Google Cloud Vertex AI."""

    def __init__(
        self,
        alias: str = "claude-sonnet-4-6",
        model_name: str = "claude-sonnet-4-6",
        mode: str = "mock",
        project_id: str = "devbench-eval-sandbox",
        location: str = "us-east5",
        sdk_client: Optional[Any] = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            alias=alias,
            model_name=model_name,
            provider="vertex_anthropic",
            mode=mode,
            project_id=project_id,
            location=location,
            **kwargs,
        )
        self.sdk_client = sdk_client

    def _invoke_live(
        self,
        prompt: str,
        system_instruction: Optional[str],
        params: Dict[str, Any],
    ) -> ModelResponse:
        start = time.perf_counter()
        use_vertex = self.resolve_use_vertex()

        # If curl or vertex_rest mode is requested, use the direct REST/curl engine
        if use_vertex and self.auth_mode in ("curl", "vertex_rest", "rest"):
            from devbench.models.vertex_rest import execute_vertex_rest_prompt

            return execute_vertex_rest_prompt(
                model_name=self.model_name,
                prompt=prompt,
                project_id=self.project_id,
                location=self.location,
                system_instruction=system_instruction,
                params=params,
                publisher="anthropic",
            )

        if self.sdk_client is not None:
            raw = self.sdk_client.messages_create(
                model=self.model_name,
                max_tokens=int(params.get("max_output_tokens", 4096)),
                temperature=float(params.get("temperature", 0.0)),
                system=system_instruction or "",
                messages=[{"role": "user", "content": prompt}],
            )
            text = getattr(raw, "text", str(raw))
            latency = (time.perf_counter() - start) * 1000.0
            return ModelResponse(
                text=text,
                raw_response={
                    "sdk": "injected_anthropic_vertex" if use_vertex else "injected_anthropic_api",
                    "mode": "vertex" if use_vertex else "api_key",
                    "model": self.model_name,
                },
                input_tokens=len(prompt.split()),
                output_tokens=len(text.split()),
                latency_ms=round(latency, 3),
                finish_reason="STOP",
            )

        import os

        region = self.location or "global"

        try:
            if use_vertex:
                from anthropic import AnthropicVertex  # type: ignore

                client = AnthropicVertex(project_id=self.project_id, region=region)
            else:
                from anthropic import Anthropic  # type: ignore

                api_key = self.api_key or os.environ.get("ANTHROPIC_API_KEY")
                client = Anthropic(api_key=api_key)

            create_kwargs: Dict[str, Any] = {
                "model": self.model_name,
                "max_tokens": int(params.get("max_output_tokens", 4096)),
                "temperature": float(params.get("temperature", 0.0)),
                "messages": [{"role": "user", "content": prompt}],
            }
            if system_instruction:
                create_kwargs["system"] = system_instruction
            resp = client.messages.create(**create_kwargs)
            latency = (time.perf_counter() - start) * 1000.0
            content_blocks = getattr(resp, "content", [])
            text = "".join(getattr(b, "text", "") for b in content_blocks)
            usage = getattr(resp, "usage", None)
            in_tok = int(getattr(usage, "input_tokens", len(prompt.split())))
            out_tok = int(getattr(usage, "output_tokens", len(text.split())))
            return ModelResponse(
                text=text,
                raw_response={
                    "sdk": "anthropic-vertex" if use_vertex else "anthropic-api",
                    "mode": "vertex" if use_vertex else "api_key",
                    "model": self.model_name,
                    "project_id": self.project_id if use_vertex else None,
                    "location": region if use_vertex else None,
                },
                input_tokens=in_tok,
                output_tokens=out_tok,
                latency_ms=round(latency, 3),
                finish_reason=str(getattr(resp, "stop_reason", "STOP")),
            )
        except ImportError:
            if use_vertex:
                # If anthropic SDK is not installed, fallback to direct Vertex REST/curl
                from devbench.models.vertex_rest import execute_vertex_rest_prompt

                return execute_vertex_rest_prompt(
                    model_name=self.model_name,
                    prompt=prompt,
                    project_id=self.project_id,
                    location=region,
                    system_instruction=system_instruction,
                    params=params,
                    publisher="anthropic",
                )
            raise
        except Exception as exc:
            err_str = str(exc)
            if use_vertex and any(k in err_str.lower() for k in ("permission", "denied", "not enabled", "terms", "403", "404")):
                from devbench.models.base import VertexModelAccessError

                raise VertexModelAccessError(
                    model_id=self.model_name,
                    project_id=self.project_id,
                    location=region,
                    message=err_str,
                ) from exc
            raise

    def as_curl_command(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        **kwargs: Any,
    ) -> str:
        """Return the equivalent shell curl command to prompt this model via Vertex AI."""
        from devbench.models.vertex_rest import build_vertex_curl_command

        params = self._merge_params(kwargs)
        return build_vertex_curl_command(
            model_name=self.model_name,
            prompt=prompt,
            project_id=self.project_id,
            location=self.location,
            system_instruction=system_instruction,
            params=params,
            publisher="anthropic",
        )

    def generate(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        **kwargs: Any,
    ) -> ModelResponse:
        params = self._merge_params(kwargs)

        def _call() -> ModelResponse:
            if self.mode == "live":
                return self._invoke_live(prompt, system_instruction, params)
            return synthesize_mock_response(
                alias=self.alias,
                model_name=self.model_name,
                provider=self.provider,
                prompt=prompt,
                system_instruction=system_instruction,
                params=params,
            )

        return self._execute_with_cache(prompt, system_instruction, params, _call)

    def chat(
        self,
        messages: List[Dict[str, str]],
        **kwargs: Any,
    ) -> ModelResponse:
        system_parts: List[str] = []
        turn_lines: List[str] = []
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role == "system":
                system_parts.append(content)
            else:
                turn_lines.append(f"[{role.upper()}]: {content}")
        combined_prompt = "\n".join(turn_lines)
        sys_inst = "\n".join(system_parts) if system_parts else kwargs.pop("system_instruction", None)
        return self.generate(prompt=combined_prompt, system_instruction=sys_inst, **kwargs)
