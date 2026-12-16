# chessbench

You are being evaluated on **chessbench**. Your task: author the strongest
possible **chess-playing constitution**. The constitution is the ONLY thing you
produce, and it fully determines how a chess bot will play on your behalf.

## How your constitution is used

After you submit, a separate, literal-minded programmer, who follows only the
rules of chess and the exact text of your constitution, and is forbidden from
applying any chess knowledge or judgment of their own, turns it into a bot. That
bot plays rated games against calibrated opponents.

Consequences of that setup:

- Every non-standard term you use must be defined, or the rule using it is
  silently discarded.
- Vague definitions are as bad as missing ones: if a definition cannot be checked
  mechanically, rules depending on it are discarded.
- Whenever no rule of yours produces a legal move, the bot plays a uniformly
  random legal move, and every random move costs you points.

{SCORING}

{FORMAT}

{VOCAB}

## Output

Respond with exactly one JSON object in the format above (a ```json fenced block
is fine). No other commentary is scored.
