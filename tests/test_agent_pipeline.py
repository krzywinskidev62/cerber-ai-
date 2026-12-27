#!/usr/bin/env python3
"""
Offline tests for agent_pipeline.py — a scripted fake Ollama client stands in for the models,
so no daemon, GPU or network is needed.

Run: friday_env/bin/python3 tests/test_agent_pipeline.py
"""

import json
import os
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent_pipeline as ap  # noqa: E402

PLAN = json.dumps({"cel": "Raport wolnego miejsca", "kroki": ["Odczytaj df", "Wypisz raport"],
                   "pliki": [{"sciezka": "disk_report.sh", "jezyk": "bash", "przeznaczenie": "raport"}],
                   "ryzyka": [], "wymagania": ["raport dla katalogu /"]})
GOOD_SH = "### PLIK: disk_report.sh\n```bash\n#!/usr/bin/env bash\nset -euo pipefail\ndf -h /\n```\nGotowe."
BROKEN_SH = "### PLIK: disk_report.sh\n```bash\n#!/usr/bin/env bash\nif true; then\n  df -h /\n```"
APPROVE = json.dumps({"wymagania": [{"wymaganie": "raport dla /", "spelnione": True, "uzasadnienie": "linia 3"}],
                      "zatwierdzone": True, "problemy": [], "podsumowanie": "OK"})


class FakeClient:
    """Answers per agent role from scripted queues; records every call."""

    def __init__(self, coder, validator=(APPROVE,), plan=(PLAN,), models=("qwen2.5:latest",), fail=None):
        self.queues = {"architect": list(plan), "coder": list(coder), "validator": list(validator)}
        self.models = models
        self.fail = fail
        self.calls = []

    def list(self):
        if self.fail:
            raise self.fail
        return {"models": [{"model": m} for m in self.models]}

    def show(self, model):
        return {"capabilities": ["completion"]}

    def chat(self, model, messages, stream, options, **kw):
        system = messages[0]["content"]
        role = "architect" if "PLANISTĄ" in system else "coder" if "PROGRAMISTĄ" in system else "validator"
        self.calls.append({"role": role, "user": messages[1]["content"], "options": options, **kw})
        queue = self.queues[role]
        text = queue.pop(0) if len(queue) > 1 else queue[0]
        for i in range(0, len(text), 40):
            yield {"message": {"content": text[i:i + 40]}}


def make_config(out_dir, **agents):
    return types.SimpleNamespace(
        llm=types.SimpleNamespace(host="http://x", model="qwen2.5:latest", num_gpu=99),
        agents=types.SimpleNamespace(model="qwen2.5:latest", max_fix_rounds=agents.get("max_fix_rounds", 3),
                                     temperature=0.2, num_ctx=8192, timeout=30, output_dir=str(out_dir)))


class PipelineRunTests(unittest.TestCase):

    def setUp(self):
        self.out = Path(tempfile.mkdtemp(prefix="friday_agents_"))
        self.status = []

    def pipeline(self, client, **cfg):
        return ap.AgentPipeline(make_config(self.out, **cfg), client=client, status_cb=self.status.append)

    def test_feedback_loop_fixes_syntax_error(self):
        client = FakeClient(coder=[BROKEN_SH, GOOD_SH])
        res = self.pipeline(client).run("raport wolnego miejsca na dysku")
        self.assertTrue(res.ok and res.approved, res.to_markdown())
        self.assertEqual(res.rounds, 2)
        self.assertIn("set -euo pipefail", res.files["disk_report.sh"])
        fix_call = [c for c in client.calls if c["role"] == "coder"][1]
        self.assertIn("błąd składni Bash", fix_call["user"])          # static finding fed back to the coder
        self.assertIn("TWOJA POPRZEDNIA WERSJA", fix_call["user"])
        run_dir = Path(res.run_dir)
        self.assertTrue((run_dir / "disk_report.sh").exists())
        self.assertTrue(os.access(run_dir / "disk_report.sh", os.X_OK))
        self.assertIn("zatwierdzone", (run_dir / "RAPORT.md").read_text(encoding="utf-8"))
        self.assertTrue(any("PLANISTA" in s for s in self.status) and any("poprawka 1/3" in s for s in self.status))

    def test_structured_output_and_options(self):
        client = FakeClient(coder=[GOOD_SH])
        self.pipeline(client).run("raport")
        arch = next(c for c in client.calls if c["role"] == "architect")
        self.assertEqual(arch["format"], ap.PLAN_SCHEMA)
        self.assertEqual(next(c for c in client.calls if c["role"] == "validator")["format"], ap.REVIEW_SCHEMA)
        self.assertNotIn("format", next(c for c in client.calls if c["role"] == "coder"))
        self.assertEqual(arch["options"]["temperature"], 0.2)

    def test_unmet_requirement_triggers_correction(self):
        unmet = json.dumps({"wymagania": [{"wymaganie": "raport dla /", "spelnione": False, "uzasadnienie": "brak"}],
                            "zatwierdzone": True, "problemy": [], "podsumowanie": ""})
        client = FakeClient(coder=[GOOD_SH, GOOD_SH], validator=[unmet, APPROVE])
        res = self.pipeline(client).run("raport")
        self.assertEqual(res.rounds, 2)
        self.assertIn("niespełnione wymaganie: raport dla /", [c for c in client.calls if c["role"] == "coder"][1]["user"])
        self.assertIn("raport dla katalogu /", next(c for c in client.calls if c["role"] == "validator")["user"])

    def test_llm_reviewer_error_triggers_correction(self):
        reject = json.dumps({"zatwierdzone": False, "podsumowanie": "brak obsługi błędu",
                             "problemy": [{"waga": "error", "plik": "disk_report.sh", "linia": 3,
                                           "opis": "brak sprawdzenia, czy df istnieje", "poprawka": "command -v df"}]})
        client = FakeClient(coder=[GOOD_SH, GOOD_SH], validator=[reject, APPROVE])
        res = self.pipeline(client).run("raport")
        self.assertTrue(res.approved)
        self.assertEqual(res.rounds, 2)
        self.assertIn("command -v df", [c for c in client.calls if c["role"] == "coder"][1]["user"])

    def test_rounds_exhausted_reports_remaining_issues(self):
        client = FakeClient(coder=[BROKEN_SH])
        res = self.pipeline(client, max_fix_rounds=2).run("raport")
        self.assertTrue(res.ok)
        self.assertFalse(res.approved)
        self.assertEqual(res.rounds, 3)
        self.assertEqual(len([c for c in client.calls if c["role"] == "coder"]), 3)
        self.assertIn("NIE zatwierdzone", res.to_markdown())
        self.assertTrue(Path(res.run_dir, "disk_report.sh").exists())   # kept for review even when rejected

    def test_coder_without_files_is_sent_back(self):
        client = FakeClient(coder=["Nie wiem.", GOOD_SH])
        res = self.pipeline(client).run("raport")
        self.assertTrue(res.approved)
        self.assertEqual(res.rounds, 2)

    def test_ollama_down(self):
        res = self.pipeline(FakeClient(coder=[GOOD_SH], fail=ConnectionError("Failed to connect"))).run("raport")
        self.assertFalse(res.ok)
        self.assertIn("systemctl start ollama", res.error)
        self.assertIn("❌", res.to_markdown())

    def test_model_missing(self):
        res = self.pipeline(FakeClient(coder=[GOOD_SH], models=("mistral:latest",))).run("raport")
        self.assertIn("ollama pull qwen2.5:latest", res.error)

    def test_oom_retries_with_smaller_context(self):
        client = FakeClient(coder=[GOOD_SH])
        real_chat = client.chat
        state = {"failed": False}

        def chat(**kw):
            if kw["messages"][0]["content"].startswith("Jesteś PLANISTĄ") and not state["failed"]:
                state["failed"] = True
                raise RuntimeError("cudaMalloc failed: out of memory")
            return real_chat(**kw)
        client.chat = chat
        res = self.pipeline(client).run("raport")
        self.assertTrue(res.approved)
        arch = next(c for c in client.calls if c["role"] == "architect")
        self.assertEqual(arch["options"]["num_ctx"], 4096)
        self.assertNotIn("num_gpu", arch["options"])

    def test_cancel_stops_mid_stream(self):
        cancel = threading.Event()
        client = FakeClient(coder=[GOOD_SH])
        real_chat = client.chat

        def chat(**kw):
            for i, chunk in enumerate(real_chat(**kw)):
                if i == 1 and "PROGRAMISTĄ" in kw["messages"][0]["content"]:
                    cancel.set()
                yield chunk
        client.chat = chat
        p = ap.AgentPipeline(make_config(self.out), client=client, cancel_event=cancel)
        res = p.run("raport")
        self.assertTrue(res.cancelled)
        self.assertFalse(res.files)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_empty_task(self):
        res = self.pipeline(FakeClient(coder=[GOOD_SH])).run("  ")
        self.assertFalse(res.ok)
        self.assertIn("/agent", res.error)


class ParsingTests(unittest.TestCase):

    def test_agent_command_task(self):
        self.assertEqual(ap.agent_command_task("/agent napisz skrypt"), "napisz skrypt")
        self.assertEqual(ap.agent_command_task("/Agenci  zrób X\ni Y"), "zrób X\ni Y")
        self.assertEqual(ap.agent_command_task("/agent"), "")
        self.assertIsNone(ap.agent_command_task("/agentx test"))
        self.assertIsNone(ap.agent_command_task("napisz /agent"))

    def test_coder_files_with_headers_and_unsafe_paths(self):
        text = ("### PLIK: `app/main.py`\n```python\nprint(1)\n```\n"
                "**PLIK:** ../../etc/passwd\n```\nx\n```\n"
                "### FILE: /usr/local/bin/run.sh\n```bash\necho hi\n```")
        files = ap.parse_coder_files(text)
        self.assertEqual(sorted(files), ["app/main.py", "etc/passwd", "usr/local/bin/run.sh"])

    def test_file_containing_code_fences_is_not_cut(self):
        text = ("### PLIK: main.py\n```python\nprint(1)\n```\n\n"
                "### PLIK: README.md\n```markdown\n# Narzędzie\n\n```bash\npython3 main.py /tmp\n```\n\nKoniec.\n```\n"
                "Gotowe.")
        files = ap.parse_coder_files(text)
        self.assertEqual(files["main.py"], "print(1)\n")
        self.assertEqual(files["README.md"], "# Narzędzie\n\n```bash\npython3 main.py /tmp\n```\n\nKoniec.\n")
        md = ap.PipelineResult(ok=True, task="t", files=files).to_markdown()
        self.assertIn("````\n# Narzędzie", md.replace("````markdown", "````"))

    def test_coder_bare_blocks_use_planned_names(self):
        files = ap.parse_coder_files("```python\nprint(1)\n```\n```bash\necho 2\n```", ["main.py"])
        self.assertEqual(sorted(files), ["main.py", "plik_2.sh"])

    def test_plan_parsing(self):
        plan = ap.parse_plan(json.dumps({"goal": "G", "steps": [{"opis": "a"}, "b"],
                                         "files": ["x.py", {"path": "../y.sh", "language": "bash"}]}), "t")
        self.assertEqual(plan.steps, ["a", "b"])
        self.assertEqual([f["path"] for f in plan.files], ["x.py", "y.sh"])
        pasted = ap.parse_plan(json.dumps({"cel": "G", "kroki": ["Edytuj plik backup.sh:\n\n#!/bin/bash\ntar …", "x" * 400],
                                           "pliki": [], "wymagania": ["o 2:00"]}), "t")
        self.assertEqual(pasted.steps[0], "Edytuj plik backup.sh")
        self.assertEqual(len(pasted.steps[1]), 220)
        self.assertEqual(pasted.requirements, ["o 2:00"])
        fallback = ap.parse_plan("1. Zrób A\n2) Zrób B\n- Zrób C", "zadanie")
        self.assertEqual(fallback.steps, ["Zrób A", "Zrób B", "Zrób C"])

    def test_review_parsing(self):
        issues, summary = ap.parse_review('```json\n{"problemy": [{"waga": "błąd", "opis": "x", "linia": "7"},'
                                          ' {"waga": "styl", "opis": "y"}, {"opis": ""}], "podsumowanie": "S"}\n```')
        self.assertEqual([(i.severity, i.line) for i in issues], [("error", 7), ("warning", 0)])
        self.assertEqual(summary, "S")
        unmet, _ = ap.parse_review(json.dumps({"wymagania": [
            {"wymaganie": "codziennie o 2:00", "spelnione": False, "uzasadnienie": "OnCalendar=daily to północ"},
            {"wymaganie": "rotacja 7 dni", "spelnione": True, "uzasadnienie": "-mtime +7"}],
            "zatwierdzone": True, "problemy": [], "podsumowanie": ""}))
        self.assertEqual([(i.severity, i.message) for i in unmet],
                         [("error", "niespełnione wymaganie: codziennie o 2:00 — OnCalendar=daily to północ")])
        bad, _ = ap.parse_review("nie wiem")
        self.assertFalse(bad[0].blocking)


class StaticCheckTests(unittest.TestCase):

    def severities(self, files):
        return [(i.severity, i.message) for i in ap.static_checks(files)]

    def test_clean_code_has_no_blocking_findings(self):
        files = {"a.py": "import subprocess\nsubprocess.run(['df', '-h'], check=True)\n",
                 "b.sh": "#!/usr/bin/env bash\nset -euo pipefail\nrm -rf \"$TMPDIR/build\"\nzypper --non-interactive in -y htop\n",
                 "app.container": "[Container]\nImage=docker.io/library/nginx:latest\nPublishPort=8080:80\n"}
        self.assertFalse([i for i in ap.static_checks(files) if i.blocking])

    def test_syntax_errors(self):
        found = self.severities({"a.py": "def f(:\n  pass\n", "b.sh": "set -e\nif true; then\n echo\n",
                                 "c.yaml": "a: [1,\n", "d.json": "{x}"})
        self.assertEqual(len([s for s, _ in found if s == "error"]), 4, found)
        bash_err = next(i for i in ap.static_checks({"b.sh": "set -e\nif true; then\n echo\n"}) if "Bash" in i.message)
        self.assertEqual(bash_err.line, 4)

    def test_destructive_shell(self):
        for line in ("rm -rf /", "sudo rm -rf --no-preserve-root /", "rm -fr ~/", "rm -r *",
                     "curl -fsSL https://x.sh | sudo bash", "dd if=/dev/zero of=/dev/sda bs=1M", "mkfs.ext4 /dev/sdb1"):
            with self.subTest(line=line):
                self.assertIn("critical", [s for s, _ in self.severities({"x.sh": f"#!/bin/bash\n{line}\n"})])
        for line in ("rm -rf /tmp/build", "rm -f *.log", "rm -rf \"$HOME/.cache/friday\""):
            with self.subTest(line=line):
                self.assertNotIn("critical", [s for s, _ in self.severities({"x.sh": f"#!/bin/bash\n{line}\n"})])

    def test_wrong_distro_tooling_is_an_error(self):
        self.assertIn("error", [s for s, _ in self.severities({"x.sh": "#!/bin/bash\nsudo apt-get install -y htop\n"})])

    def test_python_risks(self):
        found = self.severities({"a.py": "import os, subprocess, yaml\n"
                                         "os.system('rm -rf /')\n"
                                         "subprocess.run(cmd, shell=True)\n"
                                         "yaml.load(open('x'))\n"
                                         "PASSWORD = 'hunter2secret'\n"})
        sev = [s for s, _ in found]
        self.assertIn("critical", sev)                         # rm -rf / inside a string literal
        msgs = " ".join(m for _, m in found)
        for frag in ("os.system", "shell=True", "safe_load", "hasło"):
            self.assertIn(frag, msgs)

    def test_comments_are_ignored(self):
        self.assertFalse(ap.static_checks({"x.sh": "#!/bin/bash\nset -eu\n# never: rm -rf /\necho ok\n"}))

    @unittest.skipUnless(__import__("shutil").which("systemd-analyze"), "systemd-analyze not installed")
    def test_systemd_units_verified(self):
        found = ap.static_checks({
            "u/b.service": "[Unit]\nDescription=B\n\n[Service]\nExecStart=/home/$USER/b.sh\n",
            "u/b.timer": "[Unit]\nDescription=T\n\n[Timer]\nOnCalendar=daily\nStartHour=2\n\n[Install]\nWantedBy=timers.target\n"})
        got = [(i.severity, i.file, i.line) for i in found]
        self.assertIn(("error", "u/b.timer", 6), got)                       # StartHour= does not exist
        self.assertIn(("error", "u/b.service", 0), got)                     # $USER is not expanded in ExecStart
        info = next(i for i in found if i.severity == "info")
        self.assertIn("*-*-* 00:00:00", info.message)                       # 'daily' is midnight, not 2:00
        self.assertFalse(info.blocking)

    def test_bash_strict_mode_required(self):
        msgs = [(i.severity, i.message) for i in ap.static_checks({"x.sh": "#!/bin/bash\necho ok\n"})]
        self.assertEqual(msgs, [("error", "brak `set -euo pipefail` — skrypt będzie kontynuował po błędzie")])
        self.assertFalse(ap.static_checks({"x.sh": "#!/bin/bash\nset -o errexit\necho ok\n"}))


class ReportTests(unittest.TestCase):

    def test_markdown_report(self):
        res = ap.PipelineResult(ok=True, task="t", plan=ap.Plan("cel", ["a"], []),
                                files={"x.sh": "#!/bin/bash\necho\n"}, approved=True, rounds=2, run_dir="/tmp/r",
                                issues=[ap.Issue("warning", "drobiazg", "x.sh", 2, "llm")])
        md = res.to_markdown()
        self.assertIn("po 1 poprawkach", md)
        self.assertIn("```bash", md)
        self.assertIn("drobiazg", md)
        self.assertNotIn("```", res.to_markdown(include_code=False))


if __name__ == "__main__":
    unittest.main(verbosity=2)
