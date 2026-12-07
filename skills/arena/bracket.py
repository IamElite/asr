#!/usr/bin/env python3
"""bracket.py - the tournament state machine for the arena.

Standard library only. It deals the strategy cards, builds the pairings, writes
every sub-agent brief to disk, and does the arithmetic on the judges' verdicts.
It never calls a model itself: the orchestrator (Hermes or Claude Code) spawns
the sub-agents named by `next`.

Commands mirror the upstream skill:

  plan      --agents N [--wave W]            rounds, calls, waves. Writes nothing
  init      --agents N [--seed S] (--task T | --task-file F) [--dir D] [--wave W]
  next                                       what to do now, with the exact file to hand a sub-agent
  prompts   [spawn|attack|defend|judge]      (re)write the briefs, list the jobs in waves
  pairings                                   this round's matches, including the bye
  collect                                    read the judges' verdicts, decide the matches
  record    <match> <agent> [--reason R]     override one match by hand
  advance                                    eliminate the losers, pair the survivors
  status                                     alive and eliminated, per round
  winner                                     the survivor, its card, the rounds it took
"""
import argparse
import json
import math
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DECK_FILE = HERE / "strategies.json"
RUBRIC_FILE = HERE / "rubric.md"
STAGES = ("attack:a", "attack:b", "defend:a", "defend:b", "judge")


def die(msg, **extra):
    print(json.dumps({"error": msg, **extra}, indent=1))
    sys.exit(1)


def load_deck():
    deck = json.loads(DECK_FILE.read_text(encoding="utf-8"))
    for key in ("reasoning", "workflows", "strategies"):
        if not deck.get(key):
            die(f"strategies.json has no {key} list")
    return deck


def deal(deck, n, seed):
    if n > len(deck["reasoning"]) * len(deck["workflows"]) * len(deck["strategies"]):
        die("asked for more competitors than the deck has cards")
    combos = [(r, w, s) for r in deck["reasoning"] for w in deck["workflows"] for s in deck["strategies"]]
    random.Random(seed).shuffle(combos)
    return [{"reasoning": r, "workflow": w, "strategy": s} for r, w, s in combos[:n]]


def card_label(card):
    return " x ".join([card["reasoning"]["name"], card["workflow"]["name"], card["strategy"]["name"]])


def card_brief(card):
    return (
        f"- Reasoning mode: {card['reasoning']['name']} - {card['reasoning']['how']}\n"
        f"- Workflow: {card['workflow']['name']} - {card['workflow']['how']}\n"
        f"- Strategy: {card['strategy']['name']} - {card['strategy']['how']}\n"
    )


SCRIPTS = (
    ((0x0900, 0x097F), "Hindi, Devanagari script"),
    ((0x0980, 0x09FF), "Bengali, Bengali script"),
    ((0x0A00, 0x0A7F), "Punjabi, Gurmukhi script"),
    ((0x0A80, 0x0AFF), "Gujarati, Gujarati script"),
    ((0x0B80, 0x0BFF), "Tamil, Tamil script"),
    ((0x0C00, 0x0C7F), "Telugu, Telugu script"),
    ((0x0C80, 0x0CFF), "Kannada, Kannada script"),
    ((0x0D00, 0x0D7F), "Malayalam, Malayalam script"),
    ((0x0E00, 0x0E7F), "Thai, Thai script"),
    ((0x0370, 0x03FF), "Greek, Greek script"),
    ((0x0400, 0x04FF), "Russian or another Cyrillic language, Cyrillic script"),
    ((0x0590, 0x05FF), "Hebrew, Hebrew script"),
    ((0x0600, 0x06FF), "Arabic or Urdu, Arabic script"),
    ((0x3040, 0x30FF), "Japanese, kana"),
    ((0x4E00, 0x9FFF), "Chinese, Han characters"),
    ((0xAC00, 0xD7AF), "Korean, Hangul"),
)


def task_lang(task, override=None):
    """The language the briefs must demand. --lang wins; else the script of the task; else None."""
    if override and override.lower() != "auto":
        return override
    for (lo, hi), name in SCRIPTS:
        if any(lo <= ord(ch) <= hi for ch in task):
            return name
    return None


def lang_line(st):
    lang = st.get("lang")
    if lang:
        body = (f"Every word of your output goes in {lang} - the language the task is written in. "
                f"Not English, not a translation, not a summary in English.")
    else:
        body = ("Every word of your output goes in the language and script the task is written in, exactly "
                "as it was written there. Hinglish stays Hinglish; do not translate it to English.")
    return f"# Language\n{body} Only the literal tokens TOTAL:, FATAL:, STANDING:, WHY: stay in English.\n\n"


def load(root):
    f = Path(root) / "state.json"
    if not f.exists():
        die(f"no tournament in {root}; run init first")
    return json.loads(f.read_text(encoding="utf-8"))


def save(root, st):
    (Path(root) / "state.json").write_text(json.dumps(st, indent=1, ensure_ascii=False), encoding="utf-8")


def calls_for(n):
    rows, alive, rnd = [{"round": "spawn", "alive": n, "matches": None, "bye": "-", "calls": n}], n, 0
    while alive > 1:
        rnd += 1
        m = alive // 2
        rows.append({"round": rnd, "alive": alive, "matches": m, "bye": "yes" if alive % 2 else "-", "calls": 5 * m})
        alive -= m
    return rows


def plan_table(n, wave):
    rows = calls_for(n)
    total_calls = sum(r["calls"] for r in rows)
    print(f"  {'round':>5}  {'alive':>5}  {'matches':>7}  {'bye':>3}  {'calls':>5}  {'waves':>5}")
    for r in rows:
        print(f"  {str(r['round']):>5}  {r['alive']:>5}  {str(r['matches'] or '-'):>7}  {r['bye']:>3}"
              f"  {r['calls']:>5}  {math.ceil(r['calls'] / wave):>5}")
    print(f"  {'total':>5}  {'':>5}  {'':>7}  {'':>3}  {total_calls:>5}  {math.ceil(total_calls / wave):>5}")
    alive_chain, a = [n], n
    while a > 1:
        a -= a // 2
        alive_chain.append(a)
    print(f"\n  alive per round: {' -> '.join(map(str, alive_chain))}")
    print(f"  sub-agent calls: {total_calls}   waves of {wave}: {math.ceil(total_calls / wave)}")
    return total_calls


def cmd_plan(args):
    plan_table(args.agents, args.wave)


def pair_round(root, st):
    alive, ms, bye = st["alive"], [], None
    if len(alive) % 2:
        bye, pool = alive[-1], alive[:-1]
    else:
        pool = alive
    for i in range(0, len(pool), 2):
        a, b = pool[i], pool[i + 1]
        mid = f"r{st['round']}-m{i // 2 + 1:02d}"
        d = Path(root) / f"r{st['round']}" / f"m{i // 2 + 1:02d}"
        d.mkdir(parents=True, exist_ok=True)
        ms.append({"id": mid, "round": st["round"], "a": a["id"], "b": b["id"],
                   "a_path": a["path"], "b_path": b["path"], "dir": str(d),
                   "a_card": a["card"], "b_card": b["card"],
                   "winner": None, "how": None, "reason": None})
    st["matches"], st["bye"] = ms, (bye["id"] if bye else None)
    st["phase"] = "duel"
    save(root, st)
    write_prompts(root, st)
    return st


def cmd_init(args):
    root = Path(args.dir).resolve()
    if (root / "state.json").exists() and not args.force:
        die(f"{root} already holds a tournament; use --force to wipe it")
    task = args.task
    if args.task_file:
        task = Path(args.task_file).read_text(encoding="utf-8")
    if not task or not task.strip():
        die("empty task")
    root.mkdir(parents=True, exist_ok=True)
    (root / "task.md").write_text(task, encoding="utf-8")
    cards = deal(load_deck(), args.agents, args.seed)
    alive = []
    for i, card in enumerate(cards, 1):
        aid = f"a{i:03d}"
        out = root / "solutions" / f"{aid}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        alive.append({"id": aid, "card": card, "label": card_label(card),
                      "path": str(out), "won": []})
    st = {"task": task, "seed": args.seed, "wave": args.wave, "agents": args.agents,
          "lang": task_lang(task, getattr(args, "lang", None)),
          "round": 1, "phase": "spawn", "root": str(root), "alive": alive,
          "matches": [], "bye": None, "history": [], "eliminated": []}
    save(root, st)
    write_prompts(root, st)
    rows = calls_for(args.agents)
    print(json.dumps({"root": str(root), "agents": args.agents, "seed": args.seed,
                      "lang": st["lang"] or "the language of the task",
                      "rounds": len(rows) - 1, "calls": sum(r["calls"] for r in rows),
                      "waves_of": args.wave,
                      "first": [{"id": a["id"], "card": a["label"]} for a in alive[:5]],
                      "next": "python3 bracket.py next"}, indent=1))


def spawn_jobs(root, st):
    return [{"match": None, "role": "spawn", "agent": a["id"], "card": a["label"],
             "prompt": str(Path(root) / "prompts" / f"{a['id']}.md"),
             "out": a["path"]}
            for a in st["alive"] if not Path(a["path"]).exists()]


def stage_jobs(st):
    jobs = []

    def mk(m, role, out_name, agent, card):
        d = Path(m["dir"])
        return {"match": m["id"], "role": role, "agent": agent, "card": card_label(card),
                "prompt": str(d / f"{role.replace(':', '.')}.prompt.md"),
                "out": str(d / out_name)}

    for m in st["matches"]:
        d = Path(m["dir"])
        if not (d / "a.attack.md").exists():
            jobs.append(mk(m, "attack:a", "a.attack.md", m["a"], m["a_card"]))
        if not (d / "b.attack.md").exists():
            jobs.append(mk(m, "attack:b", "b.attack.md", m["b"], m["b_card"]))
    if jobs:
        return "attack", jobs
    for m in st["matches"]:
        d = Path(m["dir"])
        if not (d / "a.md").exists():
            jobs.append(mk(m, "defend:a", "a.md", m["a"], m["a_card"]))
        if not (d / "b.md").exists():
            jobs.append(mk(m, "defend:b", "b.md", m["b"], m["b_card"]))
    if jobs:
        return "defend", jobs
    for m in st["matches"]:
        d = Path(m["dir"])
        if not (d / "verdict.md").exists():
            jobs.append(mk(m, "judge", "verdict.md", "judge", m["a_card"]))
    return ("judge", jobs) if jobs else (None, [])


def waves(jobs, wave):
    out = []
    for i in range(0, len(jobs), wave):
        out.append({"wave": i // wave + 1, "jobs": [j["agent"] if j["role"] != "judge" else f"judge:{j['match']}"
                                                    for j in jobs[i:i + wave]]})
    return out


def cmd_next(args):
    root = Path(args.dir).resolve()
    st = load(root)
    if st["phase"] == "done":
        print(json.dumps({"phase": "done", "action": "python3 bracket.py winner"}, indent=1))
        return
    if st["phase"] == "spawn":
        jobs = spawn_jobs(root, st)
        if jobs:
            print(json.dumps({"phase": "spawn", "stage": "spawn", "round": st["round"],
                              "todo": len(jobs), "jobs": jobs[:args.limit],
                              "waves": waves(jobs, st["wave"]),
                              "note": f"{len(jobs)} jobs open; hand each one to a sub-agent with its prompt file"},
                             indent=1))
            return
        st = pair_round(root, st)
    stage, jobs = stage_jobs(st)
    if not jobs:
        undecided = [m["id"] for m in st["matches"] if not m["winner"]]
        action = "collect" if undecided else "advance"
        print(json.dumps({"phase": "duel", "stage": None, "action": f"python3 bracket.py {action}",
                          "round": st["round"], "matches": len(st["matches"])}, indent=1))
        return
    print(json.dumps({"phase": "duel", "stage": stage, "round": st["round"], "todo": len(jobs),
                      "jobs": jobs[:args.limit],
                      "waves": waves(jobs, st["wave"]),
                      "note": f"{len(jobs)} jobs open; hand each one to a sub-agent with its prompt file"},
                     indent=1))


def write_prompts(root, st):
    root = Path(root)
    rubric = RUBRIC_FILE.read_text(encoding="utf-8")
    task = st["task"]
    pdir = root / "prompts"
    pdir.mkdir(parents=True, exist_ok=True)
    for a in st["alive"]:
        (pdir / f"{a['id']}.md").write_text(
            f"# Task\n\n{task}\n\n# Your strategy card\n{card_brief(a['card'])}\n{lang_line(st)}"
            f"# Do\nSolve the task with that card. Argue the way the card says, not like a generic answer.\n\n"
            f"Write the COMPLETE final answer to this exact file: {a['path']}\n"
            f"No placeholders, no \"rest of the code here\", no TODOs. If it is code it must run.\n"
            f"Then reply with exactly one line: WROTE {a['path']}\n", encoding="utf-8")
    for m in st["matches"]:
        d = Path(m["dir"])
        a_card, b_card = m["a_card"], m["b_card"]
        (d / "attack.a.prompt.md").write_text(
            f"# Task\n\n{task}\n\n# Your card\n{card_brief(a_card)}\n"
            f"# Opponent's solution\nRead this file in full: {m['b_path']}\n{lang_line(st)}"
            f"# Do\nAttack that solution through your card: what is wrong, which requirement it misses, "
            f"the exact input that breaks it. Up to 7 attacks, each labelled FATAL, MAJOR or MINOR. "
            f"No style nitpicks, no rewriting the whole thing.\n\n"
            f"Write the attack list to this exact file: {d / 'a.attack.md'}\n\n"
            f"Then reply with exactly one line: WROTE {d / 'a.attack.md'}\n", encoding="utf-8")
        (d / "attack.b.prompt.md").write_text(
            f"# Task\n\n{task}\n\n# Your card\n{card_brief(b_card)}\n"
            f"# Opponent's solution\nRead this file in full: {m['a_path']}\n{lang_line(st)}"
            f"# Do\nAttack that solution through your card: what is wrong, which requirement it misses, "
            f"the exact input that breaks it. Up to 7 attacks, each labelled FATAL, MAJOR or MINOR. "
            f"No style nitpicks, no rewriting the whole thing.\n\n"
            f"Write the attack list to this exact file: {d / 'b.attack.md'}\n\n"
            f"Then reply with exactly one line: WROTE {d / 'b.attack.md'}\n", encoding="utf-8")
        for side, own, attacks, card in (("a", m["a_path"], "b.attack.md", a_card),
                                         ("b", m["b_path"], "a.attack.md", b_card)):
            (d / f"defend.{side}.prompt.md").write_text(
                f"# Task\n\n{task}\n\n# Your card\n{card_brief(card)}\n"
                f"# Your current solution\nRead: {own}\n"
                f"# The attacks against it\nRead: {d / attacks}\n{lang_line(st)}"
                f"# Do\nAnswer every attack: concede what is true, rebut what is wrong with evidence. "
                f"Then rewrite your solution so every conceded attack is fixed and every rebuttal holds. "
                f"Do not switch to the opponent's approach - stay on your card.\n\n"
                f"Write the COMPLETE revised solution (the whole thing, never a diff) to: {d / f'{side}.md'}\n\n"
                f"Then reply with exactly one line: WROTE {d / f'{side}.md'}\n", encoding="utf-8")
        (d / "judge.prompt.md").write_text(
            f"# Task\n\n{task}\n\n# Rubric\n{rubric}\n"
            f"# Read all four, in full\n"
            f"- A revised: {d / 'a.md'}\n- B revised: {d / 'b.md'}\n"
            f"- A's attacks on B: {d / 'a.attack.md'}\n- B's attacks on A: {d / 'b.attack.md'}\n{lang_line(st)}"
            f"# Do\nCheck every attack yourself: fixed, correctly rebutted, or still standing. Score both "
            f"on the rubric, weighted total out of 100. You never see the strategy cards; score the work, "
            f"not the method. Do not reward length or confidence.\n\n"
            f"Write to this exact file: {d / 'verdict.md'}\n```\n"
            f"TOTAL: a=<0-100> b=<0-100>\nFATAL: none|a|b\nSTANDING: a=<attacks still standing> b=<...>\n"
            f"WHY: two or three lines naming the decisive detail\n```\n\n"
            f"Then reply with exactly one line: VERDICT written\n", encoding="utf-8")


def cmd_prompts(args):
    root = Path(args.dir).resolve()
    st = load(root)
    if args.stage == "spawn":
        jobs = spawn_jobs(root, st)
    else:
        write_prompts(root, st)
        stage, jobs = stage_jobs(st)
    print(json.dumps({"jobs": jobs[:args.limit], "todo": len(jobs), "waves": waves(jobs, st["wave"])}, indent=1))


def cmd_pairings(args):
    root = Path(args.dir).resolve()
    st = load(root)
    print(json.dumps({"round": st["round"], "phase": st["phase"], "bye": st["bye"],
                      "matches": [{"match": m["id"], "a": {"id": m["a"], "card": card_label(m["a_card"])},
                                   "b": {"id": m["b"], "card": card_label(m["b_card"])},
                                   "winner": m["winner"]} for m in st["matches"]]}, indent=1))


TOTAL_RE = re.compile(r"^TOTAL:\s*a\s*=\s*(\d{1,3})\s*[, ]\s*b\s*=\s*(\d{1,3})", re.I | re.M)
FATAL_RE = re.compile(r"^FATAL:\s*(a|b|none)\b", re.I | re.M)
STAND_RE = re.compile(r"^STANDING:\s*a\s*=\s*(\d{1,2})\s*[, ]\s*b\s*=\s*(\d{1,2})", re.I | re.M)
WIN_RE = re.compile(r"^WINNER:\s*(a|b)\b", re.I | re.M)


def decide(text):
    """Fatal rule first, then the weighted totals, then standing attacks, then a stated winner."""
    fatal = FATAL_RE.search(text)
    if fatal:
        f = fatal.group(1).lower()
        if f in ("a", "b"):
            return ("b" if f == "a" else "a"), f"fatal:{f}"
    tot = TOTAL_RE.search(text)
    if tot:
        a, b = int(tot.group(1)), int(tot.group(2))
        if a != b:
            return ("a" if a > b else "b"), f"score:{a}-{b}"
        st = STAND_RE.search(text)
        if st:
            sa, sb = int(st.group(1)), int(st.group(2))
            if sa != sb:
                return ("a" if sa < sb else "b"), f"tie-standing:{sa}-{sb}"
    win = WIN_RE.search(text)
    if win:
        return win.group(1).lower(), "judge-call"
    return None, None


def cmd_collect(args):
    root = Path(args.dir).resolve()
    st = load(root)
    if st["phase"] != "duel":
        die("nothing to collect yet", phase=st["phase"], hint="python3 bracket.py next")
    done, waiting = [], []
    for m in st["matches"]:
        if m["winner"]:
            done.append({"match": m["id"], "winner": m["winner"], "how": m["how"]})
            continue
        v = Path(m["dir"]) / "verdict.md"
        if not v.exists():
            waiting.append(m["id"])
            continue
        side, how = decide(v.read_text(encoding="utf-8", errors="replace"))
        if not side:
            die(f"cannot read a winner out of {v}", match=m["id"],
                fix="verdict.md needs TOTAL: a=N b=N or FATAL: a|b|none or WINNER: a|b")
        src = Path(m["dir"]) / f"{side}.md"
        if not src.exists():
            die(f"verdict picked {side} but {src} does not exist", match=m["id"])
        m["winner"], m["how"] = m[f"{side}"], how
        done.append({"match": m["id"], "winner": m["winner"], "how": how})
    save(root, st)
    print(json.dumps({"decided": done, "waiting": waiting,
                      "action": "python3 bracket.py advance" if not waiting else "spawn the open judges"}, indent=1))


def cmd_record(args):
    root = Path(args.dir).resolve()
    st = load(root)
    for m in st["matches"]:
        if m["id"] == args.match:
            if args.agent not in (m["a"], m["b"]):
                die(f"{args.agent} is not in {args.match}", a=m["a"], b=m["b"])
            m["winner"], m["how"], m["reason"] = args.agent, "manual", args.reason or ""
            save(root, st)
            print(json.dumps({"match": m["id"], "winner": m["winner"], "how": "manual",
                              "reason": m["reason"]}, indent=1))
            return
    die(f"no match {args.match}", matches=[m["id"] for m in st["matches"]])


def cmd_advance(args):
    root = Path(args.dir).resolve()
    st = load(root)
    undecided = [m["id"] for m in st["matches"] if not m["winner"]]
    if undecided:
        die("matches still undecided", matches=undecided, hint="python3 bracket.py collect")
    by_id = {a["id"]: a for a in st["alive"]}
    results, survivors = [], []
    for m in st["matches"]:
        w, l = m["winner"], m["b"] if m["winner"] == m["a"] else m["a"]
        src = Path(m["dir"]) / ("a.md" if w == m["a"] else "b.md")
        winner = dict(by_id[w])
        winner["path"] = str(src)
        winner["won"] = winner.get("won", []) + [{"match": m["id"], "beat": l, "how": m["how"]}]
        survivors.append(winner)
        results.append({"match": m["id"], "a": m["a"], "b": m["b"], "winner": w, "loser": l, "how": m["how"]})
        st["eliminated"].append(l)
    if st.get("bye"):
        survivors.append(by_id[st["bye"]])
    st["history"].append({"round": st["round"], "results": results})
    st["alive"], st["bye"] = survivors, None
    if len(survivors) == 1:
        st["phase"] = "done"
        save(root, st)
        print(json.dumps({"champion": survivors[0]["id"], "card": survivors[0]["label"],
                          "rounds": len(st["history"]), "action": "python3 bracket.py winner"}, indent=1))
        return
    st["round"] += 1
    pair_round(root, st)
    print(json.dumps({"advancing": [s["id"] for s in survivors], "bye": st["bye"],
                      "round": st["round"], "matches": len(st["matches"])}, indent=1))


def cmd_status(args):
    root = Path(args.dir).resolve()
    st = load(root)
    print(json.dumps({"phase": st["phase"], "round": st["round"], "agents": st["agents"],
                      "lang": st.get("lang") or "the language of the task",
                      "alive": [{"id": a["id"], "card": a["label"]} for a in st["alive"]],
                      "eliminated": st["eliminated"],
                      "bye": st["bye"],
                      "rounds": [{"round": h["round"],
                                  "results": [f"{r['match']}: {r['winner']} beat {r['loser']} ({r['how']})"
                                              for r in h["results"]]} for h in st["history"]]}, indent=1))


def cmd_winner(args):
    root = Path(args.dir).resolve()
    st = load(root)
    if st["phase"] != "done":
        die("no winner yet", phase=st["phase"], round=st["round"], alive=[a["id"] for a in st["alive"]],
            hint="python3 bracket.py next")
    w = st["alive"][0]
    print(json.dumps({"winner": w["id"], "card": w["label"], "rounds": len(st["history"]),
                      "beat": w.get("won", []), "path": w["path"]}, indent=1))
    print("\n--- winning answer ---\n")
    print(Path(w["path"]).read_text(encoding="utf-8", errors="replace"))


def main():
    ap = argparse.ArgumentParser(prog="bracket.py", description="arena tournament state machine")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan"); p.add_argument("--agents", type=int, default=16)
    p.add_argument("--wave", type=int, default=10); p.set_defaults(f=cmd_plan)

    p = sub.add_parser("init"); p.add_argument("--agents", type=int, default=16)
    p.add_argument("--quick", action="store_true")
    p.add_argument("--seed", type=int, default=None); p.add_argument("--task")
    p.add_argument("--task-file"); p.add_argument("--dir", default=".arena")
    p.add_argument("--wave", type=int, default=10); p.add_argument("--force", action="store_true")
    p.add_argument("--lang", default="auto", help="language every brief demands; default: detect from the task")
    p.set_defaults(f=cmd_init)

    p = sub.add_parser("next"); p.add_argument("--dir", default=".arena")
    p.add_argument("--limit", type=int, default=10); p.set_defaults(f=cmd_next)

    p = sub.add_parser("prompts"); p.add_argument("stage", nargs="?", default=None,
                                                  choices=["spawn", "attack", "defend", "judge"])
    p.add_argument("--dir", default=".arena"); p.add_argument("--limit", type=int, default=10)
    p.set_defaults(f=cmd_prompts)

    p = sub.add_parser("pairings"); p.add_argument("--dir", default=".arena"); p.set_defaults(f=cmd_pairings)
    p = sub.add_parser("collect"); p.add_argument("--dir", default=".arena"); p.set_defaults(f=cmd_collect)

    p = sub.add_parser("record"); p.add_argument("match"); p.add_argument("agent")
    p.add_argument("--reason"); p.add_argument("--dir", default=".arena"); p.set_defaults(f=cmd_record)

    p = sub.add_parser("advance"); p.add_argument("--dir", default=".arena"); p.set_defaults(f=cmd_advance)
    p = sub.add_parser("status"); p.add_argument("--dir", default=".arena"); p.set_defaults(f=cmd_status)
    p = sub.add_parser("winner"); p.add_argument("--dir", default=".arena"); p.set_defaults(f=cmd_winner)

    a = ap.parse_args()
    if a.cmd == "init":
        if a.quick:
            a.agents = 8
        if a.agents < 2:
            die("--agents must be 2 or more")
        if a.seed is None:
            a.seed = random.randrange(1, 99999)
        if not a.task and not a.task_file:
            die("init needs --task or --task-file")
    if getattr(a, "wave", 10) < 1:
        die("--wave must be 1 or more")
    a.f(a)


if __name__ == "__main__":
    main()
