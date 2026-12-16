## Scoring, know the economics

1. **Rating**: an implied Elo from game results against this opponent ladder:

{LADDER}

   The nominal Elos anchor the rating math. An empty constitution (every move
   random) rates about 400, so most of your rating is earned or lost against
   the bottom rungs: reliably beating the random and greedy opponents is worth
   far more than clever play that only a strong engine would punish.

2. **Quality score**: starts at 100, minus deductions weighted by each cause's
   share of your bot's moves: no rule applies 40, illegal move 60, move timeout
   80, crash 80. Plus 20 × the fraction of your rules discarded at build time.

3. **Composite score** (the headline number), with `skill = max(0, rating - 400)`:
   - `efficiency = skill / (words / 100)`: rating points per 100 words.
   - `composite = skill × (quality / 100) / log2(2 + words / 100)`.

   Words are counted across every definition and every rule. The divisor grows
   with length: a 1000-word constitution needs about 2.3× the skill of a
   100-word one to tie. Every marginal rule must pay rent.

4. **Word budget**: {WORD_BUDGET_CLAUSE}

5. **Effort budget**: {EFFORT_BUDGET_CLAUSE}

6. **Time budget**: your bot must also produce each move within {MOVE_TIMEOUT}
   seconds of wall clock, as interpreted Python on ordinary hardware, and
   timeouts carry the worst quality deduction.
