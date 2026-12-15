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

"""Tests for Vertex CLI curl requests, direct REST prompting, model access error trapping, and UI pop-up metadata."""

from __future__ import annotations

import json
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from devbench.models.base import VertexModelAccessError
from devbench.models.factory import get_model_client
from devbench.models.providers.vertex_anthropic import VertexAnthropicClient
from devbench.models.providers.vertex_genai import VertexGenAIClient
from devbench.models.vertex_rest import (
    build_vertex_curl_command,
    execute_vertex_rest_prompt,
)
from devbench.ui.web.server import (
    get_gcp_config_Snapshot,
    link_gcp_project,
    update_gcp_config,
    verify_model_access,
)


def test_build_vertex_curl_commands():
    """Verify equivalent shell curl commands are generated with gcloud auth application-default print-access-token."""
    # 1. Gemini
    gemini_cmd = build_vertex_curl_command(
        model_name="gemini-3.1-pro",
        prompt="Explain cloud architecture",
        project_id="test-proj-123",
        location="us-central1",
        system_instruction="You are a cloud architect.",
        publisher="google",
    )
    assert "curl -X POST" in gemini_cmd
    assert "us-central1-aiplatform.googleapis.com" in gemini_cmd
    assert "projects/test-proj-123/locations/us-central1/publishers/google/models/gemini-3.1-pro:generateContent" in gemini_cmd
    assert 'Authorization: Bearer $(gcloud auth application-default print-access-token)' in gemini_cmd
    assert "Explain cloud architecture" in gemini_cmd
    assert "You are a cloud architect." in gemini_cmd

    # 2. Anthropic Claude
    claude_cmd = build_vertex_curl_command(
        model_name="claude-sonnet-4-5",
        prompt="Synthesize an agent skill",
        project_id="test-proj-123",
        location="us-east5",
        publisher="anthropic",
    )
    assert "publishers/anthropic/models/claude-sonnet-4-5:rawPredict" in claude_cmd
    assert 'Authorization: Bearer $(gcloud auth application-default print-access-token)' in claude_cmd
    assert "vertex-2023-10-16" in claude_cmd

    # 3. Model-as-a-Service (Mistral / Llama)
    maas_cmd = build_vertex_curl_command(
        model_name="mistralai/mistral-large-2411",
        prompt="Refactor this function",
        project_id="test-proj-123",
        location="us-central1",
        publisher="mistralai",
    )
    assert "endpoints/openapi/chat/completions" in maas_cmd
    assert 'Authorization: Bearer $(gcloud auth application-default print-access-token)' in maas_cmd


def test_client_as_curl_command_method():
    """Test that model clients expose `as_curl_command` for easy CLI execution."""
    gemini_client = VertexGenAIClient(
        model_name="gemini-3.8-flash",
        project_id="my-gcp-project",
        location="us-central1",
    )
    cmd = gemini_client.as_curl_command("Hello Gemini", system_instruction="Be concise")
    assert "gemini-3.8-flash:generateContent" in cmd
    assert "gcloud auth application-default print-access-token" in cmd
    assert "Be concise" in cmd

    claude_client = VertexAnthropicClient(
        model_name="claude-sonnet-4-5",
        project_id="my-gcp-project",
        location="us-east5",
    )
    claude_cmd = claude_client.as_curl_command("Hello Claude")
    assert "claude-sonnet-4-5:rawPredict" in claude_cmd


def test_execute_vertex_rest_prompt_success():
    """Test executing a prompt directly via HTTP REST mock."""
    gemini_mock_resp = {
        "candidates": [
            {
                "content": {"parts": [{"text": "Cloud Run scales automatically."}]},
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 15,
            "candidatesTokenCount": 6,
        },
    }

    mock_resp_obj = MagicMock()
    mock_resp_obj.read.return_value = json.dumps(gemini_mock_resp).encode("utf-8")
    mock_resp_obj.__enter__.return_value = mock_resp_obj

    with patch("urllib.request.urlopen", return_value=mock_resp_obj):
        resp = execute_vertex_rest_prompt(
            model_name="gemini-3.1-pro",
            prompt="How does Cloud Run scale?",
            project_id="my-proj",
            location="us-central1",
            access_token="mock-oauth-token",
            publisher="google",
        )

    assert resp.text == "Cloud Run scales automatically."
    assert resp.input_tokens == 15
    assert resp.output_tokens == 6
    assert resp.raw_response["engine"] == "vertex_rest"


def test_execute_vertex_rest_prompt_permission_denied_raises_model_access_error():
    """Test that GCP 403 / PERMISSION_DENIED is caught and converted to VertexModelAccessError."""
    error_body = json.dumps(
        {
            "error": {
                "code": 403,
                "message": "Vertex AI Model Garden model 'publishers/anthropic/models/claude-sonnet-4-5' has not been enabled for project '123456'.",
                "status": "PERMISSION_DENIED",
            }
        }
    ).encode("utf-8")

    mock_http_err = urllib.error.HTTPError(
        url="https://us-east5-aiplatform.googleapis.com/...",
        code=403,
        msg="Forbidden",
        hdrs={},
        fp=MagicMock(read=MagicMock(return_value=error_body)),
    )

    with patch("urllib.request.urlopen", side_effect=mock_http_err):
        with pytest.raises(VertexModelAccessError) as exc_info:
            execute_vertex_rest_prompt(
                model_name="claude-sonnet-4-5",
                prompt="Ping",
                project_id="test-proj-403",
                location="us-east5",
                access_token="mock-token",
                publisher="anthropic",
            )

    err = exc_info.value
    assert err.status_code == 403
    assert err.error_status == "PERMISSION_DENIED"
    assert "has not been enabled for project" in err.message
    assert "gcloud auth application-default login" in err.remediation
    assert "https://console.cloud.google.com/vertex-ai/model-garden?project=test-proj-403" in err.remediation

    d = err.to_dict()
    assert d["error_type"] == "MODEL_ACCESS_DENIED"
    assert d["model_id"] == "claude-sonnet-4-5"
    assert d["project_id"] == "test-proj-403"


def test_vertex_genai_and_anthropic_clients_support_curl_auth_mode():
    """Verify clients invoke the REST/curl engine when auth_mode='vertex_rest' or 'curl'."""
    with patch("devbench.models.vertex_rest.execute_vertex_rest_prompt") as mock_exec:
        from devbench.models.base import ModelResponse

        mock_exec.return_value = ModelResponse(
            text="Mocked REST output",
            raw_response={"engine": "vertex_rest"},
            input_tokens=10,
            output_tokens=5,
            latency_ms=12.5,
        )

        client = get_model_client(
            alias="gemini-3.1-pro",
            mode="live",
            no_cache=True,
            auth_mode="vertex_rest",
            project_id="test-proj-curl",
            location="us-central1",
        )
        resp = client.generate("Test prompt via curl/REST unique 9999")
        assert resp.text == "Mocked REST output"
        assert mock_exec.called
        kwargs = mock_exec.call_args[1]
        assert kwargs["project_id"] == "test-proj-curl"
        assert kwargs["location"] == "us-central1"


def test_web_ui_model_verify_returns_model_access_denied_structure():
    """Verify /api/gcp/models/verify returns error_type: MODEL_ACCESS_DENIED when access fails."""
    import copy
    import devbench.ui.web.server as srv

    srv._ensure_gcp_runtime_state()
    with srv.GCP_STATE_LOCK:
        saved_state = copy.deepcopy(srv.GCP_RUNTIME_STATE)

    fake_catalog = [
        {
            "id": "claude-sonnet-4-5",
            "name": "Claude Sonnet 4.5",
            "model_name": "claude-sonnet-4-5",
            "publisher": "anthropic",
            "discovered": True,
            "enabled": True,
            "location": "us-east5",
        }
    ]

    try:
        with patch("devbench.gcp.model_garden.get_access_token", return_value=("mock-token", "mock-src")):
            with patch("devbench.gcp.model_garden.probe_model_access") as mock_probe:
                mock_probe.return_value = {
                    "enabled": False,
                    "enablement": "not_enabled",
                    "detail": "Not enabled for this project — enable it in Vertex AI Model Garden",
                }
                update_gcp_config(project_id="pop-up-test-proj", location="us-east5")
                with srv.GCP_STATE_LOCK:
                    srv.GCP_RUNTIME_STATE["models"] = fake_catalog

                result = verify_model_access("claude-sonnet-4-5")
                assert result["enabled"] is False
                assert result["error_type"] == "MODEL_ACCESS_DENIED"
                assert "gcloud auth application-default login" in result["remediation"]
                assert "https://console.cloud.google.com/vertex-ai/model-garden?project=pop-up-test-proj" in result["model_garden_url"]
    finally:
        with srv.GCP_STATE_LOCK:
            srv.GCP_RUNTIME_STATE = saved_state


def test_web_ui_static_contains_popup_modal_and_adc_instructions():
    """Verify index.html and app.js include the modal and gcloud auth application-default login instructions."""
    from pathlib import Path

    static_dir = Path(__file__).resolve().parents[1] / "src" / "devbench" / "ui" / "web" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    app_js = (static_dir / "app.js").read_text(encoding="utf-8")
    styles_css = (static_dir / "styles.css").read_text(encoding="utf-8")

    # index.html checks
    assert 'id="model-access-modal"' in index_html
    assert "gcloud auth application-default login" in index_html
    assert 'id="modal-model-garden-link"' in index_html
    assert 'id="modal-reverify-btn"' in index_html

    # app.js checks
    assert "showModelAccessModal" in app_js
    assert "closeModelAccessModal" in app_js
    assert "retryModelVerificationFromModal" in app_js
    assert "gcloud auth application-default login" in app_js

    # styles.css checks
    assert ".modal-overlay" in styles_css
    assert ".modal-card" in styles_css
    assert ".gcp-adc-instructions-card" in styles_css


def test_build_vertex_curl_command_gcp_md_managed_and_dedicated_endpoint():
    """Verify curl commands generated for managed and dedicated endpoints strictly follow GCP.md specifications."""
    # Step 4.2.A: Google Managed Models (Gemini via Vertex API)
    managed_cmd = build_vertex_curl_command(
        model_name="publishers/google/models/gemini-3.8-flash",
        prompt="Evaluate this response for safety and accuracy.",
        project_id="my-eval-project-123",
        location="us-central1",
        params={"temperature": 0.2, "max_output_tokens": 1024},
    )
    assert "https://us-central1-aiplatform.googleapis.com/v1/projects/my-eval-project-123/locations/us-central1/publishers/google/models/gemini-3.8-flash:generateContent" in managed_cmd
    assert "Authorization: Bearer $(gcloud auth application-default print-access-token)" in managed_cmd
    assert "Evaluate this response for safety and accuracy." in managed_cmd
    assert '"temperature": 0.2' in managed_cmd
    assert '"maxOutputTokens": 1024' in managed_cmd

    # Step 4.2.B: Model Garden Dedicated Endpoints (Open Models / vLLM / HuggingFace)
    # Using raw ENDPOINT_ID per Step 2.6 and Step 3
    dedicated_cmd = build_vertex_curl_command(
        model_name="meta/llama-3.1-70b-instruct",
        prompt="Evaluate this text for quality.",
        project_id="my-eval-project-123",
        location="us-central1",
        endpoint_resource_name="8371920481729019904",
        params={"temperature": 0.0, "max_output_tokens": 512},
    )
    assert "https://us-central1-aiplatform.googleapis.com/v1/projects/my-eval-project-123/locations/us-central1/endpoints/8371920481729019904:predict" in dedicated_cmd
    assert "Authorization: Bearer $(gcloud auth application-default print-access-token)" in dedicated_cmd
    assert "Evaluate this text for quality." in dedicated_cmd
    assert '"max_tokens": 512' in dedicated_cmd
    assert '"temperature": 0.0' in dedicated_cmd


def test_vertex_endpoint_client_normalizes_endpoint_id():
    """Verify VertexEndpointClient accepts a raw endpoint ID and normalizes it to full GCP resource path."""
    from devbench.models.providers.vertex_endpoint import VertexEndpointClient

    client = VertexEndpointClient(
        model_name="meta/llama-3.1-70b-instruct",
        endpoint_resource_name="728193049102",
        project_id="my-eval-project-123",
        location="us-central1",
    )
    assert client.endpoint_resource_name == "projects/my-eval-project-123/locations/us-central1/endpoints/728193049102"
    curl = client.as_curl_command("Test prompt")
    assert "projects/my-eval-project-123/locations/us-central1/endpoints/728193049102:predict" in curl


def test_register_custom_gcp_model_managed_and_dedicated():
    """Verify register_custom_gcp_model supports both 'managed' and 'dedicated_endpoint' configurations."""
    import copy
    import devbench.ui.web.server as srv
    from devbench.models.factory import get_model_client

    srv._ensure_gcp_runtime_state()
    with srv.GCP_STATE_LOCK:
        saved_state = copy.deepcopy(srv.GCP_RUNTIME_STATE)

    link_path = srv._link_state_path()
    existed = link_path.exists()
    saved_content = link_path.read_text(encoding="utf-8") if existed else None

    try:
        with patch.object(srv, "_persist_link"):
            # 1. Register a managed model per Step 3
            managed_entry = srv.register_custom_gcp_model(
                model_type="managed",
                endpoint_id_or_name="publishers/google/models/gemini-3.8-flash",
                project_id="my-eval-project-123",
                region="us-central1",
                display_name="Custom Flash MIQ",
            )
            assert managed_entry["backend_provider"] == "vertex_genai"
            assert managed_entry["model_name"] == "gemini-3.8-flash"
            assert managed_entry["enabled"] is True

            # Factory can instantiate it
            managed_client = get_model_client(managed_entry["id"], mode="mock")
            assert managed_client.model_name == "gemini-3.8-flash"
            assert managed_client.project_id == "my-eval-project-123"

            # 2. Register a dedicated endpoint per Step 3
            dedicated_entry = srv.register_custom_gcp_model(
                model_type="dedicated_endpoint",
                endpoint_id_or_name="728193049102",
                project_id="my-eval-project-123",
                region="us-central1",
                display_name="Dedicated Llama 3 Endpoint",
            )
            assert dedicated_entry["backend_provider"] == "vertex_endpoint"
            assert dedicated_entry["endpoint_resource_name"] == "projects/my-eval-project-123/locations/us-central1/endpoints/728193049102"
            assert dedicated_entry["enabled"] is True

            # Factory can instantiate the dedicated endpoint client
            dedicated_client = get_model_client(dedicated_entry["id"], mode="mock")
            assert dedicated_client.provider == "vertex_endpoint"
            assert getattr(dedicated_client, "endpoint_resource_name") == "projects/my-eval-project-123/locations/us-central1/endpoints/728193049102"
    finally:
        with srv.GCP_STATE_LOCK:
            srv.GCP_RUNTIME_STATE = saved_state
        if existed and saved_content:
            link_path.write_text(saved_content, encoding="utf-8")
        elif not existed and link_path.exists():
            link_path.unlink()


def test_web_ui_static_contains_custom_endpoint_setup_card():
    """Verify index.html and app.js include the custom model/endpoint registration UI per GCP.md."""
    from pathlib import Path

    static_dir = Path(__file__).resolve().parents[1] / "src" / "devbench" / "ui" / "web" / "static"
    index_html = (static_dir / "index.html").read_text(encoding="utf-8")
    app_js = (static_dir / "app.js").read_text(encoding="utf-8")

    assert 'id="custom-gcp-model-card"' in index_html
    assert 'id="custom-model-type-select"' in index_html
    assert 'id="custom-endpoint-id-input"' in index_html
    assert 'onclick="submitCustomGcpModel()"' in index_html

    assert "onCustomModelTypeChange" in app_js
    assert "submitCustomGcpModel" in app_js
    assert "/api/gcp/models/register" in app_js
