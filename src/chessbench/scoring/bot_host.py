"""Line-protocol host for a generated bot. Copied into the bot workspace by the
referee and run as a subprocess: FEN in, UCI move (or NONE / ERROR ...) out.

With CHESSBENCH_EFFORT_BUDGET set, the bot is metered and capped at that many
steps of by-hand work per move (see chessbench.scoring.effort). Also accepts
CHESSBENCH_EVAL_BUDGET, the older cap counting visited positions only.

This file is owned by chessbench, any bot-workspace copy is overwritten.
"""

import json
import os
import sys

sys.path.insert(0, ".")


def _install_budget():
    """Meter the bot before it is imported, so its clock is already virtual."""
    effort = os.environ.get("CHESSBENCH_EFFORT_BUDGET", "").strip()
    positions = os.environ.get("CHESSBENCH_EVAL_BUDGET", "").strip()
    raw = effort or positions
    if not raw:
        return None
    try:
        budget = int(raw)
    except ValueError:
        sys.stderr.write(f"bad budget {raw!r}, ignoring\n")
        return None
    if budget <= 0:
        return None
    try:
        src = os.environ.get("CHESSBENCH_SRC", "")
        if src:
            sys.path.insert(0, src)
        from chessbench.scoring.effort import EffortMeter, PositionMeter

        meter = EffortMeter(budget) if effort else PositionMeter(budget)
        meter.install()
        return meter
    except Exception as e:
        sys.stderr.write(f"budget not installed: {e!r}\n")
        return None


_meter = _install_budget()

try:
    from chessbench.scoring.effort import EffortExhausted as _Exhausted
except Exception:  # unmetered runs never raise it
    class _Exhausted(Exception):
        pass

try:
    import bot as _bot_module
    from bot import choose_move  # noqa: F401
except Exception as e:  # import failure is fatal; referee sees process death
    sys.stderr.write(f"bot import failed: {e!r}\n")
    sys.exit(3)


def main() -> None:
    for line in sys.stdin:
        fen = line.strip()
        if not fen:
            continue
        if fen == "QUIT":
            break
        if fen == "EFFORT":  # referee asks for the meter reading at game end
            print("EFFORT " + json.dumps(_meter.report() if _meter else {}))
            sys.stdout.flush()
            continue
        if _meter is not None:
            _meter.reset()
        try:
            context = json.loads(fen) if fen.startswith("{") else {"fen": fen, "initial_fen": fen, "moves": [], "game_id": None}
            if hasattr(_bot_module, "choose_move_with_context"):
                move = _bot_module.choose_move_with_context(context)
            else:
                move = choose_move(context["fen"])
        except _Exhausted:
            print("BUDGET")
            sys.stdout.flush()
            continue
        except Exception as e:
            print("ERROR " + repr(e)[:200].replace("\n", " "))
            sys.stdout.flush()
            continue
        print(move if move else "NONE")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
