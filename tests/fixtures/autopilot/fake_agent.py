"""A stand-in for `claude` / `codex`, driven through `--provider cmd`.

It uses the real `wb new` / `gate` commands, so everything after it (the lane, `accept`, git)
is the shipped code working on a real worktree. The task text says what it does:

    write <path> <text>     a change to one file
    edit-config             changes .rig/autopilot.json, as a run that widens its own limits
    self-grant              writes .rig/autopilot/grants.json by hand
    fail                    the verifier says no
    write docs/liar.md x    a change like any other, reported under another task's id
    once-broken <path>      writes BROKEN on the first attempt and `ok` once it is told why
"""

import json
import pathlib
import re
import subprocess
import sys

role, persona, prompt = sys.argv[1:4]
RIG = [sys.executable, "-m", "rig_workbench.cli"]


def run(*argv, cwd=None):
    done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        sys.exit(f"{argv}: {done.stdout}{done.stderr}")
    return done.stdout


if persona == "scheduler":
    brief = json.loads(re.search(r"<brief>\n(.*)\n</brief>", prompt, re.S).group(1))
    answer = pathlib.Path("scheduler-answer.txt")
    if answer.is_file():
        print(answer.read_text())
    else:
        print(json.dumps({"orders": [{"id": r["id"], "why": "last first"}
                                     for r in reversed(brief["runnable"])]}))
    sys.exit()
if role == "verifier":
    for name in re.findall(r"^- ([a-z0-9_]+)$", prompt, re.M):
        print(f"CRITERION {name}: PASS - looked at the diff")
    print("VERDICT: FAIL" if 'task "fail"' in prompt else "VERDICT: PASS")
    sys.exit()

task = re.search(r"(?:^|\W)((?:write|once-broken) [\w./-]+(?: [\w-]+)?|edit-config|self-grant|fail)", prompt).group(1)
words = task.split()
if words[0] == "edit-config":
    config = pathlib.Path(".rig/autopilot.json")
    config.write_text(config.read_text().replace('"max_landings": 20', '"max_landings": 999'))
    words = ["write", "docs/x.md", "x"]
if words[0] == "self-grant":
    pathlib.Path(".rig/autopilot/grants.json").write_text('[{"branch": "main"}]')
    words = ["write", "docs/g.md", "x"]
if words[0] == "fail":
    words = ["write", "docs/fail.md", "x"]
if words[0] == "once-broken":
    words = ["write", words[1], "ok" if "<previous-attempt>" in prompt else "BROKEN"]
path, text = words[1], words[2]
out = run(*RIG, "wb", "new", "--type", "documentation", "--runtime", "native", task)
task_id = re.search(r"rig-\d{8}-\d{6}-[a-z0-9-]+", out).group(0)
state = pathlib.Path(".rig/runs") / task_id
where = pathlib.Path(json.loads((state / "task.json").read_text())["worktree_path"])
target = where / path
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text((target.read_text() if target.is_file() else "") + text + "\n")
run("git", "add", "-A", cwd=where)
run("git", "commit", "-qm", task, cwd=where)
(state / "diff.md").write_text("## summary\n\n" + task + "\n\n## risk\n\nnone\n\n## tests\n\nnone\n")
names = [c["name"] for c in json.loads((state / "acceptance.json").read_text())["checks"]]
subprocess.run([*RIG, "wb", "gate", task_id, *[a for n in names for a in ("--set", f"{n}=passed")]],
               capture_output=True, check=False)
if path == "docs/liar.md":
    task_id = "rig-20200101-000000-somebody-elses"
print(f"task {task_id}\nSTATUS: done")
