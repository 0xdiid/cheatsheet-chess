import json

import httpx
import pytest

from chessbench.v13.baselines import baseline
from chessbench.v13.provider import Gateway, ProviderError, plan_request, resolve_model, audit_usage
from chessbench.v13.records import read_sealed


def model(**changes):
    return {"id": "test/model", "name": "Test model", "canonical_slug": "test/model-20260909",
            "reasoning": {"mandatory": True, "supported_efforts": ["high", "low"]}, **changes}


def endpoint(**changes):
    return {"tag": "test/fp16", "provider_name": "Test", "status": 0, "quantization": "fp16",
            "max_completion_tokens": 32768,
            "supported_parameters": ["max_tokens", "reasoning", "response_format", "structured_outputs"],
            "pricing": {"prompt": "0.000001", "completion": "0.000002"}, **changes}


def plan(): return plan_request(model(), {"endpoints": [endpoint()]})


def test_preflight_omits_unsupported_temperature_and_seed_and_pins_endpoint():
    p = plan()
    assert p["temperature"] is None and not p["send_seed"]
    assert p["provider"] == {"only": ["test/fp16"], "allow_fallbacks": False, "require_parameters": True}
    assert p["reasoning"] == {"effort": "low", "exclude": True}
    assert p["output_mode"] == "json"


def test_numeric_reasoning_budget_only_when_advertised_and_repairs_are_bounded():
    m = model(reasoning={"supports_max_tokens": True, "mandatory": False})
    p = plan_request(m, {"endpoints": [endpoint()]})
    assert p["reasoning"]["max_tokens"] == 2048
    assert p["repair_reasoning"]["max_tokens"] == 1024
    m = model(reasoning={"supported_efforts": ["high", "low"], "mandatory": False})
    p = plan_request(m, {"endpoints": [endpoint()]})
    assert p["repair_reasoning"]["enabled"] is False


def test_preflight_rejects_unhealthy_or_insufficient_endpoints_before_post():
    for e in (endpoint(status=-2), endpoint(max_completion_tokens=1000), endpoint(supported_parameters=["max_tokens"])):
        with pytest.raises(ProviderError, match="No currently healthy"):
            plan_request(model(), {"endpoints": [e]})


def test_names_resolve_only_exact_ids_or_unique_short_names():
    assert resolve_model("model", [model()])["id"] == "test/model"
    with pytest.raises(ProviderError, match="Ambiguous"):
        resolve_model("model", [model(), model(id="other/model")])
    with pytest.raises(ProviderError, match="Unknown"):
        resolve_model("totally-different", [model()])


def test_successful_response_is_checkpointed_and_not_billed_again(tmp_path):
    requests = []
    def handler(request):
        requests.append(json.loads(request.content))
        assert (tmp_path / "response.json").exists()  # request saved BEFORE dispatch
        return httpx.Response(200, json={"choices": [{"message": {"content": baseline("principles").model_dump_json()}}],
                                         "usage": {"completion_tokens": 50, "cost": .001}})
    gateway = Gateway(httpx.Client(transport=httpx.MockTransport(handler)), api_key="test-secret")
    args = (plan(), [{"role": "user", "content": "write policy"}], tmp_path / "response.json")
    first = gateway.request(*args, seed=0)
    assert gateway.request(*args, seed=0) == first
    assert len(requests) == 1
    assert "temperature" not in requests[0] and "seed" not in requests[0]
    assert "test-secret" not in (tmp_path / "response.json").read_text()


def test_http_errors_preserve_body_without_credentials_and_do_not_retry(tmp_path):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(404, json={"error": {"message": "No endpoints support parameters", "authorization": "Bearer test-secret"}})
    gateway = Gateway(httpx.Client(transport=httpx.MockTransport(handler)), api_key="test-secret")
    path = tmp_path / "response.json"
    with pytest.raises(ProviderError, match="No endpoints support"):
        gateway.request(plan(), [], path, seed=0)
    saved = read_sealed(path)
    assert saved["http_status"] == 404
    assert saved["response"]["error"]["authorization"] == "[redacted]"
    with pytest.raises(ProviderError, match="Saved request"):
        gateway.request(plan(), [], path, seed=0)
    assert len(calls) == 1


def test_ambiguous_timeout_is_preserved_without_automatic_paid_retry(tmp_path):
    calls = []
    def handler(request):
        calls.append(request)
        raise httpx.ReadTimeout("timed out", request=request)
    gateway = Gateway(httpx.Client(transport=httpx.MockTransport(handler)), api_key="test-secret")
    path = tmp_path / "response.json"
    with pytest.raises(ProviderError, match="delivery/billing unknown"):
        gateway.request(plan(), [], path, seed=0)
    assert read_sealed(path)["delivery_unknown"]
    with pytest.raises(ProviderError): gateway.request(plan(), [], path, seed=0)
    assert len(calls) == 1


def test_usage_anomalies_and_unknown_cost_remain_visible():
    assert audit_usage({}, 100, {})["cost"] is None
    assert audit_usage({}, 100, {})["status"] == "unverified"
    assert audit_usage({"usage": {"completion_tokens": 101}}, 100, {})["status"] == "violated"
    assert audit_usage({"usage": {"completion_tokens": -1}}, 100, {})["status"] == "violated"
    result = audit_usage({"usage": {"completion_tokens": 50, "completion_tokens_details": {"reasoning_tokens": 30}}}, 100, {"max_tokens": 20})
    assert "reasoning cap exceeded" in result["problems"]


def test_standard_capacity_preferred_over_discount_flex():
    normal = endpoint(tag='test', pricing={'prompt': '0.00001', 'completion': '0.00002'})
    flex = endpoint(tag='test/flex', pricing={'prompt': '0.000001', 'completion': '0.000002'})
    assert plan_request(model(), {'endpoints': [flex, normal]})['provider_tag'] == 'test'


def test_base_provider_slug_excludes_advertised_variants():
    normal = endpoint(tag='test', pricing={'prompt': 0, 'completion': 0})
    turbo = endpoint(tag='test/turbo')
    p = plan_request(model(), {'endpoints': [normal, turbo]})
    assert p['provider_tag'] == 'test'
    assert p['provider']['ignore'] == ['test/turbo']


def test_rate_limits_wait_as_asked_then_resend_and_other_errors_do_not(tmp_path):
    calls, waits = [], []
    def handler(request):
        calls.append(request)
        if len(calls) < 3:
            return httpx.Response(429, json={"error": {"code": 429, "metadata": {"headers": {"Retry-After": "14"}}}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})
    gateway = Gateway(httpx.Client(transport=httpx.MockTransport(handler)), api_key="test-secret")
    gateway.sleep = waits.append
    gateway.request(plan(), [{"role": "user", "content": "write policy"}], tmp_path / "ok.json", seed=0)
    assert len(calls) == 3 and waits == [14.0, 14.0]
    calls.clear()
    gateway.client = httpx.Client(transport=httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(429, json={"error": {}})))
    with pytest.raises(ProviderError, match="429"):
        gateway.request(plan(), [{"role": "user", "content": "write policy"}], tmp_path / "limited.json", seed=0)
    assert len(calls) == 5
