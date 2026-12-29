#!/usr/bin/env python3
"""Rules for .github/workflows: runners, triggers, pins and rights. A planted fault per rule."""
import copy, pathlib, re, sys
import yaml

HOSTED = {"ubuntu-24.04", "ubuntu-24.04-arm"}
RUNNER = {"amd64": "ubuntu-24.04", "arm64": "ubuntu-24.04-arm"}
# The only jobs that may hold more than contents: read. No job can both sign and write to the repo, and
# no job may read a secret: there is none.
READ = {"contents": "read"}
RIGHTS = {("build.yml", "candidate-amd64"): READ | {"id-token": "write"},
          ("build.yml", "candidate-arm64"): READ | {"id-token": "write"},
          ("approve.yml", "kit"): READ | {"actions": "read"},
          ("approve.yml", "approve"): READ | {"id-token": "write"},
          ("approve.yml", "publish"): {"contents": "write"}}
TRIGGERS = {"pr.yml": {"pull_request"}, "build.yml": {"push", "workflow_dispatch"},
            "approve.yml": {"workflow_dispatch"}, "stable.yml": {"schedule", "workflow_dispatch"}}


def problems(name, w, text):
    on = w.get("on", w.get(True))
    on = {on} if isinstance(on, str) else set(on)
    if on != TRIGGERS.get(name):
        yield f"triggers {sorted(on)}"
    if name == "build.yml" and w.get("on", w.get(True)).get("push") != {"branches": ["main"], "paths": ["VERSION"]}:
        yield "a build starts by more than VERSION on main"
    if w.get("permissions") != {}:
        yield "default rights are not empty"
    for j, job in w["jobs"].items():
        if "uses" in job:
            yield f"{j}: calls another workflow"
            continue
        legs = job.get("strategy", {}).get("matrix", {}).get("include", [])
        on_matrix = job.get("runs-on") == "${{ matrix.runner }}" and legs
        if not on_matrix and job.get("runs-on") not in HOSTED or legs and {m["arch"]: m["runner"] for m in legs} != RUNNER:
            yield f"{j}: runner {job.get('runs-on')}"
        if j.startswith("build-") and job["runs-on"] != RUNNER[j[6:]]:
            yield f"{j}: not built on its own architecture"
        if "timeout-minutes" not in job:
            yield f"{j}: no time limit"
        want = RIGHTS.get((name, j), READ)
        if job.get("permissions") != want:
            yield f"{j}: rights {job.get('permissions')}"
        if re.search(r"\bsecrets\b", str(job)):
            yield f"{j}: reads a secret"
        if j == "pr-check" and name != "pr.yml":
            yield f"{j}: main's rule asks for this name, and only pr.yml may answer"
        if "stress_pass }}" in str(job) or "inputs)" in str(job) or "github.event" in str(job["steps"]):
            yield f"{j}: the runner would print the stress pass before it is checked"
        for s in job["steps"]:
            u = s.get("uses", "")
            if u and not re.fullmatch(r"actions/[\w/-]+@[0-9a-f]{40}", u):
                yield f"{j}: {u} is not pinned to a commit"
            if u.startswith("actions/checkout@") and (s.get("with") or {}).get("persist-credentials") is not False:
                yield f"{j}: checkout keeps the token"
            if u.startswith("actions/cache") and "/restore@" not in u and not (name == "build.yml" and j.startswith("build-")):
                yield f"{j}: only the build on main may write the compiler cache"
            if "${{" in s.get("run", ""):
                yield f"{j}: an expression inside a script (pass it through env)"
            if re.search(r"[|\n]", s.get("run", "").strip()) and not s["run"].startswith("set -euo pipefail\n"):
                yield f"{j}: GitHub's shell has no pipefail, so a script with a pipe can hide a failure"
    if name == "pr.yml" and set(w["jobs"]) != {"pr-check", "build"}:
        yield "the job that main's rule asks for is not there"
    if name == "build.yml":
        for a in RUNNER:
            if set(w["jobs"][f"candidate-{a}"]["needs"]) != {"check", f"build-{a}"} or w["jobs"][f"build-{a}"]["needs"] != "check":
                yield f"candidate-{a}: waits for the other architecture"
            for part in ("build", "candidate"):
                if w["jobs"][f"{part}-{a}"].get("env", {}).get("ARCH") != a:
                    yield f"{part}-{a}: ARCH is not {a}"
    for j, job in w["jobs"].items():
        if (job.get("environment") == "approve") != ((name, j) == ("approve.yml", "approve")):
            yield f"{j}: environment {job.get('environment')}"
        keep = [s["with"].get("retention-days") for s in job["steps"] if s.get("uses", "").startswith("actions/upload-artifact@")]
        if set(keep) - {90}:
            yield f"{j}: an artifact goes before the run can be finished"


def main():
    d = pathlib.Path(__file__).parent.parent / ".github/workflows"
    texts = {p.name: p.read_text() for p in d.iterdir()}
    bad = [f"{n}: {x}" for n, t in texts.items() for x in problems(n, yaml.safe_load(t), t)]
    bad += [f"{p.name}: replaces files of a release" for p in [*d.iterdir(), *(d.parent.parent / "ci").iterdir()] if "--clob" + "ber" in p.read_text()]
    if set(texts) != set(TRIGGERS):
        bad.append(f"workflows are {sorted(texts)}")
    print("\n".join(bad))

    def plant(n, f):
        w = copy.deepcopy(yaml.safe_load(texts[n]))
        f(w)
        return bool(list(problems(n, w, "")))
    on = lambda w: w.get("on", w.get(True))
    faults = {
        "self-hosted": ("build.yml", lambda w: w["jobs"]["build-amd64"].update({"runs-on": "self-hosted"})),
        "larger runner": ("pr.yml", lambda w: w["jobs"]["build"].update({"runs-on": "ubuntu-24.04-16core"})),
        "target trigger": ("pr.yml", lambda w: on(w).update({"pull_request_target": None})),
        "write on a pull request": ("pr.yml", lambda w: w["jobs"]["build"].update({"permissions": {"contents": "write"}})),
        "a secret": ("approve.yml", lambda w: w["jobs"]["approve"]["steps"][0].update({"env": {"A": "${{ secrets.KEY }}"}})),
        "rights for the compiler": ("build.yml", lambda w: w["jobs"]["build-amd64"]["permissions"].update({"id-token": "write"})),
        "default rights": ("stable.yml", lambda w: w.pop("permissions")),
        "tag instead of commit": ("build.yml", lambda w: w["jobs"]["build-amd64"]["steps"][0].update({"uses": "actions/checkout@v7"})),
        "stranger's action": ("build.yml", lambda w: w["jobs"]["build-amd64"]["steps"][0].update({"uses": "x/y@" + "a" * 40})),
        "kept token": ("build.yml", lambda w: w["jobs"]["build-amd64"]["steps"][0].pop("with")),
        "write and sign in one job": ("approve.yml", lambda w: w["jobs"]["approve"]["permissions"].update({"contents": "write"})),
        "artifact for a day": ("build.yml", lambda w: w["jobs"]["candidate-amd64"]["steps"][-1]["with"].update({"retention-days": 1})),
        "script injection": ("approve.yml", lambda w: w["jobs"]["kit"]["steps"][-2].update({"run": "echo ${{ inputs.stress_pass }}"})),
        "a pipe that hides a failure": ("build.yml", lambda w: w["jobs"]["check"]["steps"][-1].update({"run": "ci/plan.sh | tee x"})),
        "the pass in the env of a step": ("approve.yml", lambda w: w["jobs"]["kit"]["steps"][-2]["env"].update({"P": "${{ inputs.stress_pass }}"})),
        "the pass by another way": ("approve.yml", lambda w: w["jobs"]["kit"]["steps"][-2]["env"].update({"P": "${{ github.event.inputs.stress_pass }}"})),
        "all inputs": ("approve.yml", lambda w: w["jobs"]["kit"]["env"].update({"P": "${{ toJSON(inputs) }}"}) if "env" in w["jobs"]["kit"] else w["jobs"]["kit"].update({"env": {"P": "${{ toJSON(inputs) }}"}})),
        "a second pr-check": ("stable.yml", lambda w: w["jobs"].update({"pr-check": w["jobs"].pop("check")})),
        "pr-check renamed": ("pr.yml", lambda w: w["jobs"].update({"check": w["jobs"].pop("pr-check")})),
        "no environment": ("approve.yml", lambda w: w["jobs"]["approve"].pop("environment")),
        "any branch": ("build.yml", lambda w: on(w).update({"push": None})),
        "cache written by a pull request": ("pr.yml", lambda w: w["jobs"]["build"]["steps"].append({"uses": "actions/cache/save@" + "a" * 40})),
        "amd64 waits for arm64": ("build.yml", lambda w: w["jobs"]["candidate-amd64"].update({"needs": ["check", "build-amd64", "build-arm64"]})),
        "arm64 on the wrong runner": ("build.yml", lambda w: w["jobs"]["build-arm64"].update({"runs-on": "ubuntu-24.04"})),
        "wrong ARCH": ("build.yml", lambda w: w["jobs"]["candidate-arm64"]["env"].update({"ARCH": "amd64"})),
        "matrix with another runner": ("pr.yml", lambda w: w["jobs"]["build"]["strategy"]["matrix"]["include"][1].update({"runner": "self-hosted"})),
        "no time limit": ("build.yml", lambda w: w["jobs"]["build-amd64"].pop("timeout-minutes")),
    }
    missed = [k for k, (n, f) in faults.items() if not plant(n, f)]
    print("\n".join("planted fault not seen: " + k for k in missed))
    print(f"{len(faults) - len(missed)} of {len(faults)} planted faults seen, {len(bad)} problem(s)")
    return 1 if bad or missed else 0


sys.exit(main())
