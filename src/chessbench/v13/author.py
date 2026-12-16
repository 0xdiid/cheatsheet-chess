"""Three measured revisions, each with one separate bounded format repair."""

from pathlib import Path
import json

from ..jsonutil import extract_json
from . import benchmark, fixtures, guide
from .baselines import baseline
from .config import DEFAULTS, AUTHOR_ROUNDS, REPAIRS_PER_ROUND, MAX_TOKENS, REPAIR_TOKENS
from .policy import Constitution
from .provider import ProviderError, audit_usage
from .records import digest, environment, freeze_manifest, read_sealed, seal, verify_source, write_json, SourceDrift
from .vocabulary import CATALOG

AUTHOR_SPEC = {
    "version": "classical-author-1.4", "rounds": AUTHOR_ROUNDS, "repairs_per_round": REPAIRS_PER_ROUND,
    "normal_tokens": MAX_TOKENS, "repair_tokens": REPAIR_TOKENS,
    "maximum_requests": AUTHOR_ROUNDS * (1 + REPAIRS_PER_ROUND),
    "maximum_requested_completion_tokens": AUTHOR_ROUNDS * (MAX_TOKENS + REPAIRS_PER_ROUND * REPAIR_TOKENS),
    "selection": "No forfeits and at least 95% procedure completion first; then the public version of the final score. Below feasibility, prioritize fewer forfeits, then completion. Earlier exact ties survive.",
    "provider": "Capability-preflighted and pinned endpoint; ordinary capacity preferred over flex/batch, then native provider, schema output, precision, price. No silent provider fallback.",
    "independence": "Three rounds are revisions within one authored artifact, not three independent trials.",
}


SYNTAX_EXAMPLE = Constitution.model_validate({"name": "Syntax illustration", "rules": [
    {"id": "mate", "name": "Take checkmate", "choose": "first", "candidates": {"source": "checks", "where": {"concept": "gives_mate"}}},
    {"id": "grab", "name": "Take the biggest piece", "candidates": {"order": [{"concept": "capture_value", "direction": "higher"}]}},
]}).model_dump(exclude_defaults=True)


def copied_from(constitution):
    """Name of the published procedure a submission duplicates, ignoring its title."""
    body = Constitution.model_validate(constitution).model_dump(exclude={"name"})
    published = {"syntax-example": Constitution.model_validate(SYNTAX_EXAMPLE),
                 **{name: baseline(name) for name in ("first-legal", "principles", "reference")}}
    return next((name for name, policy in published.items() if policy.model_dump(exclude={"name"}) == body), None)


def response_outcome(response):
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ProviderError("Provider returned malformed completion choices")
    choice = choices[0]
    message = choice.get("message")
    if not isinstance(message, dict): raise ProviderError("Provider returned a malformed completion message")
    raw = message.get("content")
    if message.get("refusal") or choice.get("finish_reason") == "content_filter" or choice.get("native_finish_reason") == "refusal":
        return "provider_refusal", raw, str(message.get("refusal") or "Provider refused or filtered the request")[:2000]
    if choice.get("finish_reason") == "error": raise ProviderError("Provider completion ended with an error")
    if choice.get("finish_reason") == "length":
        return "output_truncated", raw, "Completion exhausted its token allowance; return a smaller complete JSON policy."
    if not isinstance(raw, str) or len(raw) > 200000:
        return "invalid_response", raw, "Model did not return a bounded text response"
    return "candidate", raw, None


def prompt(settings=DEFAULTS):
    return (
        "Write a reusable chess constitution that a casual player can learn and follow in classical chess (90 minutes plus 30 seconds per move). "
        "The player knows legal chess and studies the shared vocabulary before play. Your output is executed directly and rendered into a playing card, "
        "learning guide and exact execution specification. Return ONLY one complete JSON object conforming to the schema. No tools or generated code.\n\n"
        "Use the shared concepts to select candidates and order decisions. Prefer readable ordered priorities to arithmetic; the language deliberately has no weighted formulas. "
        "Material counting and comparisons are available. A fork/pin is a geometric pattern, not proof of a gain. 'safe' only means the moved piece cannot be captured on the next reply. "
        "Calculation can verify opponent replies. Keep branching small, compare your move / their reply / your response, and extend forcing lines selectively. "
        "The opponent minimizes YOUR leaf evaluation; its candidate ordering uses THEIR perspective. Position concepts in a candidate preference/filter describe the board AFTER that candidate. "
        "Position concepts in a rule trigger describe the CURRENT board. 'in_check' always means the side currently to move. All move sources enumerate across the whole board; there is no first-40-moves prefix.\n\n"
        "A condition contains exactly one of concept, all, any. Boolean concepts use comparison true/false with no value. Numeric concepts require at_least/at_most/equal and an integer value. "
        "Definitions create reusable boolean conditions. They cannot replace shared concept IDs. Rule triggers and calculation leaf evaluations cannot refer to move-only concepts. "
        "Preferences are lexicographic: the next preference breaks ties only. A first rule stops at its first match and must not have ordering preferences. "
        "A rank rule ranks all qualifying candidates. A calculate rule refers to a named calculation and first shortlists its root candidates using the rule's ordering. "
        "The calculation's candidates control YOUR later turns; replies control THEIR turns. Replies must use source legal with no filter before shortlisting. "
        "In check, legal evasions override candidate filtering. Omitted replies remain unknown, not refuted.\n\n"
        "Calculation completes depth two, then each depth through its declared ordinary depth, then tries an optional extension pass. "
        "Each pass compares ALL root candidates before replacing the incumbent; if interrupted, the previous completed pass survives. "
        "The position allowance covers the entire calculation, including repeated passes. The global imagination/work limits also count concept recognition. "
        "A forced win/loss overrides leaf preferences. A draw has zero leaf values and loses an otherwise exact tie to a nonterminal result. "
        "Avoid stalemate and repetition when ahead, involve the king in suitable endings, and ensure an affordable fallback. "
        "The reference bot resolves final ties by UCI order, while a human may choose any tied move.\n\n"
        f"You receive {AUTHOR_ROUNDS} revision rounds, with at most one separate format repair per round. "
        "Only public development feedback selects your final candidate; final tasks are withheld. "
        f"Selection: {AUTHOR_SPEC['selection']}\n"
        f"Score specification: {json.dumps(benchmark.SCORE_SPEC)}\n"
        f"Limits: {settings.model_dump_json()}. The playing card (not the common teaching/accounting appendices) must fit guide_words. "
        "Use at most one or two calculations unless the extra procedure earns its reading cost. Default limits are provisional classical-work allowances, not human seconds.\n\n"
        f"Shared vocabulary: {json.dumps(CATALOG)}\n\n"
        f"Syntax illustration only (deliberately weak; a copy of it or of a published baseline does not score): {json.dumps(SYNTAX_EXAMPLE)}\n\n"
        f"Public development protocol: {json.dumps(fixtures.protocol('development'))}\n\n"
        f"Schema: {json.dumps(Constitution.model_json_schema())}"
    )


def validation_error(exc):
    if hasattr(exc, "errors"):
        return [{"location": ".".join(str(x) for x in e["loc"]), "message": e["msg"]}
                for e in exc.errors(include_url=False, include_context=False, include_input=False)[:8]]
    return str(exc)[:2000]


def generate(plan, gateway, out, settings=DEFAULTS, *, progress=None):
    out = Path(out)
    base = prompt(settings)
    manifest = freeze_manifest(out, {"kind": "constitution-author-1.4", "environment": environment(),
        "plan": plan, "settings": settings.model_dump(), "author_spec": AUTHOR_SPEC,
        "prompt_sha256": digest(base), "development_sha256": fixtures.protocol("development")["sha256"]})
    session_path = out / "session.json"
    if session_path.exists():
        existing = read_sealed(session_path)
        if existing["fingerprint"] != manifest["fingerprint"]: raise ValueError("authoring session mismatch")
        if existing["status"] != "infrastructure_failure": return existing
    incumbent, best_report, incumbent_key, selected_round = None, None, None, None
    attempts, last_error, stopped = [], None, None
    previous_raw = None
    try:
        for cycle in range(1, AUTHOR_ROUNDS + 1):
            messages = [{"role": "user", "content": base}]
            if incumbent is not None:
                messages += [{"role": "assistant", "content": incumbent.model_dump_json()},
                             {"role": "user", "content": f"Revision {cycle}/{AUTHOR_ROUNDS}. Improve this incumbent using public feedback: " + json.dumps(benchmark.feedback(best_report))}]
            elif last_error is not None:
                messages += [{"role": "user", "content": f"Previous round had no executable policy. Return a smaller complete policy. Error: {last_error}"}]
            for repair in range(REPAIRS_PER_ROUND + 1):
                verify_source(manifest["environment"])
                label = f"round-{cycle:02d}-{'repair' if repair else 'draft'}"
                if progress: progress(f"{plan['model']}: {label}")
                response = gateway.request(plan, messages, out / "requests" / f"{label}.json",
                    seed=settings.seed + (cycle - 1) * 2 + repair, repair=bool(repair))
                verify_source(manifest["environment"])
                status, raw, reason = response_outcome(response)
                audit = audit_usage(response, plan["repair_tokens"] if repair else plan["max_tokens"], plan["repair_reasoning"] if repair else plan["reasoning"])
                row = {"round": cycle, "repair": bool(repair), "outcome": status, "usage": audit,
                       "response_id": response.get("id"), "raw_sha256": digest(raw), "error": reason}
                candidate = None
                if status == "candidate":
                    try:
                        parsed = extract_json(raw)
                    except (ValueError, TypeError) as exc:
                        row.update(outcome="parse_error", error=validation_error(exc))
                    else:
                        try:
                            candidate = Constitution.model_validate(parsed)
                            size = guide.complexity(candidate, settings)
                            if size["guide_words"] > settings.guide_words:
                                raise ValueError(f"playing card has {size['guide_words']} words, limit {settings.guide_words}")
                        except ValueError as exc:
                            candidate = None
                            row.update(outcome="validation_error", error=validation_error(exc))
                if candidate is not None:
                    report = benchmark.run(candidate, out / "candidates" / label, settings, split="development")
                    row.update(outcome="valid", feedback=benchmark.feedback(report),
                               policy_sha256=digest(candidate.model_dump()), report_path=str(out / "candidates" / label / "report.json"))
                    key = benchmark.selection_key(report)
                    row["selection_key"] = list(key)
                    if incumbent is None or key > incumbent_key:
                        incumbent, incumbent_key, best_report, selected_round = candidate, key, report, cycle
                    row["incumbent_round"] = selected_round
                attempts.append(row)
                if candidate is None:
                    row["repeated_invalid_output"] = raw is not None and raw == previous_raw
                write_json(out / "attempts" / f"{label}.json", seal(row))
                if row["outcome"] == "provider_refusal":
                    stopped = "provider_refusal"
                    break
                if candidate is not None: break
                last_error = row["error"]
                repeated = raw is not None and raw == previous_raw
                row["repeated_invalid_output"] = repeated
                previous_raw = raw
                if not repair:
                    messages += [{"role": "assistant", "content": raw[:50000] if isinstance(raw, str) and raw else "No usable JSON was returned."},
                                 {"role": "user", "content": "FORMAT REPAIR ONLY. Return one complete JSON policy. Fix these exact errors; simplify if needed: " + json.dumps(last_error) +
                                  (" Your last invalid output was identical to an earlier one; do not repeat it." if repeated else "")}]
            if stopped: break
        status = stopped or ("valid" if incumbent else "invalid_submission")
    except SourceDrift:
        raise
    except (ProviderError, OSError, RuntimeError, ValueError) as exc:
        status, last_error = "infrastructure_failure", str(exc)
    # Include failed/ambiguous HTTP requests, whose usage is often unknown.
    # Never turn their missing billing records into a claimed zero cost.
    request_records = [read_sealed(path) for path in sorted((out / "requests").glob("*.json"))]
    audits = [audit_usage(r.get("response") if isinstance(r.get("response"), dict) else {},
                          r["request"]["max_tokens"], r["request"].get("reasoning")) for r in request_records]
    violations = [p for a in audits for p in a["problems"]]
    result = {"status": status, "fingerprint": manifest["fingerprint"], "model": plan["model"], "version": "1.4",
              "constitution": incumbent.model_dump() if incumbent else None, "selected_round": selected_round,
              "attempts": attempts, "error": last_error if status != "valid" else None,
              "valid_drafts": sum(a["outcome"] == "valid" for a in attempts),
              "chess_revisions": max(0, sum(a["outcome"] == "valid" for a in attempts) - 1),
              "known_cost": sum(a["cost"] for a in audits if a["cost"] is not None),
              "unknown_cost_responses": sum(a["cost"] is None for a in audits),
              "request_records": len(request_records),
              "accounting": "violated" if violations else "reported_within_limits" if audits and all(a["status"] == "reported_within_limits" for a in audits) else "unverified",
              "accounting_violations": violations, "requested_tokens_ceiling": AUTHOR_SPEC["maximum_requested_completion_tokens"]}
    verify_source(manifest["environment"])
    write_json(session_path, seal(result))
    if incumbent is not None: guide.build(incumbent, out / "selected", settings)
    return read_sealed(session_path)
