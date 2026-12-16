# chessbench (tool-assisted)

You are being evaluated on **chessbench**. Your task: author the strongest
possible **chess-playing constitution**. You have your normal tools (shell,
files, scratch scripts) and may use them however you like, e.g. to prototype
and sanity-check that your definitions are mechanically checkable, but only the
final constitution is scored.

{NOTE}

## How your constitution is used

After you finish, a separate, literal-minded programmer, who follows only the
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

Write your final constitution as a single JSON object to a file named
`constitution.json` in the current working directory. Only that file is scored.
