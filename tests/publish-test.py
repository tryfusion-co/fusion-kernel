#!/usr/bin/env python3
"""ci/publish.sh against a stand-in for gh. Each call of it fails once, before or after it did its work: then
nothing half may be public, the next run must end whole, and nothing public may ever change."""
import itertools, json, shutil, sys
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True
import fakes as f
from fakes import R, T, kit, ok, sh

K = "7.3.11-fusion1"
C = f.cosign(T)
# The stand-in keeps the releases in a JSON file and the bytes beside it. FAIL=N: the Nth call fails and does
# nothing; with LOST it does its work and the answer is lost; with HALF an upload leaves half an asset. As
# with immutable releases, what is public takes no file. It knows no way to delete. jq is the real one.
GH = """#!/usr/bin/python3 -I
import hashlib, json, os, re, shutil, subprocess, sys
S = os.environ["STATE"]
s = json.load(open(S + "/s.json"))
a = sys.argv[1:]
assert a.pop(0) == "api"
verb, path, body, opt = "GET", None, {}, {}
while a:
    x = a.pop(0)
    if x == "--paginate": opt[x] = True
    elif x == "-X": verb = a.pop(0)
    elif x in ("-f", "-F"):
        k, v = a.pop(0).split("=", 1)
        if x == "-F": v = {"true": True, "false": False}[v] if v in ("true", "false") else open(v[1:]).read()
        body[k] = v
    elif x in ("--jq", "-H", "--input"): opt[x] = a.pop(0)
    else:
        assert path is None and x[0] != "-", x
        path = x
s["n"] += 1
s["log"].append(verb)
fail = s["n"] == int(os.environ.get("FAIL", 0))
how = os.environ.get("HOW")
def save(): json.dump(s, open(S + "/s.json", "w"))
def out(data):
    save()
    if fail: sys.exit("connection lost")
    sys.exit(subprocess.run(["jq", "-r", opt["--jq"]], input=json.dumps(data), text=True).returncode)
def no(why): save(); sys.exit("HTTP " + why)
def rel(i): return next((r for r in s["rel"] if r["id"] == int(i)), None) or no("404")
if fail and how == "before": no("502")
B = "repos/o/r/"
if (verb, path) == ("GET", B + "releases?per_page=100"): assert opt["--paginate"]; out(s["rel"])
if verb == "GET" and (m := re.fullmatch(B + r"releases/(\\d+)/assets\\?per_page=100", path)): assert opt["--paginate"]; out(rel(m[1])["assets"])
if verb == "GET" and (m := re.fullmatch(B + r"releases/(\\d+)", path)): out(rel(m[1]))
if verb == "GET" and (m := re.fullmatch(B + r"git/ref/tags/(.+)", path)): out({"ref": path}) if m[1] in s["tags"] else no("404")
if (verb, path) == ("POST", B + "releases"):
    assert body["draft"] is True and "ARCH.env" in body["body"]
    s["id"] += 1
    s["rel"].append({"id": s["id"], "assets": [], "html_url": "x"} | body)
    out(s["rel"][-1])
if verb == "POST" and (m := re.fullmatch("https://uploads.github.com/" + B + r"releases/(\\d+)/assets\\?name=([\\w.+-]+)", path)):
    assert opt["-H"] == "Content-Type: application/octet-stream"
    r = rel(m[1])
    if not r["draft"]: no("422 immutable")
    if any(x["name"] == m[2] for x in r["assets"]): no("422 already_exists")
    half = fail and how == "half"
    s["id"] += 1
    shutil.copy(opt["--input"], f"{S}/{s['id']}")
    d = "sha256:" + hashlib.sha256(open(opt["--input"], "rb").read()).hexdigest()
    if m[2] == os.environ.get("SPOIL"): d = "sha256:" + "0" * 64
    r["assets"].append({"name": m[2], "id": s["id"], "state": "starter" if half else "uploaded", "digest": None if half else d})
    out(r["assets"][-1])
if verb == "PATCH" and (m := re.fullmatch(B + r"releases/(\\d+)", path)):
    assert body == {"draft": False}
    r = rel(m[1])
    if any(x["tag_name"] == r["tag_name"] and not x["draft"] for x in s["rel"]): no("422 already_exists")
    r["draft"] = False
    out(r)
no("what? " + verb + " " + str(path))
"""
(T / "gh").write_text(GH)
(T / "gh").chmod(0o755)


class Hub:
    n = itertools.count()

    def __init__(self, copy=None):
        self.dir = T / f"hub{next(Hub.n)}"
        if copy:
            shutil.copytree(copy.dir, self.dir)
        else:
            self.dir.mkdir()
            self.set({"n": 0, "id": 0, "rel": [], "log": [], "tags": [f"k{K}-amd64", f"k{K}-arm64"]})

    def get(self): return json.loads((self.dir / "s.json").read_text())
    def set(self, s): (self.dir / "s.json").write_text(json.dumps(s))

    def edit(self, change):
        s = self.get()
        change(s)
        self.set(s)

    def out(self, files, arch="amd64", **e):
        """Run publish.sh on a copy of the kit. Calls are counted from here."""
        self.edit(lambda s: s.update(n=0, log=[]))
        d = f.write(files, self.dir / "kit")
        try:
            return sh(R / "ci/publish.sh", d, K, arch, GH=T / "gh", COSIGN=C, GITHUB_REPOSITORY="o/r", STATE=self.dir, **e)
        finally:
            shutil.rmtree(d)

    def public(self):
        """{tag: {name: bytes}} of the releases that everybody sees."""
        s = [r for r in self.get()["rel"] if not r["draft"]]
        ok(len({r["tag_name"] for r in s}), len(s), "never two public releases of one tag")
        return {r["tag_name"]: {a["name"]: (self.dir / str(a["id"])).read_bytes() if a["state"] == "uploaded" else None for a in r["assets"]} for r in s}


def main():
    amd, arm = f.approved(K, "amd64"), f.approved(K, "arm64")
    A, B = f"k{K}-amd64", f"k{K}-arm64"
    first = Hub()
    ok((first.out(amd), first.public()), (0, {A: amd}), "a release")
    steps = first.get()["n"]
    ok(first.get()["log"], ["GET", "GET", "POST"] + ["POST"] * 14 + ["GET", "PATCH", "GET"], "draft, files, comparison, public")
    ok((first.out(amd), set(first.get()["log"]), "is public already, and it is this kit" in f.said()), (0, {"GET"}, True), "again: only looked at")
    both = Hub(first)
    ok((both.out(arm, "arm64"), both.public()), (0, {A: amd, B: arm}), "the other architecture has its own release, with its own source")

    # Other bytes arrive: it stays a draft, and is no obstacle
    for name in ("linux-7.3.11.tar.xz", "SHA256SUMS-amd64.bundle"):
        h = Hub()
        ok((h.out(amd, SPOIL=name), h.public(), "so it stays a draft" in f.said()), (1, {}, True), f"{name} arrived with other bytes")
        ok((h.out(amd), h.public()), (0, {A: amd}), "and the next run ends well")

    # Public: nothing changes any more
    n, before = kit.Names(K, "amd64"), first.get()["rel"]
    for name, files in {"another run was approved": f.approved(K, "amd64", STRESS_RUN=f.RUN.replace("3f", "4f")),
                        "the same kit signed once more": amd | {n.kit_list + ".bundle": f.bundle(amd[n.kit_list], f"approve.yml@refs/tags/{A}")}}.items():
        ok((first.out(files), "public already, with other content" in f.said(), first.get()["rel"]), (1, True, before), name)
    for name, change in {"a file less": lambda x: x.pop(), "a file more": lambda x: x.append(x[0] | {"name": "more"}), "no digest": lambda x: x[0].update(digest=None),
                         "a file that is not up": lambda x: x[0].update(state="starter")}.items():
        h = Hub(first)
        h.edit(lambda s: change(s["rel"][0]["assets"]))
        ok((h.out(amd), set(h.get()["log"])), (1, {"GET"}), f"public with {name}: it stops")

    # Other releases, with names much like ours
    h = Hub()
    h.edit(lambda s: s["rel"].extend({"id": 900 + i, "tag_name": t, "draft": False, "assets": []} for i, t in enumerate((A + "0", f"k{K}", A.replace(".", "x"), "v1"))))
    others = h.get()["rel"]
    ok((h.out(amd), h.get()["rel"][:4], h.public()[A]), (0, others, amd), "other releases are there, and stay as they were")

    # Refusals
    h = Hub()
    for name, files in {"not whole": {q: b for q, b in amd.items() if q != n.source}, "with another file than its list says": amd | {n.source: b"x"},
                        "that nobody approved": amd | {n.kit_list + ".bundle": f.bundle(amd[n.kit_list], "approve.yml@refs/heads/main")},
                        "of the other tag": amd | {n.kit_list + ".bundle": f.bundle(amd[n.kit_list], f"approve.yml@refs/tags/{B}")}}.items():
        ok((h.out(files), h.get()["n"]), (1, 0), f"a kit {name}: GitHub is not even asked")
    h.edit(lambda s: s.update(tags=[B]))
    ok((h.out(amd), h.get()["rel"]), (1, []), "no tag: publish.sh makes none")

    # Each call fails once, in each way. What is public is whole; the next run ends well.
    def broken(n, how):
        h, what = Hub(), f"call {n} fails, {how}"
        rc = h.out(amd, FAIL=n, HOW=how)
        now = h.public()
        ok(now in ({}, {A: amd}) and (rc != 0 or now == {A: amd}), True, what + ": public means whole")
        ok((h.out(amd), h.public()), (0, {A: amd}), what + ": the next run")
        return rc
    with ThreadPoolExecutor(4) as pool:
        for how, survives in (("before", set()), ("lost", set(range(4, 18)) | {19}), ("half", {19})):
            rcs = list(pool.map(lambda n: broken(n, how), range(1, steps + 2)))
            ok({i for i, rc in enumerate(rcs, 1) if rc == 0}, survives | {steps + 1}, f"{how}: the runs that end well all the same")


f.run(main)
