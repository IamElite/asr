---
name: arena
description: "Use when an answer disappoints: agents duel, one wins."
---

# The Arena

N sub-agents, the same task word for word, one strategy card each. They pair off, attack each
other's solution, defend and rewrite their own, a judge scores both against a written rubric and
the loser is out. Last one standing is the answer you get back.

`bracket.py` is the state machine. It deals the cards, writes every sub-agent brief, does the
arithmetic on the verdicts, and never calls a model itself. You, the orchestrator, only run the
loop and spawn the sub-agents it names.

## When to use

- The user rejects an answer, or says "make them compete", "100 agents", "best possible".
- High-stakes writing, architecture, diagnosis, or a decision where one pass is not trustworthy.
- NOT for lookups, a single file edit, or anything a first answer already nails. It multiplies cost.

## The loop

```bash
B=<skill-dir>/bracket.py
python3 $B plan --agents 16                  # rounds, calls, waves. Writes nothing
python3 $B init --agents 16 --seed 7 --task "..." --dir .arena   # or --task-file
```

Then, until `next` says done:

1. `python3 $B next` prints `{phase, stage, todo, jobs:[{match, role, agent, card, prompt, out}]}`.
   `jobs` is the batch to spawn. **`prompt` is the whole brief** - task, card, the files to read,
   the exact file to write. Never retype the brief into a sub-agent goal; hand it the path.
2. Spawn that batch in one `delegate_task` call (at most ~10 children per call; several calls per
   stage are normal). One child per job. On Hermes that is `delegate_task`; on another harness use
   whatever spawns a sub-agent, and hand it the same prompt path:
   - goal: `Read <prompt> and follow it exactly. It names the output file you must write. Do nothing else.`
   - context: the absolute prompt path, the absolute out path, the role, the card name.
     Keep context tiny: the brief carries everything, and child context overflows kill runs.
3. Call `next` again. It moves to the next stage by itself: spawn -> attack -> defend -> judge.
   A judge job only appears once both revised solutions exist, so judges are never in the same
   batch as the duelists they score.
4. When `next` prints `{"action": "python3 bracket.py collect"}`, all verdicts are in: run it.
   Then `advance` eliminates losers, pairs survivors and writes the next round's briefs.
5. Repeat. When the phase is `done`, run `python3 $B winner` for the surviving answer, its card and
   the matches it survived.

A crash costs one child, not the run: state and every answer live in the state dir, and `next`
resumes from the files.

## The five roles per match

| role | reads | writes |
| --- | --- | --- |
| spawn | task, card | `solutions/aNNN.md` - the first full answer |
| attack | opponent's solution | `rN/mMM/{a,b}.attack.md` - up to 7 attacks, FATAL / MAJOR / MINOR |
| defend | own solution + the attacks against it | `rN/mMM/{a,b}.md` - the complete revised answer |
| judge | both revised solutions, both attack files, `rubric.md` | `rN/mMM/verdict.md` |

The judge writes three machine-read lines and `bracket.py` decides the match, not the judge:

```
TOTAL: a=87 b=71
FATAL: none
STANDING: a=0 b=1
```

One fatal side loses regardless of totals. Otherwise the higher weighted total wins. Ties go to
fewer attacks still standing, then higher correctness. `bracket.py record <match> <agent>` overrides
one match by hand when a judge gets it wrong, and the reason is kept in the state file.

## Cost

calls = N + 5 x (number of matches). A match is attack A, attack B, defend A, defend B, judge.

| N | rounds | calls | waves of 10 |
| --- | --- | --- | --- |
| 100 | 7 | 595 | 60 |
| 64 | 6 | 379 | 38 |
| 32 | 5 | 187 | 19 |
| 16 | 4 | 91 | 10 |
| 8, `--quick` | 3 | 43 | 5 |

Measured on `auto/best-fast`: 20-210s per child. 8 agents is ~30-45 min; 16 is 1-1.5 h; 100 is a
day. Say the estimate out loud before starting anything above 8, and print `plan --agents N` numbers
so the user sees the bill.

## Pitfalls

- Do not run two stages in one turn: the session can compact mid-run, and `next` is the recovery point.
- Never hand-edit `state.json`; use `record` for a verdict you disagree with.
- A child that dies with `context_overflow` or "I could not" must be respawned alone with a
  one-sentence goal. Never let `collect` run on a missing file.
- Children cannot spawn children and cannot ask questions. Every brief must be self-contained;
  that is why the task text lives in `.arena/task.md` and the briefs inline it.
- The state dir is scratch. Keep it out of the user's repo (`--dir` anywhere else) and never let the
  skill write to their source tree.
- The skill does not fix a vague task: 16 flavours of vague is what you get.

## Files

```
SKILL.md          this file
bracket.py        the tournament state machine, standard library only
strategies.json   15 reasoning modes x 12 workflows x 12 strategies = 2,160 cards. Edit freely
rubric.md         the five criteria every judge scores on
```

The idea and the repo shape come from Jake Schincariol's arena-skill
(https://github.com/Jakeschincariol/arena-skill, MIT). This engine, deck and tests are a rebuild for
wave-based harnesses.

No filesystem (web chat, Arena.ai agent mode, a phone): use `prompt/arena-solo.md` instead. Same
tournament, one reply, one model playing every role.
