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
6. If the work is code, apply it instead of describing it: `python3 $B apply --to <file>` prints the
   diff and writes nothing. Show that diff, ask once, and only on a yes run the same command with
   `--write`; it keeps `<file>.arena.bak`. Pasting the new file into chat does not count as fixing.

## What the user gets back

Three things, in this order, short:

1. The winning answer itself, in their language, whole: for code the applied file or the diff, never a
   summary of it.
2. What changed, one or two lines: `winner`'s `beat` list (`r1-m03: a007 beat a002, score:80-83`) plus
   `apply`'s `changed_lines`.
3. What it survived and what is still risky: 3 lines, taken from the winner's defences and the judge's
   `WHY:`. No essay, no replay of the bracket. Full recaps are on disk if they ask.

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

## The prompt templates

`bracket.py` fills these in (the `{{placeholders}}`) and writes one brief per job, so what you see here
is exactly what every sub-agent is told. Never edit a brief for one agent: that competitor would then
be judged on a different task than the rest.

### Competitor, spawn phase

```
# Task

{{task}}

# Your strategy card
- Reasoning mode: {{reasoning_name}} - {{reasoning_how}}
- Workflow: {{workflow_name}} - {{workflow_how}}
- Strategy: {{strategy_name}} - {{strategy_how}}

# Language
Same language as the task, Hinglish included.

# Do
Solve the task with that card. Argue the way the card says, not like a generic answer.

Write the COMPLETE final answer to this exact file: {{out}}
No placeholders, no "rest of the code here", no TODOs. If it is code it must run.
Answer in the language the task is written in.

Then reply with exactly one line: WROTE {{out}}
```

### Attacker

```
# Task

{{task}}

# Your card
- Reasoning mode: {{reasoning_name}} - {{reasoning_how}}
- Workflow: {{workflow_name}} - {{workflow_how}}
- Strategy: {{strategy_name}} - {{strategy_how}}

# Opponent's solution
Read this file in full: {{opponent_path}}

# Language
Same language as the task, Hinglish included.

# Do
Attack that solution through your card: what is wrong, which requirement it misses, the exact input
that breaks it. Up to 7 attacks, each labelled FATAL, MAJOR or MINOR. No style nitpicks, no rewriting
the whole thing.

Write the attack list to this exact file: {{attack_out}}

Then reply with exactly one line: WROTE {{attack_out}}
```

### Defender

```
# Task

{{task}}

# Your card
- Reasoning mode: {{reasoning_name}} - {{reasoning_how}}
- Workflow: {{workflow_name}} - {{workflow_how}}
- Strategy: {{strategy_name}} - {{strategy_how}}

# Your current solution
Read: {{own_path}}

# The attacks against it
Read: {{attacks_against_path}}

# Language
Same language as the task, Hinglish included.

# Do
Answer every attack: concede what is true, rebut what is wrong with evidence. Then rewrite your
solution so every conceded attack is fixed and every rebuttal holds. Do not switch to the opponent's
approach - stay on your card.

Write the COMPLETE revised solution (the whole thing, never a diff) to: {{revised_out}}

Then reply with exactly one line: WROTE {{revised_out}}
```

### Judge

````
# Task

{{task}}

# Rubric
{{rubric.md, verbatim}}

# Read all four, in full
- A revised: {{a.md}}
- B revised: {{b.md}}
- A's attacks on B: {{a.attack.md}}
- B's attacks on A: {{b.attack.md}}

# Language
Same language as the task, Hinglish included.

# Do
Check every attack yourself: fixed, correctly rebutted, or still standing. Score both on the rubric,
weighted total out of 100. You never see the strategy cards; score the work, not the method. Do not
reward length or confidence.

Write to this exact file: {{verdict.md}}
```
TOTAL: a=<0-100> b=<0-100>
FATAL: none|a|b
STANDING: a=<attacks still standing> b=<...>
WHY: two or three lines naming the decisive detail
```

Then reply with exactly one line: VERDICT written
````

`bracket.py` also accepts an optional `WINNER: a|b` line, used only when no usable total, fatal or
standing line is present.

The judge is the only role that never sees a card: it scores the work, not the method. Every other
role carries its card into every phase, which is what stops six answers from turning into one voice.

One line, the same in all four briefs: `Same language as the task, Hinglish included.` That is all the
language handling there is - no detection, no flag, nothing to configure.

## Language

- Hinglish in, Hinglish out. Never translate a brief, a verdict or the winner; the user asked in their
  language because that is how they read.
- Only `TOTAL:`, `FATAL:`, `STANDING:` stay English, because `bracket.py` parses them; the judge
  brief shows them literally, so no other role needs telling.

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
- Wrong-language output means someone retyped a brief in English. Fix the brief, never hand-translate.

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
