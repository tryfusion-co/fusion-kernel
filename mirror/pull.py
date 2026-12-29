#!/usr/bin/env python3
"""Copy approved kernels from GitHub to the folder our own web server gives out.

  pull.py OWNER/NAME FOLDER

It runs ON the web server, from a timer. The server fetches; nobody pushes, so neither GitHub nor
a workflow holds a key to it, and this script needs no key to GitHub either.

For each release k<KREL>-<ARCH> that is no draft and no prerelease:
  1. both lists, their signatures and the two files of facts are fetched and checked (kit.py, the same
     file that signs them in the workflows): right workflow, right tag, one commit, exactly the files we
     know, one and the same image;
  2. every file goes to a private folder on the same disk and must match its hash;
  3. that folder is renamed to FOLDER/KREL/ARCH in one step, so a visitor sees all of it or nothing;
  4. FOLDER/LATEST-ARCH changes last, and only to a newer kernel. A run that died before that is made good
     from a published kit only when all of it is there and still fits both signed lists.
What is published is never changed and never removed. When GitHub shows something else for it, or no
longer shows it, the run says so and fails. One bad release does not stop the others.

Exit codes: 0 all good, or another run is at work; 1 something was refused or failed (it says what).
"""
import contextlib, fcntl, hashlib, http.client, json, os, pathlib, shutil, subprocess, sys, urllib.error, urllib.request

sys.dont_write_bytecode = True
HOME = pathlib.Path(__file__).resolve().parent   # holds kit.py, cosign, the lock and the private folder
sys.path.insert(0, str(HOME))
import kit as k
from kit import Refused, need

API, WEB = "https://api.github.com", "https://github.com"
COSIGN_SHA256 = "4629c757b7618056f8ddd7e2625ae9fdd94c0372a65049520bc7d9df9efc7f71"  # as in ci/get-cosign.sh
MAX_PAGE = 20_000_000        # one page of GitHub's list of releases
KEEP_FREE = 5_000_000_000    # never fill the server's disk
FAILURES = (OSError, ValueError, LookupError, TypeError, AttributeError, http.client.HTTPException, subprocess.SubprocessError)


def order(krel):
    return [int(n or 0) for n in k.KREL.fullmatch(krel).groups()]


def room(folder, size=0):
    need(shutil.disk_usage(folder).free >= size + KEEP_FREE, "the disk is too full")


def fetch(url, path, limit):
    """Save url at path, on disk for good; return its sha256."""
    room(path.parent, limit)
    h, n = hashlib.sha256(), 0
    req = urllib.request.Request(url, headers={"User-Agent": "kernel-pull"})
    try:
        r = urllib.request.urlopen(req, timeout=60)
    except urllib.error.URLError as e:
        raise Refused(f"{url}: {e}") from e
    with r, open(path, "xb") as f:
        while chunk := r.read(1 << 20):
            n += len(chunk)
            need(n <= limit, f"{path.name}: larger than it should be")
            h.update(chunk)
            f.write(chunk)
        f.flush()
        os.fsync(f.fileno())
    return h.hexdigest()


def sync(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def releases(slug, tmp):
    page = 1
    while True:
        p = tmp / f"page{page}"
        fetch(f"{API}/repos/{slug}/releases?per_page=100&page={page}", p, MAX_PAGE)
        got = json.loads(p.read_bytes())
        yield from got
        if len(got) < 100:
            return
        page += 1


def take(slug, n, assets, d):
    """Fill the folder d with one approved architecture, checked."""
    def get(name, limit):
        need(name in assets, f"the release has no {name}")
        need(assets[name]["size"] <= limit, f"{name} is over {limit} bytes")
        return fetch(f"{WEB}/{slug}/releases/download/{n.tag}/{name}", d / name, assets[name]["size"])
    for f in n.small():
        get(f, k.MAX_SMALL)
    files = k.check(d, n.krel, n.arch, slug, HOME / "cosign", True)
    rest = sorted(files.keys() - set(n.small()))
    for f in rest:
        need(f in assets, f"the release has no {f}")
    room(d, sum(assets[f]["size"] for f in rest))
    for f in rest:
        need(get(f, k.MAX_FILE) == files[f], f"{f} does not match its list (changed, or cut short)")


def publish(n, d, root):
    for p in d.iterdir():
        p.chmod(0o444)
    d.chmod(0o755)
    sync(d)
    (root / n.krel).mkdir(exist_ok=True)
    try:
        os.rename(d, root / n.krel / n.arch)   # fails when something is there already
    except OSError:
        with contextlib.suppress(OSError):
            (root / n.krel).rmdir()   # only when empty
        raise
    sync(root / n.krel)
    sync(root)


def published(root):
    """[(krel, arch)] of the kits we give out: real folders, no links, with their list."""
    return [(d.name, a) for d in root.iterdir() if k.KREL.fullmatch(d.name) and not d.is_symlink()
            for a in k.ARCHES if not (d / a).is_symlink() and (d / a / f"SHA256SUMS-{a}").is_file()]


def same(there, n, assets):
    """GitHub must still show each file of a kit we gave out, as we have it. Reads no large file."""
    truth = k.listed((there / n.build_list).read_bytes(), n.build_list, n.build) | k.listed((there / n.kit_list).read_bytes(), n.kit_list, n.kit)
    for f in n.all(True):
        need(f in assets, f"GitHub no longer shows {f}; ours stays")
        h = truth.get(f) or k.sha256(there / f)
        need(assets[f].get("digest") in (None, "sha256:" + h) and assets[f]["size"] == (there / f).stat().st_size,
             f"GitHub has another {f} now; ours stays")


def whole(there, n, slug):
    """All of a kit we gave out: each file there, plain, and as both signed lists say."""
    need({p.name for p in there.iterdir()} == set(n.all(True)), "the published folder does not hold exactly the kit's files")
    for p in there.iterdir():
        need(p.is_file() and not p.is_symlink(), f"{p.name} is not a plain file")
    k.compare(there, k.check(there, n.krel, n.arch, slug, HOME / "cosign", True))


def newer(root, arch, krel):
    """Is krel newer than what LATEST-ARCH says?"""
    p = root / f"LATEST-{arch}"
    if not os.path.lexists(p):
        return True
    need(p.is_file() and not p.is_symlink(), f"{p.name} is not a plain file: not changed")
    old = p.read_text().strip()
    need(k.KREL.fullmatch(old), f"{p.name} says {old[:80]!r}: not changed")
    return order(krel) > order(old)


def latest(root, arch, new, tmp):
    """Move LATEST-ARCH to a kit that the caller has checked."""
    if not newer(root, arch, new):
        return
    p = root / f"LATEST-{arch}"
    t = tmp / p.name
    with open(t, "w") as f:
        f.write(new + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(t, p)
    sync(root)
    print(f"pull: {p.name} is now {new}")


def run(slug, root, tmp):
    bad = 0

    @contextlib.contextmanager
    def step(what):
        """A failure in here is said and counted, and the run goes on."""
        nonlocal bad
        try:
            yield
        except FAILURES as e:
            bad += 1
            print(f"pull: {what}: {e if isinstance(e, Refused) else repr(e)}", file=sys.stderr)

    ours = published(root)
    for a in k.ARCHES:   # a run that died between the kit and LATEST
        with step(f"LATEST-{a}"):
            for krel in sorted((v for v, x in ours if x == a), key=order, reverse=True):
                if not newer(root, a, krel):
                    break
                with step(f"LATEST-{a} does not move to {krel}"):
                    whole(root / krel / a, k.Names(krel, a), slug)
                    latest(root, a, krel, tmp)
    shown = {}   # {(krel, arch): {file name: asset}}
    for r in releases(slug, tmp):
        with step("a release that GitHub describes in a way we do not know"):
            krel, _, a = r["tag_name"].removeprefix("k").rpartition("-")
            if not r["draft"] and not r["prerelease"] and k.KREL.fullmatch(krel) and a in k.ARCHES and r["tag_name"] == k.Names(krel, a).tag:
                shown[krel, a] = {a["name"]: a for a in r["assets"] if a["state"] == "uploaded"}
    for krel, a in ours:
        with step(f"{krel} {a}"):
            same(root / krel / a, k.Names(krel, a), shown.get((krel, a), {}))
    for krel, a in sorted(shown.keys() - set(ours), key=lambda x: (order(x[0]), x[1]), reverse=True):   # the newest first
        n, d = k.Names(krel, a), tmp / f"{krel}-{a}"
        with step(f"{krel} {a}"):
            need(not (root / krel).is_symlink() and not os.path.lexists(root / krel / a), "something that is no kit has its place")
            d.mkdir(mode=0o700)
            try:
                take(slug, n, shown[krel, a], d)
                publish(n, d, root)
            finally:
                shutil.rmtree(d, ignore_errors=True)
            print(f"pull: {krel} {a} is published")
            latest(root, a, krel, tmp)
    return 1 if bad else 0


def main(slug, folder):
    os.umask(0o022)
    root, tmp = pathlib.Path(folder).resolve(), HOME / "incoming"
    with open(HOME / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("pull: another run is at work")
            return 0
        need(k.sha256(HOME / "cosign") == COSIGN_SHA256, "cosign is not the pinned one")
        shutil.rmtree(tmp, ignore_errors=True)   # what a run that died left behind
        tmp.mkdir(mode=0o700)
        need(tmp.stat().st_dev == root.stat().st_dev, f"{tmp} and {root} are not on one disk")
        try:
            return run(slug, root, tmp)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        sys.exit(main(*sys.argv[1:]))
    except FAILURES as e:
        sys.exit(f"pull: {e if isinstance(e, Refused) else repr(e)}")
