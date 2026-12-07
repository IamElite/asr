#!/usr/bin/env python3
"""The arena tests. Standard library only, no model calls, no network.

They drive the real bracket.py command line and stand in for the sub-agents by
writing the files a sub-agent would write, then check the tournament always ends
with exactly one survivor and the arithmetic rule holds.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "skills" / "arena" / "bracket.py"
PY = sys.executable


def raw(*args):
    return subprocess.run([PY, str(CLI), *map(str, args)], capture_output=True, text=True)


def call(*args):
    r = raw(*args)
    if r.returncode:
        raise AssertionError(f"bracket.py {' '.join(map(str, args))} failed:\n{r.stdout}\n{r.stderr}")
    return json.loads(r.stdout)


def fake_agent(job, fatal="none", totals=(90, 70)):
    out = Path(job["out"])
    out.parent.mkdir(parents=True, exist_ok=True)
    if job["role"] == "judge":
        a, b = totals
        out.write_text(f"TOTAL: a={a} b={b}\nFATAL: {fatal}\nSTANDING: a=0 b=0\n"
                       f"WHY: test fixture\n", encoding="utf-8")
    else:
        out.write_text(f"fake answer from {job['role']} {job['agent']} for {job['match']}\n",
                       encoding="utf-8")


def run_tournament(state_dir, side_rule=None, limit=100, loops=2000):
    """Play every match with stand-in agents. side_rule(round) -> 'a'|'b'."""
    stage_counts = {}
    for _ in range(loops):
        out = call("next", "--dir", state_dir, "--limit", limit)
        if out["phase"] == "done":
            return stage_counts
        action = out.get("action", "")
        if "collect" in action:
            call("collect", "--dir", state_dir)
            continue
        if "advance" in action:
            call("advance", "--dir", state_dir)
            continue
        stage_counts[out["stage"]] = stage_counts.get(out["stage"], 0) + len(out["jobs"])
        side = side_rule(out["round"]) if side_rule else "a"
        for job in out["jobs"]:
            if job["role"] == "judge":
                fake_agent(job, totals=(90, 70) if side == "a" else (70, 90))
            else:
                fake_agent(job)
    raise AssertionError("tournament did not terminate")


def play(state_dir, stage, limit=100, loops=50):
    """Fake agents until `stage` comes up, then hand back that batch unfaked."""
    for _ in range(loops):
        out = call("next", "--dir", state_dir, "--limit", limit)
        if out.get("action"):
            raise AssertionError(f"hit {out['action']} before stage {stage}")
        if out["stage"] == stage:
            return out
        for job in out["jobs"]:
            fake_agent(job)
    raise AssertionError(f"never reached {stage}")


class ArenaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / ".arena"

    def tearDown(self):
        self.tmp.cleanup()

    def init(self, agents, seed=7, task="write a thing"):
        return call("init", "--agents", agents, "--seed", seed, "--task", task, "--dir", self.dir)

    def state(self, d=None):
        return json.loads(((d or self.dir) / "state.json").read_text(encoding="utf-8"))

    # --- the whole thing -------------------------------------------------

    def test_100_agent_tournament_ends_with_one_survivor(self):
        init = self.init(100)
        self.assertEqual(init["calls"], 595)
        self.assertEqual(init["rounds"], 7)
        stages = run_tournament(self.dir)
        self.assertEqual(stages["spawn"], 100)
        self.assertEqual(stages["attack"], 2 * 99)
        self.assertEqual(stages["defend"], 2 * 99)
        self.assertEqual(stages["judge"], 99)
        st = self.state()
        self.assertEqual(st["phase"], "done")
        self.assertEqual(len(st["alive"]), 1)
        self.assertEqual(len(st["history"]), 7)
        self.assertEqual(len(st["eliminated"]), 99)
        self.assertEqual(len(set(st["eliminated"] + [st["alive"][0]["id"]])), 100)

    def test_every_bracket_size_ends_clean(self):
        for n in (2, 3, 5, 7, 16):
            with tempfile.TemporaryDirectory() as tmp:
                d = Path(tmp) / ".arena"
                call("init", "--agents", n, "--seed", n, "--task", "t", "--dir", d)
                run_tournament(d)
                st = self.state(d)
                self.assertEqual(len(st["alive"]), 1, f"n={n}")
                self.assertEqual(len(st["eliminated"]), n - 1, f"n={n}")
                self.assertEqual(st["phase"], "done", f"n={n}")

    def test_b_side_wins_are_honoured(self):
        self.init(4)
        run_tournament(self.dir, side_rule=lambda rnd: "b")
        st = self.state()
        self.assertTrue(st["alive"][0]["path"].replace("\\", "/").endswith("b.md"), st["alive"][0]["path"])

    # --- the rules -------------------------------------------------------

    def test_fatal_beats_a_higher_total(self):
        self.init(2)
        for job in play(self.dir, "judge")["jobs"]:
            fake_agent(job, fatal="a", totals=(95, 40))
        call("collect", "--dir", self.dir)
        call("advance", "--dir", self.dir)
        st = self.state()
        self.assertEqual(st["phase"], "done")
        self.assertEqual(st["alive"][0]["id"], "a002", "A was fatal, so B must survive despite 95-40")
        self.assertEqual(st["alive"][0]["won"][0]["how"], "fatal:a")

    def test_higher_total_wins(self):
        self.init(2)
        for job in play(self.dir, "judge")["jobs"]:
            fake_agent(job, totals=(61, 84))
        call("collect", "--dir", self.dir)
        call("advance", "--dir", self.dir)
        st = self.state()
        self.assertEqual(st["alive"][0]["id"], "a002")
        self.assertEqual(st["alive"][0]["won"][0]["how"], "score:61-84")

    def test_advance_refuses_an_undecided_match(self):
        self.init(2)
        play(self.dir, "judge")
        r = raw("advance", "--dir", self.dir)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("undecided", r.stdout)

    def test_unreadable_verdict_is_an_error_not_a_guess(self):
        self.init(2)
        for job in play(self.dir, "judge")["jobs"]:
            fake_agent(job)
        (self.dir / "r1" / "m01" / "verdict.md").write_text("both were great\n", encoding="utf-8")
        r = raw("collect", "--dir", self.dir)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("cannot read a winner", r.stdout)

    def test_record_overrides_a_match(self):
        self.init(2)
        for job in play(self.dir, "judge")["jobs"]:
            fake_agent(job, totals=(90, 10))
        call("collect", "--dir", self.dir)
        call("record", "r1-m01", "a002", "--reason", "judge missed a fatal flaw", "--dir", self.dir)
        call("advance", "--dir", self.dir)
        st = self.state()
        self.assertEqual(st["alive"][0]["id"], "a002")
        self.assertEqual(st["alive"][0]["won"][0]["how"], "manual")

    # --- the dealer ------------------------------------------------------

    def test_dealer_gives_unique_cards_and_respects_the_seed(self):
        self.init(100, seed=42)
        labels = [x["label"] for x in self.state()["alive"]]
        self.assertEqual(len(labels), 100)
        self.assertEqual(len(set(labels)), 100, "two competitors got the same card")
        self.assertTrue(all(len(l.split(" x ")) == 3 for l in labels))
        call("init", "--agents", 100, "--seed", 42, "--task", "t", "--dir", self.dir, "--force")
        self.assertEqual(labels, [x["label"] for x in self.state()["alive"]], "same seed must deal the same cards")
        call("init", "--agents", 100, "--seed", 43, "--task", "t", "--dir", self.dir, "--force")
        self.assertNotEqual(labels, [x["label"] for x in self.state()["alive"]])

    def test_every_brief_is_written_before_it_is_needed(self):
        self.init(4)
        jobs = call("next", "--dir", self.dir)["jobs"]
        for job in jobs:
            self.assertTrue(Path(job["prompt"]).exists(), job["prompt"])
            self.assertTrue(Path(job["prompt"]).read_text(encoding="utf-8").strip())
        for job in jobs:
            fake_agent(job)
        attack_jobs = call("next", "--dir", self.dir)["jobs"]
        self.assertTrue(all(j["role"].startswith("attack") for j in attack_jobs), attack_jobs)
        for job in attack_jobs:
            text = Path(job["prompt"]).read_text(encoding="utf-8")
            self.assertIn("# Opponent's solution", text)
            self.assertIn("FATAL", text)

    # --- the estimator ---------------------------------------------------

    def test_plan_numbers_match_the_real_run(self):
        r = raw("plan", "--agents", 100)
        self.assertIn("595", r.stdout)
        self.assertIn("100 -> 50 -> 25 -> 13 -> 7 -> 4 -> 2 -> 1", r.stdout)
        self.assertEqual(call("init", "--agents", 16, "--seed", 1, "--task", "t", "--dir", self.dir)["calls"], 91)

    # --- the language of the run -----------------------------------------

    def test_every_brief_asks_for_the_tasks_own_language(self):
        """One short line, in all four brief types: Hinglish in, Hinglish out."""
        call("init", "--agents", 2, "--seed", 5, "--task", "bhai is channel ka naam batao", "--dir", self.dir)
        for job in call("next", "--dir", self.dir)["jobs"]:
            fake_agent(job)
        call("next", "--dir", self.dir)
        root = Path(self.dir)
        briefs = list(root.glob("prompts/*.md")) + list(root.glob("r*/*/*.prompt.md"))
        self.assertEqual(len(briefs), 7, "2 spawn + 4 duel + 1 judge")
        for b in briefs:
            self.assertIn("Same language as the task, Hinglish included.",
                          b.read_text(encoding="utf-8"), b.name)
    # --- applying the winner ---------------------------------------------

    def test_apply_shows_a_diff_and_writes_nothing_without_the_flag(self):
        self.init(2)
        run_tournament(self.dir)
        target = Path(self.dir) / "app.py"
        target.write_text("print('old')\n", encoding="utf-8")
        out = call("apply", "--to", target, "--dir", self.dir)
        self.assertFalse(out["written"])
        self.assertEqual(target.read_text(encoding="utf-8"), "print('old')\n", "dry run must not touch the file")
        self.assertGreater(out["changed_lines"], 0)
        self.assertTrue(any(line.startswith("+") for line in out["diff"]))

        out = call("apply", "--to", target, "--write", "--dir", self.dir)
        self.assertTrue(out["written"])
        self.assertNotEqual(target.read_text(encoding="utf-8"), "print('old')\n")
        self.assertTrue(Path(out["backup"]).exists(), "the old file must survive as .arena.bak")
        self.assertIn("print('old')", Path(out["backup"]).read_text(encoding="utf-8"))

if __name__ == "__main__":
    unittest.main(verbosity=2)
