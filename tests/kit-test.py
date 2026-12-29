#!/usr/bin/env python3
"""From a (fake, tiny) build to a candidate to an approved kit: ci/make-candidate.sh, ci/kit.py,
ci/make-kit.py. Then each thing that must be refused. All of it once for each architecture."""
import shutil, subprocess, sys
sys.dont_write_bytecode = True
import fakes as f
from fakes import R, T, kit, ok, sh

K = "7.3.11-fusion1"
C = f.cosign(T)
KIT = R / "ci/kit.py"
BUILD, APPROVE = "build.yml@refs/heads/main", f"approve.yml@refs/tags/k{K}-amd64"


def deb(folder, out, package, arch):
    (folder / "DEBIAN").mkdir(parents=True, exist_ok=True)
    (folder / "DEBIAN/control").write_text(f"Package: {package}\nVersion: {K}\nArchitecture: {arch}\nMaintainer: t <t@localhost>\nDescription: t\n t\n")
    subprocess.run(["dpkg-deb", "--root-owner-group", "-Znone", "-b", folder, out], check=True, stdout=subprocess.DEVNULL)


def both(a):
    n, t, other = kit.Names(K, a), T / a, {"amd64": "arm64", "arm64": "amd64"}[a]
    # A copy of this repo and a build in it
    subprocess.run(["bash", "-c", '. "$0"; newrepo "$1"', R / "tests/lib.sh", t / "r"], check=True)
    git = lambda *x: subprocess.run(["git", "-C", t / "r", *x], check=True, capture_output=True, text=True).stdout.strip()
    commit, b = git("rev-parse", "HEAD"), t / "r/build/7.3.11"
    igc = b / "i/lib/modules" / K / "kernel/drivers/net/ethernet/intel/igc"
    igc.mkdir(parents=True)
    (b / "h/usr").mkdir(parents=True)
    (t / "m.c").write_text("int f(void){return 1;}")
    subprocess.run(["cc", "-c", "-o", t / "m.o", t / "m.c"], check=True)
    subprocess.run(["ld", "-r", f"--build-id=0x{f.IGC_ID}", "-o", igc / "igc.ko", t / "m.o"], check=True)
    subprocess.run(["xz", igc / "igc.ko"], check=True)
    image = lambda arch=a: deb(b / "i", b / n.image, f"linux-image-{K}", arch)
    headers = lambda arch=a: deb(b / "h", b / f"linux-headers-{K}_{K}_{a}.deb", f"linux-headers-{K}", arch)
    image()
    headers()
    (b / "linux-7.3.11.tar.xz").write_text("tar\n")
    (b / "linux-7.3.11.tar.sign").write_text("sig\n")
    (b / f"config-{K}").write_text("cfg\n")
    info = b / f"build-info-{K}.txt"
    good = (f"kernel        {K}\narchitecture  {a}\nrepo commit   {commit}\nepoch         1700000000 (2023)\n"
            f"igc build id  {f.IGC_ID}\nfixes         igc-xdp-ring-reset\n")
    info.write_text(good)
    num = iter(range(1000))

    def collect(want=1, name=None, why=None):
        out = t / f"c{next(num)}"
        ok(sh(t / "r/ci/make-candidate.sh", b, out), want, f"{a}: {name}")
        if why:
            ok(why in f.said(), True, f"{a}: {name}: says why ({f.said()[-200:]})")
        return out
    c = collect(0, "collect a build")
    ok((sh(t / "r/ci/make-candidate.sh", b, c), "is not empty" in f.said()), (1, True), f"{a}: a folder that holds something")
    (b / "build-info-old.txt").write_text(good)
    collect(1, "two builds in one folder", "want one build-info file")
    (b / "build-info-old.txt").unlink()
    # A key that got out or stayed, and a search that did not work
    (b / "h/usr/k").write_text("-----BEGIN " + "PRIVATE KEY-----\n")
    headers()
    collect(1, "key inside a package", "a private key in the files above")
    (b / "h/usr/k").unlink()
    headers()
    (b / f"config-{K}").write_text("-----BEGIN RSA " + "PRIVATE KEY-----\n")
    collect(1, "key inside another file", "a private key in the files above")
    (b / f"config-{K}").write_text("cfg\n")
    (b / "certs").mkdir()
    (b / "certs/signing_key.pem").symlink_to("/dev/shm/gone/key.pem")
    collect(0, "the link build.sh leaves is no key")
    (b / "certs/signing_key.pem").unlink()
    (b / "certs/signing_key.pem").write_text("k")
    collect(1, "key left in the tree", "a module key is in the build tree")
    shutil.rmtree(b / "certs")
    (b / "locked").mkdir(mode=0)
    collect(1, "a folder that cannot be searched", "cannot search")
    (b / "locked").rmdir()
    fake = t / "bin"
    fake.mkdir()
    (fake / "grep").write_text("#!/bin/sh\nexit 2\n")
    (fake / "grep").chmod(0o755)
    ok(sh(t / "r/ci/make-candidate.sh", b, t / "cg", PATH=f"{fake}:{f.os.environ['PATH']}"), 1, f"{a}: grep that cannot read")
    # Another commit, a dirty tree, another architecture, facts missing
    git("commit", "-q", "--allow-empty", "-m", "later")
    collect(1, "build of another commit", "not of commit")
    git("reset", "-q", "--hard", "HEAD~1")
    info.write_text(good.replace(commit, commit + " (dirty)"))
    collect(1, "build of a dirty tree", "not of commit")
    for k in ("epoch", "igc build id", "fixes", "architecture"):
        info.write_text("".join(l + "\n" for l in good.splitlines() if not l.startswith(k)))
        collect(1, f"no {k}", f"has no '{k}'")
    info.write_text(good)
    headers(other)
    collect(1, "package of the other architecture", f"is for {other}")
    headers()

    # The signer: exactly the files it knows, its own list, its own source
    def sign(kind, d, want, name, why=None, at=commit, as_=None):
        by = as_ or {"candidate": BUILD, "approved": f"approve.yml@refs/tags/k{K}-{a}"}[kind]
        ok(sh(KIT, "sign", kind, d, K, a, at, COSIGN=C, REPO_SLUG=f.SLUG, FAKE_WHO=f.who(by), FAKE_COMMIT=at), want, f"{a}: {name}")
        if why:
            ok(why in f.said(), True, f"{a}: {name}: says why ({f.said()[-300:]})")

    def but(d, change):
        """A copy of d, changed."""
        x = t / f"x{next(num)}"
        shutil.copytree(d, x, symlinks=True)
        change(x)
        return x
    sign("candidate", c, 1, "this repo's source is missing", f"missing: ['{n.source}']")
    git("archive", f"--prefix=kernel-build-{K}/", "-o", c / n.source, "HEAD")
    listed = subprocess.run(["tar", "-tf", c / n.source], capture_output=True, text=True).stdout
    ok(sum("/patches/0" in l for l in listed.splitlines()), len(list(R.glob("patches/0*.patch"))), f"{a}: the patches are in the source")
    sign("candidate", but(c, lambda x: (x / "linux-7.3.11.tar.xz").unlink()), 1, "no Linux source", "missing: ['linux-7.3.11.tar.xz']")
    sign("candidate", but(c, lambda x: (x / "more").write_text("x")), 1, "a file nobody knows", "not expected: ['more']")
    sign("candidate", but(c, lambda x: (x / n.build_list).write_text("x")), 1, "a list made by the build job", "not expected")
    sign("candidate", but(c, lambda x: ((x / "linux-7.3.11.tar.sign").unlink(), (x / "linux-7.3.11.tar.sign").symlink_to("/etc/passwd"))), 1, "a link", "not a plain file")
    sign("candidate", but(c, lambda x: (x / "linux-7.3.11.tar.sign").write_text("")), 1, "an empty file", "is empty or over")
    sign("candidate", but(c, lambda x: f.os.truncate(x / "linux-7.3.11.tar.xz", kit.MAX_FILE + 1)), 1, "a file too large for the cache", "is empty or over")
    sign("candidate", but(c, lambda x: None), 1, "facts of another commit", "is of commit", at="d" * 40)
    sign("candidate", but(c, lambda x: (x / n.built).write_bytes((x / n.built).read_bytes().replace(K.encode(), b"7.3011-fusion1"))), 1, "facts of another kernel", f"is of 7.3011-fusion1 for {a}")
    sign("candidate", but(c, lambda x: (x / n.built).write_bytes((x / n.built).read_bytes() + f"KREL={K}\n".encode())), 1, "a fact given twice", "line 7 is bad")
    sign("candidate", but(c, lambda x: None), 1, "signed by another workflow", "is not signed by", as_="pr.yml@refs/pull/1/merge")
    sign("candidate", c, 0, "candidate")

    def verify(kind, d, want, name, why=None, *more, slug=f.SLUG, krel=K, arch=a):
        ok(sh(KIT, "verify", kind, d, krel, arch, *more, COSIGN=C, REPO_SLUG=slug), want, f"{a}: {name}")
        if why:
            ok(why in f.said(), True, f"{a}: {name}: says why ({f.said()[-300:]})")
    verify("candidate", c, 0, "candidate: good", None, commit)
    verify("candidate", c, 1, "candidate of another commit", "is of commit", "d" * 40)
    verify("approved", c, 1, "a candidate is no approved kit", "No such file")

    # The kit
    p = dict(arch=a, verdict="CLEAN", mode="patched", kernel=K, igc_build_id=f.IGC_ID, image_sha256=kit.sha256(c / n.image), cycles="5000",
             layout="paired", iface="port0", taint="0", run=f.RUN, evidence_sha256="e" * 64)

    def make(want, name, why=None, text=None, d=c, **change):
        q = p | change
        (t / "pass").write_text(text if text is not None else "".join(f"{k}={v}\n" for k, v in q.items() if v is not None))
        out = t / f"k{next(num)}"
        ok(sh(R / "ci/make-kit.py", d, K, a, t / "pass", out), want, f"{a}: {name}")
        if why:
            ok(why in f.said(), True, f"{a}: {name}: says why ({f.said()[-200:]})")
        if want:
            ok(out.exists(), False, f"{a}: {name}: no kit")
        return out
    k = make(0, "kit")
    ok((sh(R / "ci/make-kit.py", c, K, a, t / "pass", k), "is not empty" in f.said()), (1, True), f"{a}: a kit goes only into an empty folder")
    ok(all((k / x).read_bytes() == (c / x).read_bytes() for x in n.all(False)), True, f"{a}: the candidate's files are as they were")
    facts = kit.facts((k / n.released).read_bytes(), "", kit.KIT_FACTS)
    ok((facts["STRESS_RUN"], facts["STRESS_EVIDENCE_SHA256"]), (f.RUN, "e" * 64), f"{a}: the facts name the run and its evidence")
    mark = subprocess.run(["bash", "-c", f'dpkg-deb --fsys-tarfile "$0" | tar -xO ./usr/lib/fusion/kernel-fixes/{K}', k / n.marker], capture_output=True, text=True).stdout
    ko = igc / "igc.ko.xz"
    ok(mark, f"# Fixes carried by the Fusion kernel {K}. Read by our box software.\nkernel={K}\narch={a}\nfix=igc-xdp-ring-reset\n"
             f"igc=/{ko.relative_to(b / 'i')} sha256={kit.sha256(ko)}\nigc_build_id={f.IGC_ID}\nstress_run={f.RUN} cycles=5000 layout=paired\n", f"{a}: the marker")
    field = lambda x: subprocess.run(["dpkg-deb", "-f", k / n.marker, x], capture_output=True, text=True).stdout.strip()
    ok((field("Package"), field("Architecture"), field("Depends")), (f"linux-fusion-fixes-{K}", a, f"linux-image-{K} (= {K})"), f"{a}: the marker package")
    ok(kit.sha256(make(0, "kit again", text="\r\n".join(f"{x}={y}" for x, y in p.items()) + "\r\n\r\n") / n.marker), kit.sha256(k / n.marker), f"{a}: the same marker each time")
    for x in p:
        make(1, f"pass without {x}", f"stress pass: no {x}", **{x: None})
    for x, y in dict(arch=other, verdict="HIT", mode="control", kernel="7.3.11-fusion2", igc_build_id="0" * 40, image_sha256="0" * 64, layout="unpaired", taint="512").items():
        make(1, f"pass with {x}={y}", f"stress pass: {x} is not ", **{x: y})
    make(1, "too short", "from 5000 up", cycles="4999")
    make(1, "no number", "from 5000 up", cycles="many")
    make(1, "no hash", "is not a sha256", evidence_sha256="see-the-wiki")
    # The log is public: nothing that is refused may show in it
    for x in p:
        for bad in ("lab7-host", "$(lab7)\u00e9"):
            make(1, f"{x}={bad}", "stress pass", **{x: bad})
            ok("lab7" in f.said(), False, f"{a}: {x}={bad} is not shown ({f.said()[-200:]})")
    for bad in ("run1", "r1-2026", f.RUN.upper(), f.RUN.replace("-4e6f", "-1e6f"), f.RUN + "0", "a0b1c2d3e4f5"):
        make(1, f"run {bad}", "not a random UUID", run=bad)
    for bad in ("eth1", "enxa0b1c2d3e4f5", "port", "port10", "xport1"):
        make(1, f"iface {bad}", "not an alias", iface=bad)
    make(1, "a key nobody knows", "line 13 is bad", more="1")
    make(1, "a key twice", "line 13 is bad", text="".join(f"{x}={y}\n" for x, y in p.items()) + "cycles=9\n")
    make(1, "empty pass", "stress pass", text="")
    make(1, "a changed candidate", "does not match", d=but(c, lambda x: (x / n.image).write_bytes((x / n.image).read_bytes() + b"x")))

    def other_igc(x):
        fs = {q.name: q.read_bytes() for q in x.iterdir()}
        fs[n.built] = fs[n.built].replace(f.IGC_ID.encode(), b"a" * 40)
        f.seal(fs, n.build_list, n.build, BUILD, commit)
        f.write(fs, x)
    make(1, "the facts name another igc", "the igc module in the image has build id", d=but(c, other_igc), igc_build_id="a" * 40)

    def two_igc(x):
        fs = {q.name: q.read_bytes() for q in x.iterdir()}
        shutil.copy(igc / "igc.ko.xz", igc / "igc.ko.zst")
        deb(b / "i", t / "two.deb", f"linux-image-{K}", a)
        (igc / "igc.ko.zst").unlink()
        fs[n.image] = (t / "two.deb").read_bytes()
        f.seal(fs, n.build_list, n.build, BUILD, commit)
        f.write(fs, x)
    x = but(c, two_igc)
    make(1, "two igc modules", "or more than one", d=x, image_sha256=kit.sha256(x / n.image))

    # Approval
    sign("approved", but(k, lambda x: (x / "more").write_text("x")), 1, "approve: a file nobody knows", "not expected")
    sign("approved", but(k, lambda x: (x / n.marker).unlink()), 1, "approve: no marker", "missing")
    sign("approved", but(k, lambda x: (x / "linux-7.3.11.tar.xz").write_text("other")), 1, "approve: changed after the candidate was signed", "does not match")
    sign("approved", but(k, lambda x: shutil.copy(k / (n.build_list + ".bundle"), x / (n.build_list + ".bundle")) and (x / (n.build_list + ".bundle")).write_bytes(f.bundle(b"x", BUILD, commit))), 1, "approve: a candidate nobody signed", "is not signed by")
    ok((t / f"x{next(num) - 1}" / n.kit_list).exists(), False, f"{a}: and nothing was signed for it")
    sign("approved", k, 1, "no commit", "sign needs the commit", at="main")
    sign("approved", k, 0, "approve")
    verify("approved", k, 0, "approved: good")
    verify("approved", k, 1, "another repo", "is not signed by", slug="x/r")
    verify("approved", k, 1, "another release", "is of", krel="7.3.11-fusion2")
    verify("approved", k, 1, "the other architecture", "No such file", arch=other)
    verify("approved", but(k, lambda x: (x / n.marker).write_text("x")), 1, "a changed file", f"{n.marker} does not match")


def forms():
    """The small files, one rule at a time."""
    def no(why, name, call, *x):
        try:
            call(*x)
            got = "accepted"
        except kit.Refused as e:
            got = str(e)
        ok(why in got, True, f"{name}: {got[:200]}")
    no("accepted", "facts", kit.facts, b"A=1\nB=2 3\n", "x", ("A", "B"))
    for x, name in ((b"", "empty"), (b"A=1\nB=2", "cut short"), (b"A=1\nB=" + b"2" * kit.MAX_SMALL + b"\n", "too long")):
        no("empty, cut short or too long", f"facts: {name}", kit.facts, x, "x", ("A", "B"))
    for x in (b"$(id)", b"", b"a  b", b"a\tb", b"a/b", "\u00e9".encode()):
        no("line 2 is bad", f"facts: the value {x}", kit.facts, b"A=1\nB=" + x + b"\n", "x", ("A", "B"))
    n, good = kit.Names(K, "amd64"), f.approved(K, "amd64")

    def contents(name, why, approved=True, **change):
        files = dict(good)
        for m, (old, new) in change.items():
            m = getattr(n, m)
            ok(old in files[m], True, f"{name}: the test changes something")
            files[m] = files[m].replace(old, new)
        no(why, name, kit.contents, f.write(files, T / f"f-{name.replace(' ', '-')}"), n, approved)
    contents("as it is", "accepted")
    contents("a commit that is none", "names no commit", built=(b"COMMIT=" + b"c" * 40, b"COMMIT=main"))
    contents("kit facts of another kernel", "KREL is", released=(f"KREL={K}\n".encode(), b"KREL=7.3.12-fusion1\n"))
    contents("kit facts of another architecture", "ARCH is", released=(b"ARCH=amd64", b"ARCH=arm64"))
    contents("facts that are not in the list as they are", f"{n.built} does not match", False, built=(b"EPOCH=17", b"EPOCH=18"))
    contents("kit facts that are not in the list as they are", f"{n.released} does not match", released=(b"CYCLES=5000", b"CYCLES=9000"))
    for slug in ("", "o", "o/r/x", "o/r@x"):
        no("want owner/name", f"repo {slug!r}", kit.check, T, K, "amd64", slug, C, False)


def disjoint():
    """kit.py on whole made-up releases: two good lists that do not belong together."""
    n = kit.Names(K, "amd64")
    num = iter(range(1000))

    def no(files, why, name):
        d = f.write(files, T / f"d{next(num)}")
        try:
            kit.compare(d, kit.check(d, K, "amd64", f.SLUG, C, True))
            got = "accepted"
        except (kit.Refused, OSError) as e:
            got = str(e)
        ok(why in got, True, f"{name}: {got[:200]}")
    good = f.approved(K, "amd64")
    no(good, "accepted", "a good release")
    old = f.candidate("7.3.3-fusion1", "amd64")
    lists = lambda x: {m: x[m] for m in (n.build_list, n.build_list + ".bundle", n.built)}
    no(good | old, "is of 7.3.3-fusion1", "the build list of another kernel, with its files")
    no(good | {m: old[m] for m in (n.build_list, n.build_list + ".bundle")}, "bad line", "the build list of another kernel, with our facts")
    x = f.candidate(K, "amd64", commit="d" * 40)
    no(good | lists(x), "COMMIT is", "the build list of another commit")
    x = f.candidate(K, "amd64", FIXES="other")
    no(good | x, "FIXES is", "other fixes")
    x = f.candidate(K, "amd64", IGC_BUILD_ID="a" * 40)
    no(good | x, "IGC_BUILD_ID is", "another igc")
    x = f.candidate(K, "arm64")
    no(good | {n.built: x["candidate-arm64.env"]}, "for arm64", "the facts of the other architecture")
    # A second build of the same commit: same names, another image. Both lists are honestly signed.
    x = dict(good)
    x[n.image] = b"second build"
    f.seal(x, n.build_list, n.build, BUILD)
    no(x, "the approved image is not the image that was built", "the build list of a second build")
    for drop in sorted(n.build):
        x = dict(good)
        f.seal(x, n.build_list, n.build - {drop}, BUILD)
        no(x, f"does not name {drop}", f"build list without {drop}")
    for drop in sorted(n.kit):
        x = dict(good)
        f.seal(x, n.kit_list, n.kit - {drop}, APPROVE)
        no(x, f"does not name {drop}", f"kit list without {drop}")
    for extra in ("more", "../x", "linux-image-7.3.3-fusion1_7.3.3-fusion1_amd64.deb"):
        for name, members, by in ((n.build_list, n.build, BUILD), (n.kit_list, n.kit, APPROVE)):
            x = dict(good)
            x[extra.replace("/", "_")] = b""
            f.seal(x, name, members | {extra}, by)
            no(x, "bad line", f"{name} also names {extra}")
    x = dict(good)
    x[n.kit_list] += x[n.kit_list].splitlines(True)[0]
    no(x, "bad line", "a line twice")
    x = f.approved(K, "amd64", IMAGE="linux-image-x.deb")
    no(x, "names other packages", "the facts name another image")
    no(f.approved(K, "amd64", by=BUILD), "is not signed by", "a candidate's signature on the kit")
    no(f.approved(K, "amd64", by="approve.yml@refs/heads/main"), "is not signed by", "approved on a branch")
    for tag in ("k7.3.11-fusion2-amd64", f"k{K}-arm64", f"k{K}"):
        no(f.approved(K, "amd64", by=f"approve.yml@refs/tags/{tag}"), "is not signed by", f"approved on the tag {tag}")
    x = dict(good)
    x[n.kit_list + ".bundle"] = f.bundle(x[n.kit_list], APPROVE, "d" * 40)
    no(x, "is not signed by", "approved at another commit")
    for m in (n.built, n.released):
        x = dict(good)
        x[m] = x[m].replace(b"FIXES=igc-xdp-ring-reset", b"FIXES=igc-xdp-ring-resex")
        no(x, "FIXES is", f"{m} changed")
        x = {q: v.replace(b"FIXES=igc-xdp-ring-reset", b"FIXES=igc-xdp-ring-resex") if q in (n.built, n.released) else v for q, v in good.items()}
        no(x, "does not match its list", "both facts changed the same way")
    ok(sh(KIT, "names", "approved", K, "amd64"), 0, "names")
    ok((f.said().split()[-1], len(f.said().split())), (n.kit_list + ".bundle", 14), "the kit's signature is the last name")
    ok([sh(KIT, *x) for x in ((), ("names", "approved", K, "mips"), ("names", "approved", "7.3.11-igcfix4", "amd64"), ("verify", "candidate", "/"))], [1] * 4, "bad arguments")


def main():
    for a in kit.ARCHES:
        both(a)
    forms()
    disjoint()


f.run(main)
