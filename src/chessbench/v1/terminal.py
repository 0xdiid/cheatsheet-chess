"""Plain terminal summaries; complete records remain JSON artifacts."""

import textwrap


def cell(value):
    if value is None:
        return "-"
    # Model names and recorded errors are external text, not terminal controls.
    return " ".join("".join(c if c.isprintable() else " " for c in str(value)).split())


def number(value):
    return "-" if value is None else f"{value:,.0f}"


def percent(value):
    return "-" if value is None else f"{value:.1%}"


def confidence(value):
    bounds = (value or {}).get("ci95")
    return "-" if bounds is None else f"{percent(bounds[0])} to {percent(bounds[1])}"


def table(headers, rows):
    rows = [[cell(v) for v in row] for row in rows]
    if not rows:
        return "No results."
    widths = [min(42, max(len(h), *(len(row[i]) for row in rows))) for i, h in enumerate(headers)]
    lines = ["  ".join(h.ljust(w) for h, w in zip(headers, widths)).rstrip(),
             "  ".join("-" * w for w in widths)]
    for row in rows:
        wrapped = [textwrap.wrap(v, width=w, break_on_hyphens=False) or [""] for v, w in zip(row, widths)]
        for line in range(max(map(len, wrapped))):
            lines.append("  ".join((v[line] if line < len(v) else "").ljust(w)
                                    for v, w in zip(wrapped, widths)).rstrip())
    return "\n".join(lines)


def comparison(data):
    protocol = data.get("protocol", {})
    lines = [f"Model comparison — {cell(protocol.get('purpose', 'recorded results'))}"]
    if protocol:
        lines += [f"{cell(protocol.get('mode'))} | rounds/trial: {number(protocol.get('cycles'))} | "
                  f"tokens/round: {number(protocol.get('max_tokens_per_request'))} | "
                  f"trials/model: {number(protocol.get('trials_per_model'))}"]
    rows = []
    for model, result in data.get("models", {}).items():
        errors = result.get("infrastructure_failures", 0)
        refusals = result.get("provider_refusals", 0)
        status = ("Refused" if refusals else "Accounting issue" if result.get("accounting_anomalies") else
                  "Incomplete" if errors else "Usage unverified" if result.get("accounting_unverified") else
                  "Eligible" if result.get("publication_eligible") else "Preview")
        rows.append([model, percent(result.get("score_including_invalid")), confidence(result.get("score_interval")),
                     f"{result.get('complete', 0)}/{result.get('requested', 0)}", result.get("invalid", 0), refusals, errors, status])
    lines += ["", table(["Model", "Score", "95% CI", "Complete", "Invalid", "Refused", "Errors", "Status"], rows), "",
              "Win = 1, draw = 0.5, invalid/truncated submission = 0. Refusals have no chess score.",
              "Eligible means the publication protocol was met; human usability is a separate measurement."]
    if any(r.get("infrastructure_failures", 0) for r in data.get("models", {}).values()):
        lines += ["Scores with infrastructure errors are partial; those comparisons are incomplete."]
    if any(r.get("provider_refusals", 0) for r in data.get("models", {}).values()):
        lines += ["Scores exclude refused trials and are partial when other trials completed."]
    for attempt in data.get("attempts", []):
        if attempt.get("status") != "complete":
            lines += [f"  {cell(attempt.get('model'))}, trial {cell(attempt.get('trial'))}: "
                      f"{cell(attempt.get('status'))} — {cell(attempt.get('path'))}"]
    return "\n".join(lines)


def leaderboard(data):
    lines = ["Chessbench leaderboard"]
    for summary in data.get("author_comparisons", []):
        lines += ["", comparison(summary), f"Report: {cell(summary.get('path'))}"]
    for group in data.get("groups", []):
        lines += ["", f"Compatible group {cell(group.get('comparison_group', ''))[:12]}"]
        rows = []
        for row in group.get("rows", []):
            status = "Local" if row.get("mode") == "local" else "Eligible" if row.get("publication_eligible") else "Preview"
            if row.get("unresolved_failures"):
                status = "Incomplete"
            human = "Pilot observed" if row.get("human_studies") else "Not measured"
            rows.append([row.get("model"), row.get("trials"), percent(row.get("score", {}).get("mean")),
                         confidence(row.get("score")), number(row.get("guide_words")),
                         number(row.get("effort_p95")), human, status])
        lines += [table(["Model / constitution", "Trials", "Score", "95% CI", "Words", "Work p95", "Human usability", "Status"], rows)]
    if not data.get("groups") and not data.get("author_comparisons"):
        lines += ["", "No completed v1 comparisons or policy runs found."]
    if data.get("failed_trials"):
        lines += ["", "Recorded failures:"]
        for failure in data["failed_trials"]:
            lines += [f"  {cell(failure.get('status'))}: {cell(failure.get('path'))}"]
            if failure.get("error") or failure.get("reason"):
                lines += [f"    {cell(failure.get('error') or failure.get('reason'))}"]
    lines += ["", "Compare scores only within compatible groups. Work units are provisional, not human time.",
              "'-' means unavailable; an absent confidence interval does not imply zero uncertainty."]
    return "\n".join(lines)


def score(data):
    lines = ["Policy evaluation", ""]
    rows = []
    for i, trial in enumerate(data.get("trials", []), 1):
        strength, execution = trial["strength"], trial["execution"]
        rows.append([i, percent(strength["conservative_score"]["mean"]),
                     confidence(strength["conservative_score"]), strength["wins"], strength["draws"],
                     strength["losses"], strength["truncated"], number(execution.get("effort_p95"))])
    lines += [table(["Trial", "Score (lower)", "95% CI", "Wins", "Draws", "Losses", "Unfinished", "Work p95"], rows)]
    for i, trial in enumerate(data.get("trials", []), 1):
        strength = trial["strength"]
        lines += ["", f"Trial {i}: {cell(trial.get('path'))}"]
        opponents = strength.get("per_opponent", {})
        if opponents:
            lines += [table(["Opponent", "Games", "Completed score", "Unfinished"], [
                [name, r["games"], percent(r.get("score", {}).get("mean")), r["truncated"]]
                for name, r in opponents.items()])]
        if strength["truncated"]:
            lines += [f"Score bounds with unfinished games: {percent(strength['conservative_score']['mean'])} "
                      f"to {percent(strength['optimistic_score']['mean'])}."]
        statuses = trial["execution"].get("statuses", {})
        lines += ["Decisions: " + ", ".join(f"{cell(k)} {number(v)}" for k, v in statuses.items())]
        activity = trial["execution"]
        if "fallback_turns" in activity:
            lines += [f"Fallback turns: {activity['fallback_turns']}; never-selected rules: {', '.join(activity['never_selected']) or 'none'}."]
    lines += ["", "Lower score counts unfinished games as losses; they are never counted as draws.",
              "Human usability: not measured. Work units are provisional."]
    return "\n".join(lines)


def probe(data):
    lines = ["Position diagnostics", f"{number(data.get('positions'))} positions | "
             f"{cell(data.get('split'))} | {cell(data.get('source_kind'))} data", ""]
    if "accuracy" in data:
        lines += [table(["Metric", "Value"], [
            ["Acceptable moves", percent(data["accuracy"].get("mean"))],
            ["95% confidence interval", confidence(data["accuracy"])],
            ["Uniform-random baseline", percent(data.get("random_accuracy"))],
            ["Blunder rate", percent(data.get("blunder_rate"))],
            ["Mean capped loss (cp)", number(data.get("mean_loss_cp"))],
            ["Missed forced mates", data.get("missed_forced_mates")],
            ["Unstable chosen-move labels", data.get("unstable_labels")]]), ""]
    else:
        lines += ["Accuracy not measured: no frozen labels supplied.", ""]
    lines += [table(["Decision status", "Positions"], list(data.get("execution", {}).items())), "",
              "Position accuracy is a diagnostic, not game win rate or human usability."]
    if "rule_activity" in data:
        activity = data["rule_activity"]
        lines += [f"Fallback turns: {activity['fallback_turns']}; never-selected rules: {', '.join(activity['never_selected']) or 'none'}."]
    return "\n".join(lines)


def validate(data):
    return "\n".join([f"Valid constitution: {cell(data.get('name'))}", "", table(["Metric", "Count"], [
        ["Guide words", data["guide_words"]], ["Definitions", data["definitions"]], ["Rules", data["rules"]],
        ["Expressions", data["expression_nodes"]], ["Concept references", data["concept_references"]],
        ["Bounded loops", data["bounded_loops"]]]), "", "Human usability: not measured."])


def trace(data):
    effort = data.get("effort", {})
    lines = ["Decision trace", "", table(["Field", "Value"], [
        ["Move", data.get("move")], ["Status", data.get("status")], ["Rule", data.get("rule")],
        ["Permitted moves", ", ".join(data.get("permitted_moves", [])) or "none"],
        ["Work spent / limit", f"{number(effort.get('spent'))} / {number(effort.get('limit'))}"],
        ["Peak memory", effort.get("peak_memory")], ["Imagined depth", effort.get("max_imagined_depth")],
        ["Stop reason", effort.get("stop_reason")]])]
    if data.get("error"):
        lines += [f"Error: {cell(data['error'])}"]
    candidates = [e for e in data.get("trace", []) if e.get("event") == "candidate"]
    if candidates:
        lines += ["", "Fully scored candidates", table(["Rule", "Move", "Preference"], [
            [e.get("rule"), e.get("move"), e.get("score")] for e in candidates])]
    if effort.get("operations"):
        lines += ["", table(["Operation", "Count"], list(effort["operations"].items()))]
    lines += ["", "Use --out to save the full JSON trace, including guards and rejected candidates."]
    return "\n".join(lines)


def render(kind, data):
    return {"compare": comparison, "leaderboard": leaderboard, "score": score,
            "probe": probe, "validate": validate, "trace": trace}[kind](data)
