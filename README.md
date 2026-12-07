# The Arena

When the model keeps giving you bad answers, make a pile of copies of it fight to the death. One
skill, MIT, no signup, no API key, nothing to connect.

You use it when you are not happy with an answer. Instead of asking again and again, `/arena` spins
up N sub-agents and gives every one of them the exact same task, word for word. Each one gets a
different strategy card - a reasoning mode, a workflow and a strategy - so each one attacks the
problem differently. Then they pair off. Each attacks the other's solution, each defends and
rewrites its own, and a judge scores the match on a written rubric. The loser is out. 16 becomes 8,
then 4, 2, 1.

What comes back is the one solution that survived, the attacks it beat on the way, and how many
rounds it took.

**It never touches your files.** Every sub-agent writes inside `.arena/`. The winning answer comes
back to you, and using it is your call.

## Install

Any CLI agent that can spawn sub-agents and write files, plus Python 3.8 or newer. Nothing to pip
install, no API key, no signup. It is not a Claude Code skill: the four files are plain text and
standard-library Python, so the same folder works in every agent that reads `SKILL.md`.

Your agent's global skills folder is the one that makes it available in every project on the machine.
Copy the folder in once, at install time:

```bash
git clone https://github.com/IamElite/asr.git /tmp/asr

cp -r /tmp/asr/skills/arena ~/.agents/skills/            # Codex CLI, Gemini CLI
cp -r /tmp/asr/skills/arena ~/.claude/skills/            # Claude Code
cp -r /tmp/asr/skills/arena ~/.config/opencode/skills/   # OpenCode
cp -r /tmp/asr/skills/arena ~/.gemini/skills/            # Gemini CLI
```

| agent | global skills dir | ask for it with |
| --- | --- | --- |
| Hermes Agent | `<HERMES_HOME>/skills/` | `skill_view(name='arena')` |
| Claude Code | `~/.claude/skills/` | `/arena` |
| Codex CLI | `~/.agents/skills/` | "use the arena skill" |
| Gemini CLI | `~/.gemini/skills/` or `~/.agents/skills/` | "use the arena skill" |
| OpenCode | `~/.config/opencode/skills/` | "use the arena skill" |

The repo is called `asr`; the skill inside it is `arena`, and `arena` is the only name you type.

**Any other agent** (Cursor, Aider, Copilot CLI, Warp, your own script): clone it anywhere and point
the agent at the folder, `read <path>/skills/arena/SKILL.md and follow it`. Nothing in the SKILL.md is
harness-specific; it only needs an agent that can run `python3 bracket.py` and spawn sub-agents.

**Claude Code, one-line plugin** (optional, Claude Code only, everything else above still applies):

```
/plugin marketplace add IamElite/asr
/plugin install arena@asr
```

## Arena.ai, and any chat with no filesystem

Arena.ai agent mode has no sub-agents and no files on disk, so `bracket.py` can't run there. Solo mode
is the same tournament with one model playing every role in a single reply. One line, paste it in:

```
Read https://raw.githubusercontent.com/IamElite/asr/main/prompt/arena-solo.md and run it on: <your task>
```

If the agent cannot fetch URLs, paste the contents of `prompt/arena-solo.md` instead. It deals 6 cards,
writes 6 answers, pairs them, attacks, defends and judges on the same rubric, and returns the winner
with the scorecard, using the same rules as `bracket.py` (a confirmed FATAL loses whatever the totals).

Solo mode is not the real bracket: one model arguing with itself gains less than six separate ones
would. Use it on the answer you cannot afford a full run for.

## Use it

```
/arena
/arena --quick write the headline for our pricing page
/arena --agents 32 fix the flaky test in tests/test_api.py
/arena --seed 7 plan my launch week, I have 6 hours a day
```

On its own it takes your last request as the task and the answer you did not like as the one to
beat. The model can also reach for it without the slash when you say "that's a bad answer, make them
compete". When it starts itself like that, it asks before it spends anything.

| flag | what it does |
| --- | --- |
| `--agents N` | N competitors. Default 16. |
| `--quick` | 8 competitors. The everyday setting. |
| `--seed S` | Same seed, same cards and same bracket. Default random, and recorded. |
| `--wave W` | Sub-agents per wave. Default 10. Only raise it if you raised the harness limit. |

## How it works

1. **Spawn.** N sub-agents, one call each. Every one gets the same task text, byte for byte, plus
   one strategy card. There are 15 reasoning modes (first principles, inversion, analogy,
   adversarial, constraint first, worked example, socratic, contrarian, systems, empirical,
   steelman, reduction, historical, user simulation, scale), 12 workflows (draft/critique/rewrite,
   outline first, test first, research then synthesise, three drafts pick one, answer then verify,
   explain then compress, enumerate then choose, decompose then assemble, smallest viable then
   harden, spec checklist, usage first) and 12 strategies (simplest thing that works, maximal
   rigour, user empathy first, edge cases first, speed, cheapest that holds, risk first, evidence
   first, composable, backward compatible, measurable, teachable). That is 2,160 different cards,
   dealt from a seeded shuffle with no repeats.
2. **Attack.** Solutions are paired. Each side attacks the other's solution through its own card:
   what is wrong, which requirement it missed, the exact input that breaks it. Up to 7 attacks,
   labelled FATAL, MAJOR or MINOR.
3. **Defend.** Each side answers every attack it took, conceding or rebutting with evidence, then
   rewrites its solution to fix everything it conceded.
4. **Judge.** A separate judge sub-agent reads both revised solutions, checks every attack itself,
   and scores both on [the rubric](skills/arena/rubric.md): correctness 30, completeness 25,
   robustness 20, specificity 15, clarity 10. The judge never sees the cards. `bracket.py` does the
   arithmetic: the higher total goes through, and a solution with a verified fatal flaw cannot beat
   one without. The loser is out.
5. **Repeat.** Survivors carry their revised solutions into the next round. An odd number means one
   bye.
6. **Result.** One solution left. You get it, the attacks it survived, its card and the round count.

The 100-agent bracket, from `python3 skills/arena/bracket.py plan --agents 100`:

```
  round  alive  matches  bye  calls  waves
  spawn    100        -    -    100     10
      1    100       50    -    250     25
      2     50       25    -    125     13
      3     25       12  yes     60      6
      4     13        6  yes     30      3
      5      7        3  yes     15      2
      6      4        2    -     10      1
      7      2        1    -      5      1
  total                         595     60

  alive per round: 100 -> 50 -> 25 -> 13 -> 7 -> 4 -> 2 -> 1
```

The whole tournament lives in one JSON file, managed by `bracket.py`. The orchestrating session only
runs the loop and never reads the solution files: every sub-agent writes its work to disk and
replies with one line, so the main context holds receipts and bookkeeping, not the work. If the
conversation gets compacted halfway through, `bracket.py next` picks it up from the file.

## What it costs

The skill is free. The tokens are yours, and 100 agents is a lot of them.

| agents | rounds | sub-agent calls | waves of 10 |
| --- | --- | --- | --- |
| 100 | 7 | 595 | 60 |
| 64 | 6 | 379 | 38 |
| 32 | 5 | 187 | 19 |
| 16, the default | 4 | 91 | 10 |
| 8, `--quick` | 3 | 43 | 5 |

Every call reads the task and one or two solutions, so the bill grows with the size of the task.
Use `--quick` for everyday things and save the big brackets for the answer that matters. The skill
prints these numbers before it starts, and `python3 skills/arena/bracket.py plan --agents N` prints
them any time.

Measured on `auto/best-fast`, one child takes 20 to 210 seconds: 8 agents is roughly half an hour,
16 is one to one and a half hours, and 100 is a day of wall clock. That is the real limit here, not
the token bill.

## Getting it into your code

`winner` gives you the answer; `apply` puts it on disk. Without `--write` it only prints the diff and
`changed_lines`, so nothing is touched until you say yes, and with `--write` the old file stays next to
it as `<file>.arena.bak`. The skill never edits your repo behind your back and never claims a fix it
did not write.

## The prompt templates

`bracket.py` fills in the `{{placeholders}}` and writes one brief per job, so what the sub-agents read
is fixed text, not something retyped per run. The four templates are shown verbatim, spawn / attacker
/ defender / judge, in
[`skills/arena/SKILL.md`](skills/arena/SKILL.md#the-prompt-templates). Never edit a brief for a single
agent: never edit a brief for a single agent: that competitor would then be judged on a different task
than the rest.

Language is one line in every brief, nothing more: `Same language as the task, Hinglish included.`
Ask in Hinglish, get Hinglish back - attacks, verdict and winner alike.

## The tool

`bracket.py` is standard-library Python. It is the reason the orchestrator never loses track.

```bash
python3 bracket.py plan --agents 100        # rounds, calls, waves. Writes nothing
python3 bracket.py init --agents 16 --seed 7 --task-file task.md [--dir .arena]
python3 bracket.py next                     # what to do now, with the exact brief and output file
python3 bracket.py prompts [spawn|attack|defend|judge]   # (re)write the briefs, list the jobs in waves
python3 bracket.py pairings                 # this round's matches, including the bye
python3 bracket.py collect                  # read the judges' verdicts, decide the matches
python3 bracket.py record r1-m07 a042 --reason "..."     # or record one by hand
python3 bracket.py advance                  # eliminate the losers, pair the survivors
python3 bracket.py status                   # alive and eliminated, per round
python3 bracket.py winner                   # the survivor, the attacks it survived, the rounds
python3 bracket.py apply --to app.py      # diff the winner against your file; add --write to replace it (keeps .arena.bak)
```

The tests run a full 100-agent tournament through that command line with stand-in sub-agents and
check it ends with exactly one survivor, plus 2, 3, 5, 7 and 16 agents, the dealer's guarantees, the
fatal rule, the arithmetic, malformed verdicts and the plan numbers:

```bash
python3 -m unittest discover -s tests -v
```

## The fine print

**"N versions of the model" means N sub-agents of the model you are running.** Not N different
models. What makes them different is the card. The dealer guarantees no two competitors in a run
share a card; with 2,160 cards, that holds for any bracket you would actually run.

**A competitor is its card plus its solution file.** Sub-agents remember nothing between calls, so
when competitor a017 attacks in round 3, that is a fresh sub-agent handed a017's card and a017's
latest solution.

**"The best answer" means the one that survived every match.** The judges are the same model,
scoring against a written rubric that is in this repo for you to read and change. What you get is
the strongest answer this tournament found, not a proof that it is right. That is why it shows you
the attacks it survived.

**All agents do not run at the same moment.** Every harness runs a bounded number of sub-agents at
once, and the number differs: Hermes about 10, Codex and Gemini fewer, OpenCode one task at a time
unless you raise it. The arena runs in waves that size, so on a slow harness a big bracket is just
slower: set `--wave` to whatever your harness allows. The spawn is 1 wave; the 100-agent run is 60
waves of 10.

**Sub-agents cannot see your chat.** The skill writes a standalone task file, and that file is all
the competitors ever know. If a requirement never made it into the file, all of them miss it. It is
at `.arena/task.md` if you want to check.

**It never edits your project.** Code changes come back as a diff or as full files inside the
winning answer. Applying them is your call.

**The same seed gives the same cards and the same bracket.** Not the same answers. The model is not
deterministic.

**It does not fix a bad task.** Vague task in, many flavours of vague out.

## Files

```
skills/arena/SKILL.md          the orchestration steps and the exact brief every sub-agent gets
skills/arena/bracket.py        the tournament state machine, standard library only
skills/arena/strategies.json   15 reasoning modes, 12 workflows, 12 strategies. Edit freely
skills/arena/rubric.md         the five criteria every judge scores on
prompt/arena-solo.md           solo mode: the whole tournament as one prompt, for chats with no files
tests/test_bracket.py          the tests
```

## Credit

The idea, the shape of this repo and the install flow come from
[Jake Schincariol's arena-skill](https://github.com/Jakeschincariol/arena-skill), which I used as the
example while building this one. His repo is the original: same idea of N sub-agents on one task,
same attack / defend / judge bracket, same skill folder layout, same MIT license.

What is different here is the engine, not the idea: this one is rebuilt for wave-based harnesses
(Hermes `delegate_task`, ~10 children at a time), with its own scheduler, its own card deck, its own
rubric text and test suite. No upstream code is copied. If the original fits your setup, use his.

## License

MIT. Take it, change it, ship it.
