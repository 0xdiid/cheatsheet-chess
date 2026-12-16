"""Capability-aware OpenRouter requests with frozen endpoints and durable errors."""

from __future__ import annotations

import copy
import difflib
import math
import os
from pathlib import Path
import re
from urllib.parse import quote

import httpx

from .config import MAX_TOKENS, REPAIR_TOKENS, REASONING_TOKENS
from .policy import Constitution
from .records import digest, read_sealed, seal, write_json

BASE_URL = "https://openrouter.ai/api/v1"


class ProviderError(RuntimeError):
    def __init__(self, message, *, status=None, artifact=None):
        super().__init__(message)
        self.status, self.artifact = status, artifact


def redact(value, key=None):
    if isinstance(value, dict):
        return {k: ("[redacted]" if k.lower() in ("authorization", "api_key", "apikey") else redact(v, key)) for k, v in value.items()}
    if isinstance(value, list): return [redact(v, key) for v in value]
    if isinstance(value, str):
        if key: value = value.replace(key, "[redacted]")
        return re.sub(r"(?i)bearer\s+[A-Za-z0-9_.-]+|sk-or-[A-Za-z0-9_-]+", "[redacted]", value)
    return value


def strict_schema():
    """Require explicit defaults for providers' strict JSON-schema subset."""
    schema = copy.deepcopy(Constitution.model_json_schema())
    def visit(value):
        if isinstance(value, dict):
            value.pop("default", None)
            if "const" in value: value["enum"] = [value.pop("const")]
            if value.get("type") == "object" and "properties" in value:
                value["additionalProperties"] = False
                value["required"] = list(value["properties"])
            for child in value.values(): visit(child)
        elif isinstance(value, list):
            for child in value: visit(child)
    visit(schema)
    return schema


def reasoning_controls(model, supported, *, repair=False):
    metadata = model.get("reasoning")
    if not metadata:
        return None, "No reasoning controls advertised; provider default recorded as unknown."
    if "reasoning" not in supported:
        raise ProviderError("Reasoning model has no endpoint advertising reasoning controls")
    if metadata.get("supports_max_tokens"):
        return {"max_tokens": 1024 if repair else REASONING_TOKENS, "exclude": True}, "Advertised token-budget reasoning."
    if repair and metadata.get("mandatory") is False:
        return {"enabled": False, "exclude": True}, "Reasoning disabled for format repair; model advertises optional reasoning."
    efforts = metadata.get("supported_efforts", [])
    if efforts is None: efforts = ["low", "minimal", "medium", "high"]
    effort = next((e for e in ("low", "minimal", "medium", "high", "xhigh", "max") if e in efforts), None)
    if effort is None:
        raise ProviderError("Reasoning model does not advertise a supported effort or token-budget control")
    return {"effort": effort, "exclude": True}, "Advertised effort control; not a guaranteed numeric reasoning cap."


def resolve_model(value, models):
    exact = [m for m in models if m["id"] == value]
    if exact: return exact[0]
    short = [m for m in models if m["id"].split("/", 1)[-1] == value]
    if len(short) == 1: return short[0]
    if len(short) > 1: raise ProviderError("Ambiguous model name; use one of: " + ", ".join(m["id"] for m in short))
    suggestions = difflib.get_close_matches(value, [m["id"] for m in models], n=3)
    raise ProviderError(f"Unknown model {value!r}." + (" Closest IDs: " + ", ".join(suggestions) if suggestions else " Run chessbench models to list available IDs."))


def plan_request(model, endpoint_data):
    candidates = []
    for endpoint in endpoint_data.get("endpoints", []):
        supported = set(endpoint.get("supported_parameters") or [])
        if endpoint.get("status", 0) != 0 or not endpoint.get("tag"):
            continue
        if "max_tokens" not in supported:
            continue
        cap = endpoint.get("max_completion_tokens") or (model.get("top_provider") or {}).get("max_completion_tokens")
        if cap is not None and cap < MAX_TOKENS:
            continue
        try:
            normal, note = reasoning_controls(model, supported)
            repair, repair_note = reasoning_controls(model, supported, repair=True)
        except ProviderError:
            continue
        output = "schema" if "structured_outputs" in supported and "response_format" in supported else "json" if "response_format" in supported else "text"
        pricing = endpoint.get("pricing") or {}
        try:
            price = float(pricing["prompt"]) + float(pricing["completion"])
            if not math.isfinite(price) or price < 0: price = math.inf
        except (KeyError, TypeError, ValueError):
            price = math.inf
        # Prefer ordinary capacity over discount flex/batch service, then a
        # native provider, structured output and documented >=8-bit precision.
        # Price only breaks those capability preferences.
        deferred = any(part in ("flex", "batch") for part in endpoint["tag"].split("/"))
        native = endpoint["tag"].split("/")[0] == model["id"].split("/")[0]
        precision = endpoint.get("quantization") in ("bf16", "fp16", "fp32", "fp8", "int8")
        key = (deferred, not native, {"schema": 0, "json": 1, "text": 2}[output], not precision, price, endpoint["tag"])
        candidates.append((key, endpoint, normal, repair, note, repair_note, output))
    if not candidates:
        raise ProviderError(f"No currently healthy endpoint for {model['id']} supports the required completion/reasoning controls")
    _, endpoint, normal, repair, note, repair_note, output = min(candidates, key=lambda x: x[0])
    supported = set(endpoint["supported_parameters"])
    routing = {"only": [endpoint["tag"]], "allow_fallbacks": False, "require_parameters": True}
    # A base slug matches its provider's region/variant endpoints. Exclude
    # advertised siblings so selecting a base endpoint does not change precision
    # or region behind the frozen capability plan.
    if "/" not in endpoint["tag"]:
        variants = sorted({e["tag"] for e in endpoint_data["endpoints"]
                           if isinstance(e.get("tag"), str) and e["tag"].startswith(endpoint["tag"] + "/")})
        if variants: routing["ignore"] = variants
    return {"model": model["id"], "canonical_model": model.get("canonical_slug"),
            "provider_tag": endpoint["tag"], "provider_name": endpoint.get("provider_name"),
            "quantization": endpoint.get("quantization"), "supported_parameters": sorted(supported),
            "max_tokens": MAX_TOKENS, "repair_tokens": REPAIR_TOKENS,
            "reasoning": normal, "repair_reasoning": repair, "reasoning_note": note, "repair_reasoning_note": repair_note,
            "temperature": .2 if "temperature" in supported else None,
            "send_seed": "seed" in supported, "output_mode": output,
            "provider": routing,
            "catalog_snapshot": {"model": model, "endpoint": endpoint},
            "note": "Frozen per-endpoint settings. Unsupported optional temperature/seed controls are omitted before any paid request."}


class Gateway:
    def __init__(self, client=None, api_key=None):
        self.api_key = api_key if api_key is not None else os.environ.get("OPENROUTER_API_KEY")
        self.client = client or httpx.Client(timeout=httpx.Timeout(300, connect=15, write=30, pool=15))
        self.owns_client, self.catalog = client is None, None

    def close(self):
        if self.owns_client: self.client.close()

    def models(self):
        if self.catalog is None:
            response = self.get_catalog("/models")
            if response.is_error:
                raise ProviderError(f"Model catalog HTTP {response.status_code}: {redact(response.text[:1000], self.api_key)}", status=response.status_code)
            self.catalog = response.json()["data"]
            if not isinstance(self.catalog, list) or not all(isinstance(m, dict) and isinstance(m.get("id"), str) for m in self.catalog):
                raise ProviderError("Malformed model catalog")
        return self.catalog

    def get_catalog(self, path):
        try:
            response = self.client.get(BASE_URL + path)
            if not response.is_error:
                body = response.json()
                if not isinstance(body, dict) or "data" not in body:
                    raise ProviderError("Malformed provider catalog response")
            return response
        except (httpx.HTTPError, ValueError) as exc:
            raise ProviderError(f"Provider preflight failed: {redact(str(exc), self.api_key)}") from exc

    def preflight(self, model):
        resolved = resolve_model(model, self.models())
        response = self.get_catalog("/models/" + quote(resolved["id"], safe="/") + "/endpoints")
        if response.is_error:
            raise ProviderError(f"Endpoint catalog HTTP {response.status_code}: {redact(response.text[:1000], self.api_key)}", status=response.status_code)
        data = response.json()["data"]
        if not isinstance(data, dict) or not isinstance(data.get("endpoints"), list):
            raise ProviderError("Malformed endpoint catalog")
        return plan_request(resolved, data)

    def request(self, plan, messages, checkpoint, *, seed, repair=False):
        checkpoint = Path(checkpoint)
        request = {"model": plan["model"], "messages": messages, "max_tokens": plan["repair_tokens"] if repair else plan["max_tokens"],
                   "provider": plan["provider"]}
        reasoning = plan["repair_reasoning"] if repair else plan["reasoning"]
        if reasoning is not None: request["reasoning"] = reasoning
        if plan["temperature"] is not None: request["temperature"] = plan["temperature"]
        if plan["send_seed"]: request["seed"] = seed
        if plan["output_mode"] == "schema":
            request["response_format"] = {"type": "json_schema", "json_schema": {"name": "chess_constitution", "strict": True, "schema": strict_schema()}}
        elif plan["output_mode"] == "json":
            request["response_format"] = {"type": "json_object"}
        request_hash = digest(request)
        if checkpoint.exists():
            saved = read_sealed(checkpoint)
            if saved["request_sha256"] != request_hash: raise ValueError("saved author request does not match this session")
            if saved["status"] != "response":
                raise ProviderError(f"Saved request failed or delivery is unknown; inspect {checkpoint}. Use --fresh to start a new attempt.",
                                    status=saved.get("http_status"), artifact=str(checkpoint))
            return saved["response"]
        if not self.api_key:
            raise ProviderError("Set OPENROUTER_API_KEY to author a model constitution. Local evaluate, build, trace and baseline commands need no key.")
        envelope = {"request": request, "request_sha256": request_hash, "status": "prepared"}
        write_json(checkpoint, seal(envelope))
        try:
            response = self.client.post(BASE_URL + "/chat/completions", json=request,
                headers={"Authorization": "Bearer " + self.api_key, "X-OpenRouter-Title": "chessbench 1.3"})
        except httpx.HTTPError as exc:
            write_json(checkpoint, seal({**envelope, "status": "transport_error", "delivery_unknown": True,
                "error": redact(str(exc), self.api_key)}))
            raise ProviderError(f"Transport failure; request delivery/billing unknown. Saved at {checkpoint}", artifact=str(checkpoint)) from exc
        try: body = response.json()
        except ValueError: body = {"raw_body": response.text[:16000]}
        body = redact(body, self.api_key)
        error = response.is_error or not isinstance(body, dict) or body.get("error") is not None or "choices" not in body
        saved = {**envelope, "status": "http_error" if error else "response", "http_status": response.status_code,
                 "response": body, "response_request_id": response.headers.get("x-request-id")}
        write_json(checkpoint, seal(saved))
        if error:
            detail = str(body.get("error", body) if isinstance(body, dict) else body)[:1200]
            raise ProviderError(f"Provider HTTP {response.status_code}: {detail}. Saved at {checkpoint}", status=response.status_code, artifact=str(checkpoint))
        return body


def audit_usage(response, limit, reasoning):
    usage = response.get("usage") or {}
    if not isinstance(usage, dict): usage = {}
    completion = usage.get("completion_tokens")
    details = usage.get("completion_tokens_details") or {}
    thinking = details.get("reasoning_tokens") if isinstance(details, dict) else None
    problems = []
    if type(completion) is int and completion < 0: problems.append("negative completion usage")
    if type(thinking) is int and thinking < 0: problems.append("negative reasoning usage")
    if type(completion) is int and completion > limit: problems.append("completion cap exceeded")
    if type(thinking) is int and type(completion) is int and thinking > completion: problems.append("reasoning exceeds total completion tokens")
    if reasoning and "max_tokens" in reasoning and type(thinking) is int and thinking > reasoning["max_tokens"]:
        problems.append("reasoning cap exceeded")
    cost = usage.get("cost")
    if cost is not None and (type(cost) not in (int, float) or not math.isfinite(cost) or cost < 0):
        problems.append("invalid reported cost"); cost = None
    verified = type(completion) is int and (not reasoning or "max_tokens" not in reasoning or type(thinking) is int)
    return {"completion_tokens": completion, "reasoning_tokens": thinking, "cost": cost,
            "status": "violated" if problems else "reported_within_limits" if verified else "unverified",
            "problems": problems, "effective_reasoning": response.get("reasoning"),
            "provider": response.get("provider"), "resolved_model": response.get("model")}
