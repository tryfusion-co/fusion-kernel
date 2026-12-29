#!/usr/bin/env python3
"""mirror/pull.py against a web server on this machine that plays GitHub, and a stand-in for cosign."""
import contextlib, fcntl, http.server, io, json, os, pathlib, re, resource, shutil, subprocess, sys, threading
sys.dont_write_bytecode = True
import fakes as f
from fakes import R, SLUG, T, kit, ok, sha

app = T / "app"     # as mirror/install.sh lays it out
app.mkdir()
for x in ("mirror/pull.py", "ci/kit.py"):
    shutil.copy(R / x, app)
pull = f.load(app / "pull.py")
V1, V2, V10 = "7.3.11-fusion1", "7.3.11-fusion2", "7.3.11-fusion10"
N1, N2 = kit.Names(V1, "amd64"), kit.Names(V2, "amd64")


class GitHub:
    """The releases, as {tag: {"files": {name: bytes}, ...}}."""
    def __init__(self):
        self.rel, self.cut, self.asked, self.hold, self.gone = {}, set(), [], None, None
        hub = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_GET(self):
                hub.asked.append(self.path)
                if hub.hold and self.path.endswith(".deb"):
                    hub.hold[0].set()
                    hub.hold[1].wait(30)
                if hub.gone:
                    return self.send_error(hub.gone)
                if m := re.fullmatch(rf"/repos/{SLUG}/releases\?per_page=100&page=(\d+)", self.path):
                    n = int(m[1])
                    body = json.dumps([hub.entry(t) for t in hub.rel][100 * n - 100:100 * n]).encode()
                elif (m := re.fullmatch(rf"/{SLUG}/releases/download/([^/]+)/([^/]+)", self.path)) and m[2] in hub.rel.get(m[1], {"files": {}})["files"]:
                    body = hub.rel[m[1]]["files"][m[2]]
                else:
                    return self.send_error(404)
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[:len(body) // 2] if self.path.rsplit("/", 1)[-1] in hub.cut else body)
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def entry(self, tag):
        r = self.rel[tag]
        return {"tag_name": tag, "draft": r.get("draft", False), "prerelease": r.get("pre", False),
                "assets": [{"name": n, "size": r.get("sizes", {}).get(n, len(b)), "state": r.get("state", {}).get(n, "uploaded"),
                            "digest": r.get("digests", {}).get(n, "sha256:" + sha(b))} for n, b in r["files"].items()]} | r.get("strange", {})

    def put(self, files, krel, arch="amd64"):
        self.rel.setdefault(f"k{krel}-{arch}", {"files": {}})["files"].update(files)

    def approve(self, krel, arch="amd64", **k):
        self.put(f.approved(krel, arch, **k), krel, arch)


def go(home, root, port):
    """One run of the puller; returns its exit code."""
    pull.HOME, pull.COSIGN_SHA256 = home, sha(f.COSIGN.encode())
    pull.API = pull.WEB = f"http://127.0.0.1:{port}"
    try:
        return pull.main(SLUG, str(root))
    except pull.FAILURES as e:
        print(str(e))
        return 1


class Case:
    """One server folder and one GitHub."""
    n = 0

    def __init__(self, *kits):
        Case.n += 1
        self.home, self.root = T / f"home{Case.n}", T / f"srv{Case.n}"
        self.home.mkdir()
        self.root.mkdir()
        (self.root / "README.txt").write_text("not ours")
        f.cosign(self.home)
        self.hub, self.said = GitHub(), ""
        for k in kits:
            self.hub.approve(k)

    def pull(self):
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                return go(self.home, self.root, self.hub.server.server_port)
        finally:
            self.said = out.getvalue()

    def files(self):
        return sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*") if p.is_file() and p.name != "README.txt")

    def inodes(self):
        return {x: (self.root / x).stat().st_ino for x in self.files()}

    def latest(self, arch="amd64"):
        p = self.root / f"LATEST-{arch}"
        return p.read_text().strip() if p.exists() else None

    def clean(self):
        return not (self.home / "incoming").exists()


def refused(name, spoil, why):
    """A good older kit and a spoiled newer one: the good one comes, nothing of the other shows."""
    c = Case(V1, V2)
    spoil(c.hub, c.hub.rel[N2.tag]["files"])
    rc = c.pull()
    ok((rc, (c.root / V2).exists(), c.latest(), c.clean()), (1, False, V1, True), name)
    ok(why in c.said, True, f"{name}: says why ({c.said.strip()[-300:]})")
    return c


def good_way():
    c = Case(V1)
    ok(c.pull(), 0, "first kit")
    want = sorted(f"{V1}/amd64/{x}" for x in N1.all(True))
    ok(c.files(), want + ["LATEST-amd64"], "the kit with its source")
    ok(all((c.root / x).read_bytes() == c.hub.rel[N1.tag]["files"][x.rsplit("/", 1)[1]] for x in want), True, "same bytes")
    mode = lambda p: oct((c.root / p).stat().st_mode & 0o777)
    ok({mode(p) for p in (V1, V1 + "/amd64")} | {mode(x) for x in want}, {"0o755", "0o444"}, "all may read")
    ok((c.latest(), c.latest("arm64"), c.clean()), (V1, None, True), "LATEST for amd64 only")
    before = c.inodes()
    c.hub.asked.clear()
    ok((c.pull(), len(c.hub.asked), c.inodes()), (0, 1, before), "again: one question, no change")
    c.hub.approve(V1, "arm64")
    ok((c.pull(), c.latest("arm64"), len(c.files())), (0, V1, 30), "arm64 comes later, from its own release, beside it")
    ok({x: i for x, i in c.inodes().items() if "arm64" not in x}, before, "and amd64 stays as it was")


def after():
    """What is published stays as it is, and GitHub is held to it: every file, not one."""
    c = Case(V1)
    ok(c.pull(), 0, "a kit to watch")
    before, r = c.inodes(), c.hub.rel[N1.tag]
    good = dict(r["files"])
    for x in N1.all(True):
        r["files"] = good | {x: good[x][:-1] + b"X"}
        ok((c.pull(), f"GitHub has another {x} now" in c.said, c.inodes()), (1, True, before), f"{x} was changed")
        r["files"] = {q: b for q, b in good.items() if q != x}
        ok((c.pull(), f"no longer shows {x}" in c.said, c.inodes()), (1, True, before), f"{x} was removed")
    r["files"] = good
    r["digests"] = {x: None for x in good}
    ok(c.pull(), 0, "GitHub gives no digests: sizes fit")
    r["sizes"] = {N1.image: 1}
    ok((c.pull(), f"another {N1.image}" in c.said), (1, True), "no digest, another size")
    del r["digests"], r["sizes"]
    r["draft"] = True
    ok((c.pull(), "no longer shows" in c.said, c.inodes()), (1, True, before), "the release was hidden")
    del c.hub.rel[N1.tag]
    c.hub.approve(V2)
    ok((c.pull(), "no longer shows" in c.said, c.latest(), {x: i for x, i in c.inodes().items() if V1 in x}),
       (1, True, V2, {x: i for x, i in before.items() if V1 in x}), "the release was removed: ours stays, the next kit still comes")
    c = Case(V1)
    c.pull()
    before = c.inodes()
    for code in (403, 404, 429, 500, 503):
        c.hub.gone = code
        ok((c.pull(), f"/repos/o/r/releases?per_page=100&page=1: HTTP Error {code}" in c.said, c.inodes(), c.clean()), (1, True, before, True), f"GitHub says {code}: nothing changes")


def latest():
    c = Case(V10)
    ok((c.pull(), c.latest()), (0, V10), "fusion10")
    c.hub.approve(V2)
    ok((c.pull(), c.latest(), (c.root / V2).exists()), (0, V10, True), "an older kit comes too, LATEST does not go back")
    p = c.root / "LATEST-amd64"
    p.write_text("7.3.12-fusion1\n")
    ok((c.pull(), c.latest()), (0, "7.3.12-fusion1"), "LATEST never goes back")
    p.write_text("what?\n")
    ok((c.pull(), c.latest(), "LATEST-amd64 says 'what?'" in c.said), (1, "what?", True), "a strange LATEST is left alone")
    p.unlink()
    (c.root / "old").write_text(V1 + "\n")
    p.symlink_to("old")
    ok((c.pull(), p.is_symlink(), "is not a plain file" in c.said), (1, True, True), "a LATEST that is a link is left alone")
    p.unlink()
    ok((c.pull(), c.latest()), (0, V10), "a run that died before LATEST is made good")
    # The same, but the published kit is no longer what it was: LATEST goes to the newest that is
    def spoil_all(name, spoil, why):
        c = Case(V1, V2)
        c.pull()
        d = c.root / V2 / "amd64"
        d.chmod(0o755)
        for x in d.iterdir():
            x.chmod(0o644)
        spoil(d)
        (c.root / "LATEST-amd64").unlink()
        rc = c.pull()
        ok((rc, c.latest(), f"LATEST-amd64 does not move to {V2}: {why}" in c.said), (1, V1, True), f"{name}: LATEST ({c.said[-300:]})")
        (c.root / "LATEST-amd64").write_text(V2 + "\n")
        c.pull()
        ok("does not move" in c.said, False, f"{name}: no question when LATEST need not move")

    def only_list(d):
        for x in d.iterdir():
            if x.name != N2.kit_list:
                x.unlink()

    def link(x):
        (x.parent.parent / "aside").write_bytes(x.read_bytes())
        x.unlink()
        x.symlink_to("../aside")
    for x in N2.all(True):
        spoil_all(f"no {x}", lambda d: (d / x).unlink() if x != N2.kit_list else (d / N2.build_list).unlink(), "the published folder does not hold")
        spoil_all(f"{x} is a link", lambda d: link(d / x), f"{x} is not a plain file")
        spoil_all(f"other bytes in {x}, same size", lambda d: (d / x).write_bytes((d / x).read_bytes()[:-2] + b"X\n"), "")
    spoil_all("only the list", only_list, "the published folder does not hold")
    spoil_all("only an empty list", lambda d: (only_list(d), (d / N2.kit_list).write_text("")), "the published folder does not hold")
    spoil_all("a file more", lambda d: (d / "more").write_text(""), "the published folder does not hold")
    c = Case("7.3.9-fusion1")
    c.pull()
    for new in (V2, V10):
        c.hub.approve(new)
        ok((c.pull(), c.latest()), (0, new), f"{new} is newer, by number and not by letter")
    # Things that look like a kit
    c = Case(V1)
    ok(c.pull(), 0, "a kit")
    (c.root / "7.3.99-fusion1/amd64").mkdir(parents=True)
    (c.root / "7.3.98-fusion1").symlink_to(c.root / V1)
    (c.root / "7.3.97-fusion1").mkdir()
    (c.root / "7.3.97-fusion1/amd64").symlink_to(c.root / V1 / "amd64")
    ok((c.pull(), c.latest()), (0, V1), "an empty folder and links do not move LATEST")
    (c.root / "LATEST-amd64").unlink()
    ok((c.pull(), c.latest()), (0, V1), "nor make a new one")
    for name, place in {"a dead link": lambda p: p.symlink_to("/nowhere"), "a file": lambda p: p.write_text(""), "an empty folder": lambda p: p.mkdir()}.items():
        c = Case(V1)
        (c.root / V1).mkdir()
        place(c.root / V1 / "amd64")
        ok((c.pull(), len(c.hub.asked), "something that is no kit has its place" in c.said, c.latest()), (1, 1, True, None), f"{name} in the kit's place: nothing is fetched")
    c = Case(V1)
    (c.root / "elsewhere").mkdir()
    (c.root / V1).symlink_to("elsewhere")
    ok((c.pull(), len(c.hub.asked), os.listdir(c.root / "elsewhere")), (1, 1, []), "a link in the release's place")

    c, real = Case(V1), os.rename
    try:
        def seen(a, b):
            ok((c.latest(), sorted(os.listdir(a))), (None, sorted(N1.all(True))), "the kit is whole before it shows, LATEST comes after")
            real(a, b)
        os.rename = seen
        ok(c.pull(), 0, "one rename")

        def full(a, b): raise OSError(28, "No space left on device")
        os.rename = full
        c.hub.approve(V2)
        ok((c.pull(), c.latest(), c.clean(), (c.root / V2).exists()), (1, V1, True, False), "the rename fails: nothing is left, LATEST stays")
    finally:
        os.rename = real
    ok((c.pull(), c.latest()), (0, V2), "the next run makes it good")


def bad_kits():
    swap = lambda name, a, b: lambda h, x: x.update({name: x[name].replace(a, b, 1)})
    refused("the kit's list was changed", lambda h, x: x.update({N2.kit_list: b"0" * 64 + x[N2.kit_list][64:]}), f"{N2.kit_list} is not signed by")
    refused("bad signature", swap(N2.kit_list + ".bundle", b'"sha": "', b'"sha": "0'), f"{N2.kit_list} is not signed by")
    refused("bad signature on the build list", swap(N2.build_list + ".bundle", b'"sha": "', b'"sha": "0'), f"{N2.build_list} is not signed by")
    refused("another repo's signature", swap(N2.kit_list + ".bundle", b"/o/r/", b"/x/r/"), "is not signed by")
    for x in sorted((N2.build | N2.kit) - {N2.built, N2.released}):
        refused(f"another {x}", lambda h, fs: fs.update({x: fs[x][:-1] + b"X"}), f"{x} does not match")
    refused("other facts under a signed name", swap(N2.released, b"STRESS_RUN=3f", b"STRESS_RUN=4f"), f"{N2.released} does not match")
    for tag in (N1.tag, f"k{V2}-arm64", f"k{V2}"):
        refused(f"signed on the tag {tag}", lambda h, x: h.approve(V2, by=f"approve.yml@refs/tags/{tag}"), "is not signed by")
    refused("signed on a branch", lambda h, x: h.approve(V2, by="approve.yml@refs/heads/main"), "is not signed by")
    refused("a candidate's signature under the kit's name", lambda h, x: h.approve(V2, by="build.yml@refs/heads/main"), "is not signed by")
    refused("facts of another kernel", lambda h, x: h.approve(V2, KREL=V1), "KREL is")
    refused("facts of the other architecture", lambda h, x: h.approve(V2, ARCH="arm64"), "ARCH is")
    refused("facts of another commit", lambda h, x: h.approve(V2, COMMIT="d" * 40), "COMMIT is")
    # Two good lists that do not belong together (tests/kit-test.py has more of these)
    refused("the build of another kernel, whole and signed", lambda h, x: x.update(f.candidate(V1, "amd64")), "is of 7.3.11-fusion1")

    def second_build(h, x):
        new = dict(x) | {N2.image: b"second build"}
        f.seal(new, N2.build_list, N2.build, "build.yml@refs/heads/main")
        x.update(new)
    refused("a second build of the same commit", second_build, "the approved image is not the image that was built")

    def no_source(h, x):
        f.seal(x, N2.build_list, N2.build - {N2.source}, "build.yml@refs/heads/main")
        del x[N2.source]
    refused("a build list without the source", no_source, f"does not name {N2.source}")
    for x in N2.all(True)[:-1]:
        refused(f"no {x} in the release", lambda h, fs: fs.pop(x), f"the release has no {x}")
    refused("another name for the kernel", lambda h, x: h.rel.update({"k7.3.11-fusion3-amd64": h.rel.pop(N2.tag)}), "is of 7.3.11-fusion2")


def candidates():
    for name, spoil in {"a prerelease": lambda r: r.update(pre=True), "a draft": lambda r: r.update(draft=True)}.items():
        c = Case(V1)
        spoil(c.hub.rel[N1.tag])
        ok((c.pull(), c.files(), len(c.hub.asked)), (0, [], 1), name + ": not looked at")
    refused("a file that is not up", lambda h, x: h.rel[N2.tag].update(state={N2.image: "starter"}), f"the release has no {N2.image}")
    c = Case()
    for tag in (V1, "k" + V1, N1.tag[1:], "k" + N1.tag, f"k{V1}-mips", "x" + N1.tag, "k7.3.11-igcfix4-amd64", "k../x-fusion1-amd64", f"{N1.tag}-rc", f"{N1.tag}\n", "k-amd64", ""):
        c.hub.rel[tag] = {"files": {"SHA256SUMS-amd64": b"", "SHA256SUMS-amd64.bundle": b""}}
    ok((c.pull(), c.files(), len(c.hub.asked)), (0, [], 1), "tags that are not k<KREL>-<ARCH>: not looked at")
    c = Case()
    for i in range(1, 101):
        c.hub.rel[f"x{i}"] = {"files": {}}
    c.hub.approve(V1)
    ok((c.pull(), c.latest()), (0, V1), "a kit on the second page")
    for strange in ({"assets": None}, {"tag_name": None}, {"assets": [{}]}, {"assets": ["x"]}):
        c = Case(V2, V1)
        c.hub.rel[N2.tag]["strange"] = strange
        ok((c.pull(), c.latest(), "in a way we do not know" in c.said), (1, V1, True), f"GitHub says {strange}: the other release still comes")


def downloads():
    for x in (N1.image, N1.kit_list, N1.kit_list + ".bundle", N1.build_list, N1.built, N1.released, "linux-7.3.11.tar.xz"):
        c = Case(V1)
        c.hub.cut = {x}
        ok((c.pull(), c.files(), c.clean()), (1, [], True), f"{x} cut short")
        c.hub.cut = set()
        ok((c.pull(), c.latest()), (0, V1), f"{x}: whole the next time")
    c = Case(V1)
    c.hub.cut = {"releases?per_page=100&page=1"}
    ok((c.pull(), c.files()), (1, []), "the list of releases cut short")
    refused("longer than GitHub said", lambda h, x: h.rel[N2.tag].update(sizes={N2.image: 10}), "larger than it should be")
    refused("a file Cloudflare would not cache", lambda h, x: h.rel[N2.tag].update(sizes={"linux-7.3.11.tar.xz": kit.MAX_FILE + 1}), f"linux-7.3.11.tar.xz is over {kit.MAX_FILE} bytes")
    for x in N2.small():
        c = refused(f"{x} is huge", lambda h, fs: h.rel[N2.tag].update(sizes={x: kit.MAX_SMALL + 1}), f"{x} is over {kit.MAX_SMALL} bytes")
        ok(any(q.endswith(f"{N2.tag}/{x}") for q in c.hub.asked), False, f"{x} is huge: not fetched")


def two_at_once():
    c = Case(V1)
    c.hub.hold = (threading.Event(), threading.Event())
    first = []
    t = threading.Thread(target=lambda: first.append(c.pull()))
    t.start()
    c.hub.hold[0].wait(30)
    asked = len(c.hub.asked)
    # Another process, as on the server
    second = subprocess.run([sys.executable, "-B", __file__, "--pull", c.home, c.root, str(c.hub.server.server_port)], capture_output=True, text=True, cwd=R / "tests")
    state = (len(c.hub.asked), (c.home / "incoming").exists(), c.files())
    c.hub.hold[1].set()
    t.join()
    ok((second.returncode, second.stdout), (0, "pull: another run is at work\n"), f"a second run steps aside ({second.stderr[-200:]})")
    ok(state, (asked, True, []), "and touches nothing")
    ok((first, c.latest()), ([0], V1), "the first run ends well")
    c = Case(V1)
    f.write({N1.image: b"half"}, c.home / f"incoming/{V1}-amd64")
    ok((c.pull(), c.latest(), c.clean()), (0, V1, True), "what a killed run left behind is swept")


def full_disk():
    c, usage = Case(V1), shutil.disk_usage
    try:
        shutil.disk_usage = lambda p: usage(p)._replace(free=pull.KEEP_FREE - 1)
        ok((c.pull(), c.files(), c.clean(), "the disk is too full" in c.said, c.hub.asked), (1, [], True, True, []), "too little room: GitHub is not even asked")
        # The disk fills while the kit comes: each download is asked for only when the reserve stays whole after it
        def after(n, left):
            """10 TB free until GitHub was asked n times, then `left` over the reserve."""
            c.hub.asked.clear()
            shutil.disk_usage = lambda p: usage(p)._replace(free=pull.KEEP_FREE + left if len(c.hub.asked) >= n else 10 ** 13)
            return c.pull(), len(c.hub.asked), c.files(), c.clean(), "the disk is too full" in c.said
        for n, left, name in ((0, pull.MAX_PAGE - 1, "a page of releases"), (1, 1, "the first small file"), (4, 1, "a small file"), (9, 1, "a large file"), (14, 1, "the last file")):
            ok(after(n, left), (1, n, [], True, True), f"room, but not for {name}: not asked for")
        ok(after(7, max(map(len, c.hub.rel[N1.tag]["files"].values()))), (1, 7, [], True, True), "room for each file but not for all: no large file is fetched")
        shutil.disk_usage = lambda p: usage(p)._replace(free=10 ** 13)
        c.hub.rel[N1.tag]["files"]["pad"] = b""
        soft = resource.getrlimit(resource.RLIMIT_FSIZE)
        resource.setrlimit(resource.RLIMIT_FSIZE, (7000, soft[1]))   # a write fails half way
        try:
            got = c.pull()
        finally:
            resource.setrlimit(resource.RLIMIT_FSIZE, soft)
        ok((got, c.files(), c.clean(), "OSError" in c.said), (1, [], True, True), f"no room half way: nothing shows ({c.said[-200:]})")
        ok((c.pull(), c.latest()), (0, V1), "room again: the kit comes")
    finally:
        shutil.disk_usage = usage


def itself():
    pin = re.search(r"SHA=([0-9a-f]{64})", (R / "ci/get-cosign.sh").read_text())[1]
    ok(re.search(r'(?m)^COSIGN_SHA256 = "([0-9a-f]{64})"', (R / "mirror/pull.py").read_text())[1], pin, "one pin for cosign")
    c = Case(V1)
    (c.home / "cosign").write_text(f.COSIGN + "#")
    ok((c.pull(), c.files(), len(c.hub.asked), "not the pinned one" in c.said), (1, [], 0, True), "another cosign")
    c.root = pathlib.Path("/proc")
    (c.home / "cosign").write_text(f.COSIGN)
    ok((c.pull(), "not on one disk" in c.said), (1, True), "folder on another disk")
    keys = {l.split("=")[0] for l in (R / "mirror/kernel-pull.service").read_text().split("[Service]")[1].splitlines() if l and l[0] not in "#["}
    ok(keys, {"Type", "EnvironmentFile", "ExecStart", "TimeoutStartSec", "Nice", "NoNewPrivileges", "MemoryMax"},
       "the unit has only settings that make no mount: a rename cannot cross one")

    # mirror/install.sh, with stand-ins for systemctl and the download
    src, home, fake = T / "src", T / "user", T / "fakebin"
    shutil.copytree(R / "mirror", src / "mirror")
    (src / "ci").mkdir()
    shutil.copy(R / "ci/kit.py", src / "ci")
    fake.mkdir()
    home.mkdir()
    (fake / "systemctl").write_text(f'#!/bin/sh\necho "$*" >> {T}/systemctl\n')
    pin_to = lambda b: (src / "mirror/pull.py").write_text((R / "mirror/pull.py").read_text().replace(pin, sha(b)))
    get = lambda b: (src / "ci/get-cosign.sh").write_text(f"#!/bin/sh\nprintf {b.decode()} > $1\n")
    get(b"one")
    for x in (fake / "systemctl", src / "ci/get-cosign.sh"):
        x.chmod(0o755)
    install = lambda: f.sh(src / "mirror/install.sh", HOME=home, PATH=f"{fake}:{os.environ['PATH']}")
    d = home / "kernel-pull"
    pin_to(b"one")
    ok((install(), (d / "cosign").read_text()), (0, "one"), f"install ({f.said()[-200:]})")
    ok(sorted(x.name for x in d.iterdir()), ["cosign", "kit.py", "lock", "pull.py"], "what is in the folder")
    ok((d.stat().st_mode & 0o777, (d / "kit.py").read_bytes() == (R / "ci/kit.py").read_bytes(), (d / "pull.py").read_bytes() == (src / "mirror/pull.py").read_bytes()),
       (0o700, True, True), "the folder is private and holds our files")
    with open(d / "lock") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        p = subprocess.Popen([src / "mirror/install.sh"], env=os.environ | {"HOME": str(home), "PATH": f"{fake}:{os.environ['PATH']}"}, stdout=subprocess.DEVNULL)
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.wait(1)
        ok(p.returncode, None, "install waits for a run that is at work")
    ok(p.wait(30), 0, "and goes on after it")
    ok(re.findall(r"enable |start|enable$", (T / "systemctl").read_text().replace("is-enabled", "")), [], "nothing is started or enabled")
    old = (d / "pull.py").read_bytes()
    pin_to(b"two")
    ok((install(), (d / "cosign").read_text(), (d / "pull.py").read_bytes() == old), (1, "one", True), "a download that does not fit the pin changes nothing")
    get(b"two")
    ok((install(), (d / "cosign").read_text()), (0, "two"), "a new pin")


def main():
    for part in (good_way, after, latest, bad_kits, candidates, downloads, two_at_once, full_disk, itself):
        part()


if sys.argv[1:2] == ["--pull"]:
    rc = go(pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3]), int(sys.argv[4]))
    shutil.rmtree(T)
    sys.exit(rc)
f.run(main)
