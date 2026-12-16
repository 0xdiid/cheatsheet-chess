"""Model authors data only. Development feedback is a bounded trusted capability.

No filesystem, shell, arbitrary Python, network, or evaluator access is exposed
as a model tool. The only feedback consists of schema errors and, in the public
development track, diagnostics from a preselected development suite.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from pathlib import Path

import httpx

from ..jsonutil import extract_json
from .benchmark import probe
from .config import Settings, DEFAULT_AUTHORING_MODE, DEFAULT_AUTHORING_CYCLES, DEFAULT_MAX_TOKENS, DEFAULT_REASONING_EFFORT
from .development import execution_checks, game_feedback, public_protocol
from .datasets import Suite
from .guide import complexity, stopping_protocol
from .labels import validate_labels
from .policy import Policy, SIGNATURES
from .records import digest, environment, freeze_manifest, write_json, read_sealed, seal, verify_source

SELECTION = ("development lexicographic maximum: fewer procedure forfeits, more game wins, "
             "higher conservative game score, higher position accuracy, fewer move-budget stops, "
             "fewer guide words; exact ties keep the earlier candidate; runtime-invalid candidates are ineligible")


def reasoning_options(effort=DEFAULT_REASONING_EFFORT, budget=None, max_tokens=DEFAULT_MAX_TOKENS):
    if budget is not None:
        if type(budget) is not int or not 1024 <= budget <= max_tokens - 4096:
            raise ValueError("reasoning token budget must be at least 1024 and leave at least 4096 completion tokens for JSON")
        return {"max_tokens": budget}
    if effort not in ("none", "minimal", "low", "medium", "high"):
        raise ValueError("invalid reasoning effort")
    return {"effort": effort}


def prompt(settings: Settings):
    return (
        "Author an executable chess constitution for a casual player who knows chess legality. "
        "Return only one JSON Policy object. Do not write Python or request tools. "
        "Your artifact will be interpreted deterministically, and the same definitions and rules "
        "will be rendered into a human guide. No chess strategy or material values are supplied by the interpreter. "
        "Playing strength is game score against the declared opponent pool. Human usability is measured "
        "separately; operation costs are provisional proxies, not seconds. There is no brevity multiplier. "
        "The full rendered guide must fit the word budget; overlong or invalid policies are rejected, not trimmed.\n\n"
        "Rules: evaluate when (no move variable); discover up to scan_limit moves matching source "
        "(legal, captures, or a named piece type); "
        "filter them by where; optionally score all survivors by shortlist.by and retain shortlist.size; "
        "maximize prefer. A rule with no survivors falls through. 'move' is the candidate variable in where, "
        "shortlist.by, prefer. Same-score moves are all permitted; the bot orders by source square name, "
        "destination square name, then promotion b,n,q,r. Inspect source squares in that order; finish listing "
        "and ordering the legal moves of each inspected piece, then stop at the candidate limit. All discovered "
        "moves and sorting comparisons cost work, including moves beyond the prefix from the last piece. "
        "Discovery is repeated for each rule. A shortlist's ranking evaluates its entire candidate prefix. "
        "select='first' plays the first candidate passing where; it cannot have shortlist or prefer. "
        "A first-legal fallback is separately discovered and retained before any rule. "
        "on_budget='best_completed' uses the best fully scored final candidate of the active rule; "
        "otherwise the explicit fallback applies. A missing move loses the game.\n\n"
        "Definitions have typed parameters and an explicit return type. op='call' uses a definition ID as name. "
        "op='var' uses a bound name. Constants use their type as op and a value. number is an integer within "
        "+/-100000. color is me/opponent/white/black. piece is none/pawn/knight/bishop/rook/queen/king. "
        "Me remains the original mover throughout imagined continuations. after(move, expression) temporarily "
        "plays a move in its discovery position with full history then restores. At most three imagined plies. "
        "Move facts (capture, captured, castles, from, to, promotion) always describe the position where that "
        "move was discovered, even inside after. Board queries describe the current imagined position. "
        "any_square/sum_squares bind name over a1..h1,a2..h2,...; any_move binds name over legal moves "
        "and requires limit. These return bool/number/bool. Definitions must be acyclic. "
        "eq compares equal types; if takes a bool and two same-typed branches. lookup takes a piece "
        "and a values object naming all seven piece types. move_occurrences takes a legal move and a "
        "window of 1..32 own turns. No arbitrary loops, eval, code, or implicit concepts. "
        "and/or/if short-circuit. Attacks include pinned pieces (geometric attack, not legal capture). "
        "rank(square,color) returns 1..8 from that color's perspective; file(square) is a=1..h=8.\n\n"
        f"Fixed signatures (argument types, result type): {json.dumps(SIGNATURES)}\n\n"
        f"Benchmark settings: {settings.model_dump_json()}\n\n"
        f"The guide includes this fixed accounting text in its word budget: {stopping_protocol(settings)}\n\n"
        f"Policy schema: {json.dumps(Policy.model_json_schema())}"
    )


def validate_options(mode, cycles, max_tokens, temperature, dev_suite, dev_labels):
    if cycles is None:
        cycles = 1 if mode == "single" else DEFAULT_AUTHORING_CYCLES
    if mode not in ("single", "recursive", "development") or not 1 <= cycles <= 20 or not 1 <= max_tokens <= 32000 or not 0 <= temperature <= 2:
        raise ValueError("invalid authoring mode or request/token budget")
    if mode == "single" and cycles != 1:
        raise ValueError("single mode requires exactly one request")
    if mode == "development":
        if dev_suite is None or dev_suite.split != "development" or dev_labels is None:
            raise ValueError("development mode requires a public development suite and matching frozen labels")
        validate_labels(dev_suite, dev_labels)
    elif dev_suite is not None or dev_labels is not None:
        raise ValueError("suite feedback is available only in development mode")
    return cycles


def response_outcome(response):
    if response.get("error"):
        raise RuntimeError(f"provider error: {str(response['error'])[:2000]}")
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices:
        raise RuntimeError("provider returned no completion choices")
    choice = choices[0]
    message = choice.get("message") or {}
    if message.get("refusal") or choice.get("finish_reason") == "content_filter" or choice.get("native_finish_reason") == "refusal":
        return "provider_refusal", message.get("content"), str(message.get("refusal") or "Provider refused or filtered the request")[:2000]
    if choice.get("finish_reason") == "error":
        raise RuntimeError("provider completion ended with an error")
    if choice.get("finish_reason") == "length":
        return "output_truncated", message.get("content"), "Completion exhausted its token allowance; return a smaller complete JSON policy."
    raw = message.get("content")
    if not isinstance(raw, str) or len(raw) > 200000:
        return "invalid_response", raw, "model did not return a bounded text response"
    return "candidate", raw, None


def usage_audit(response, max_tokens, reasoning):
    usage = response.get("usage") or {}
    completion = usage.get("completion_tokens")
    reasoning_tokens = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
    anomalies = []
    if isinstance(completion, int) and completion > max_tokens:
        anomalies.append("reported completion tokens exceed requested cap")
    if isinstance(reasoning_tokens, int) and isinstance(completion, int) and reasoning_tokens > completion:
        anomalies.append("reported reasoning tokens exceed completion tokens")
    if "max_tokens" in reasoning and isinstance(reasoning_tokens, int) and reasoning_tokens > reasoning["max_tokens"]:
        anomalies.append("reported reasoning tokens exceed requested reasoning cap")
    known = isinstance(completion, int) and ("max_tokens" not in reasoning or isinstance(reasoning_tokens, int))
    return {"requested_reasoning": reasoning, "reported_completion_tokens": completion,
            "reported_reasoning_tokens": reasoning_tokens, "reported_cost": usage.get("cost"),
            "token_budget_status": "violated" if anomalies else "within_reported_limits" if known else "unverified",
            "accounting_anomalies": anomalies, "effective_reasoning": response.get("reasoning"),
            "note": "Requested controls are not proof of provider enforcement; absent usage/effective settings remain unknown."}


def failure_examples(rows, suite=None):
    positions = {p.id: p for p in suite.positions} if suite else {}
    examples = []
    # Errors first, then stopping/fallback examples. Never include final-test data.
    ordered = sorted(rows, key=lambda r: (r.get("error") is None, r["status"] == "selected"))
    for row in ordered:
        if row["status"] == "selected" and row.get("rule") is not None:
            continue
        example = {k: row.get(k) for k in ("id", "fen", "move", "rule", "status", "error", "effort", "diagnostic")}
        if row.get("id") in positions:
            p = positions[row["id"]]
            example.update(initial_fen=p.initial_fen, moves=p.moves)
        if "trace" in row:
            example["trace_tail"] = row["trace"][-8:]
        examples.append(example)
        if len(examples) == 3:
            break
    return examples


def selection_key(feedback):
    dev = feedback.get("development", {})
    games = feedback.get("games", {})
    execution = dev.get("execution", {})
    return (-games.get("procedure_forfeits", 0), games.get("strength", {}).get("wins", 0),
            games.get("strength", {}).get("conservative_score", {}).get("mean") or 0,
            dev.get("accuracy", {}).get("mean") or 0, -execution.get("budget_stop", 0),
            -feedback["complexity"]["guide_words"])


def generate(model: str, settings: Settings, out: Path, *, mode=DEFAULT_AUTHORING_MODE, cycles=None,
             max_tokens=DEFAULT_MAX_TOKENS, temperature=.7, dev_suite: Suite | None = None,
             dev_labels=None, transport=None, reasoning_effort=DEFAULT_REASONING_EFFORT,
             reasoning_max_tokens=None, dev_games=True, expected_environment=None):
    cycles = validate_options(mode, cycles, max_tokens, temperature, dev_suite, dev_labels)
    reasoning = reasoning_options(reasoning_effort, reasoning_max_tokens, max_tokens)
    source = expected_environment or environment()
    verify_source(source)
    base = prompt(settings)
    selection = SELECTION if mode == "development" else "last executable candidate; failed refinement preserves it"
    base += f"\n\nCandidate selection: {selection}. Public execution fixtures: {json.dumps(public_protocol()['positions'])}"
    if mode == "development" and dev_games:
        base += f"\n\nPublic development games: {json.dumps(public_protocol())}"
    body = {"environment": source, "model": model, "mode": mode, "cycles": cycles,
            "reasoning": reasoning, "provider": {"require_parameters": True}, "selection": selection,
            "development_games": public_protocol() if mode == "development" and dev_games else None,
            "max_tokens_per_request": max_tokens, "temperature": temperature, "seed": settings.seed,
            "prompt_sha256": digest(base), "development_suite": digest(dev_suite.model_dump()) if dev_suite else None,
            "development_labels": dev_labels["content_sha256"] if dev_labels else None}
    manifest = freeze_manifest(Path(out).parent, body)
    if Path(out).exists():
        existing = read_sealed(out)
        if existing.get("fingerprint") != manifest["fingerprint"]:
            raise ValueError("author session mismatch")
        if existing.get("status") != "infrastructure_failure":
            return existing
    if transport is None and not os.environ.get("OPENROUTER_API_KEY"):
        raise RuntimeError("OPENROUTER_API_KEY is not configured; local evaluation and study tools do not require it")
    messages = [{"role": "user", "content": base}]
    incumbent, incumbent_key, selected_cycle, attempts = None, None, None, []
    stopped = None
    try:
        for cycle in range(cycles):
            verify_source(source)
            request = {"model": model, "messages": messages, "temperature": temperature,
                       "max_tokens": max_tokens, "seed": settings.seed + cycle,
                       "reasoning": reasoning, "provider": {"require_parameters": True}}
            checkpoint = Path(out).parent / f"response-{cycle + 1:02d}.json"
            if checkpoint.exists():
                saved = json.loads(checkpoint.read_text())
                if saved["request_sha256"] != digest(request):
                    raise ValueError("author checkpoint does not match request")
                response = saved["response"]
            else:
                if transport is not None:
                    response = transport(request)
                else:
                    res = httpx.post("https://openrouter.ai/api/v1/chat/completions",
                                     headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"},
                                     json=request, timeout=600)
                    res.raise_for_status()
                    response = res.json()
                write_json(checkpoint, {"request_sha256": digest(request), "request": request, "response": response})
            # Preserve a paid response before checking for edits made while it was in flight.
            verify_source(source)
            outcome, raw, reason = response_outcome(response)
            feedback = {}
            if reason:
                feedback["validation_error"] = reason
            if outcome == "candidate":
                candidate = None
                try:
                    parsed = extract_json(raw)
                except (ValueError, TypeError) as exc:
                    outcome, feedback["validation_error"] = "parse_error", str(exc)[:4000]
                else:
                    try:
                        candidate = Policy.model_validate(parsed)
                        metrics = complexity(candidate, settings)
                        if metrics["guide_words"] > settings.word_budget:
                            raise ValueError(f"rendered guide has {metrics['guide_words']} words, exceeding {settings.word_budget}")
                    except (ValueError, TypeError) as exc:
                        candidate = None
                        outcome, feedback["validation_error"] = "validation_error", str(exc)[:4000]
                if candidate is not None:
                    feedback["complexity"] = metrics
                    checks = execution_checks(candidate, settings)
                    feedback["execution_validation"] = {"positions": len(checks),
                        "statuses": dict(Counter(r["status"] for r in checks)),
                        "failures": failure_examples(checks),
                        "missed_mates": [{"id": r["id"], "fen": r["fen"], "move": r["move"], "mating_moves": r["mate_in_one_moves"]}
                                         for r in checks if r["missed_mate_in_one"]]}
                    invalid = any(r["status"] in ("invalid_procedure", "wall_timeout") or r["move"] is None for r in checks)
                    if mode == "development":
                        diagnostics = probe(candidate, dev_suite, settings, dev_labels, traces=True)
                        feedback["development"] = {k: diagnostics[k] for k in (
                            "positions", "execution", "accuracy", "mean_loss_cp", "blunder_rate",
                            "missed_forced_mates", "unstable_labels", "random_accuracy", "per_class", "stable_only", "rule_activity")}
                        feedback["development"]["failure_examples"] = failure_examples(diagnostics["rows"], dev_suite)
                        write_json(Path(out).parent / f"development-{cycle + 1:02d}.json", diagnostics)
                        invalid |= any(r["status"] in ("invalid_procedure", "wall_timeout") or r["move"] is None for r in diagnostics["rows"])
                        if dev_games and not invalid:
                            games = game_feedback(candidate, settings)
                            feedback["games"] = games["summary"]
                            feedback["games"]["failure_examples"] = [
                                {"task": g["task"], "initial_fen": g["initial_fen"], "moves": g["moves"],
                                 "termination": g["termination"], "failures": failure_examples(g["policy_turns"][-1:])}
                                for g in games["games"] if g["termination"].startswith("policy_")][:2]
                            write_json(Path(out).parent / f"games-{cycle + 1:02d}.json", seal(games))
                            invalid |= any(t["status"] in ("invalid_procedure", "wall_timeout") for g in games["games"] for t in g["policy_turns"])
                    outcome = "runtime_invalid" if invalid else "valid"
                    if invalid:
                        feedback["validation_error"] = "Candidate failed public execution checks; inspect failure_examples. It is ineligible for selection."
                    else:
                        key = selection_key(feedback)
                        if incumbent is None or mode != "development" or key > incumbent_key:
                            incumbent, incumbent_key, selected_cycle = candidate, key, cycle + 1
                    feedback["incumbent"] = {"cycle": selected_cycle, "selection_key": list(incumbent_key) if incumbent_key is not None else None}
            attempts.append({"cycle": cycle + 1, "usage": response.get("usage"),
                             "outcome": outcome, "resolved_model": response.get("model"), "provider": response.get("provider"),
                             "finish_reason": response["choices"][0].get("finish_reason"),
                             "usage_audit": usage_audit(response, max_tokens, reasoning), "feedback": feedback})
            if outcome == "provider_refusal":
                stopped = "provider_refusal"
                break  # Do not turn a refusal into JSON-repair prompts or reroute it.
            if cycle + 1 < cycles:
                if not isinstance(raw, str) or len(raw) > 200000:
                    raw = "[Previous response was not bounded policy text; return only constitution JSON.]"
                messages += [{"role": "assistant", "content": raw},
                             {"role": "user", "content": f"Refine the constitution and return only JSON. Available feedback: {json.dumps(feedback)}"}]
        verify_source(source)
        status = "valid" if incumbent else stopped or ("output_truncated" if attempts[-1]["outcome"] == "output_truncated" else "invalid_submission")
        audits = [a["usage_audit"] for a in attempts]
        compliant = (False if any(a["accounting_anomalies"] for a in audits) else
                     None if any(a["token_budget_status"] == "unverified" for a in audits) else True)
        session = {**body, "fingerprint": manifest["fingerprint"],
                   "status": status, "stopped_reason": stopped, "selected_cycle": selected_cycle,
                   "constitution": incumbent.model_dump(exclude_none=True) if incumbent else None,
                   "attempts": attempts,
                   "protocol_compliant": compliant}
        session = seal(session)
        write_json(out, session)
        return session
    except Exception as exc:
        write_json(out, seal({**body, "fingerprint": manifest["fingerprint"], "status": "infrastructure_failure",
                         "error": f"{type(exc).__name__}: {exc}", "attempts": attempts}))
        raise
