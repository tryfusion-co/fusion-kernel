#!/usr/bin/env python3
"""What belongs to a kernel release, who must have signed it, and how to check it.

  kit.py verify candidate|approved DIR KREL ARCH [COMMIT]   check files somebody gave you
  kit.py sign   candidate|approved DIR KREL ARCH COMMIT     in the workflows: make the list, sign, verify
  kit.py names  candidate|approved KREL ARCH                print every file name, the signatures last

One place for all: the signer, the approval and our web server (mirror/pull.py) use this file.

A candidate is eight files and BUILD-SHA256SUMS-ARCH, signed by build.yml on main. An approved kernel is
that same candidate plus two files and SHA256SUMS-ARCH over what a box installs, signed by approve.yml on
tag k<KREL>-<ARCH>. Each list must hold exactly the names below, no more and no fewer. Both signatures must come
from the commit that the signed facts name, and the facts of both lists must agree.

Environment: COSIGN (default: cosign), REPO_SLUG (owner/name; default $GITHUB_REPOSITORY).
"""
import hashlib, os, pathlib, re, subprocess, sys

ISSUER = "https://token.actions.githubusercontent.com"
ARCHES = ("amd64", "arm64")
KREL = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?-fusion([1-9]\d*)", re.A)
COMMIT = re.compile(r"[0-9a-f]{40}")
VALUE = re.compile(r"[A-Za-z0-9._+-]+(?: [A-Za-z0-9._+-]+)*")
MAX_FILE = 500_000_000   # the cache in front of our web server keeps nothing over 512 MB
MAX_SMALL = 1_000_000    # lists, signatures and facts
BUILD_FACTS = ("ARCH", "KREL", "COMMIT", "EPOCH", "IGC_BUILD_ID", "FIXES")
KIT_FACTS = ("ARCH", "KREL", "COMMIT", "KIT", "IMAGE", "FIXES_PKG", "FIXES", "IGC_BUILD_ID", "MARKER",
             "STRESS_RUN", "STRESS_CYCLES", "STRESS_EVIDENCE_SHA256")


class Refused(ValueError):
    pass


def need(ok, why):
    if not ok:
        raise Refused(why)


class Names:
    def __init__(self, krel, arch):
        need(KREL.fullmatch(krel), f"bad release name {krel!r}")
        need(arch in ARCHES, f"bad architecture {arch!r}")
        self.krel, self.arch, self.tag = krel, arch, f"k{krel}-{arch}"
        linux = "linux-" + krel.split("-")[0]
        self.image = f"linux-image-{krel}_{krel}_{arch}.deb"
        self.marker = f"linux-fusion-fixes-{krel}_{krel}_{arch}.deb"
        self.built, self.released = f"candidate-{arch}.env", f"release-{arch}.env"
        self.source = f"kernel-build-{krel}.tar"
        self.build_list, self.kit_list = f"BUILD-SHA256SUMS-{arch}", f"SHA256SUMS-{arch}"
        self.build = {self.image, f"linux-headers-{krel}_{krel}_{arch}.deb", linux + ".tar.xz", linux + ".tar.sign", self.source,
                      f"config-{krel}-{arch}", f"build-info-{krel}-{arch}.txt", self.built}
        self.kit = {self.image, self.marker, self.released}

    def small(self):
        """The files that say what the others must be."""
        return [self.built, self.released] + [x for n in (self.build_list, self.kit_list) for x in (n, n + ".bundle")]

    def all(self, approved):
        if not approved:
            return sorted(self.build) + [self.build_list, self.build_list + ".bundle"]
        return sorted(self.build | self.kit) + [self.build_list, self.build_list + ".bundle", self.kit_list, self.kit_list + ".bundle"]


def lines(data, name):
    text = data.decode("ascii", "replace")
    need(text.endswith("\n") and len(data) <= MAX_SMALL, f"{name}: empty, cut short or too long")
    return text[:-1].split("\n")


def facts(data, name, keys):
    """KEY=value lines: each of `keys` once, nothing else. A bad line is not shown: it may hold a private name."""
    out = {}
    for i, line in enumerate(lines(data, name), 1):
        k, _, v = line.partition("=")
        need(k in keys and k not in out and VALUE.fullmatch(v), f"{name}: line {i} is bad")
        out[k] = v
    need(len(out) == len(keys), f"{name}: no {' '.join(k for k in keys if k not in out)}")
    return out


def listed(data, name, want):
    """A sha256sum list that names exactly the files in `want`."""
    out = {}
    for line in lines(data, name):
        m = re.fullmatch(r"([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9._-]*)", line)
        need(m and m[2] in want and m[2] not in out, f"{name}: bad line {line[:200]!r}")
        out[m[2]] = m[1]
    need(len(out) == len(want), f"{name}: does not name {' '.join(sorted(want - out.keys()))}")
    return out


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def contents(d, n, approved, commit=None):
    """What the small files say; the signatures are not looked at. Returns ({file: sha256}, commit)."""
    def read(name):
        with open(d / name, "rb") as f:
            return f.read(MAX_SMALL + 1)
    b = facts(read(n.built), n.built, BUILD_FACTS)
    need((b["KREL"], b["ARCH"]) == (n.krel, n.arch), f"{n.built} is of {b['KREL']} for {b['ARCH']}, not of {n.krel} for {n.arch}")
    need(COMMIT.fullmatch(b["COMMIT"]), f"{n.built} names no commit")
    need(commit in (None, b["COMMIT"]), f"{n.built} is of commit {b['COMMIT']}, not {commit}")
    files = listed(read(n.build_list), n.build_list, n.build)
    if approved:
        k = facts(read(n.released), n.released, KIT_FACTS)
        for f in ("KREL", "ARCH", "COMMIT", "IGC_BUILD_ID", "FIXES"):
            need(k[f] == b[f], f"{f} is {k[f]} in {n.released}, {b[f]} in {n.built}")
        need((k["IMAGE"], k["FIXES_PKG"]) == (n.image, n.marker), f"{n.released} names other packages")
        kit = listed(read(n.kit_list), n.kit_list, n.kit)
        need(kit[n.image] == files[n.image], "the approved image is not the image that was built")
        files |= kit
    for f in {n.built, n.released} & files.keys():
        need(sha256(d / f) == files[f], f"{f} does not match its list")
    return files, b["COMMIT"]


def signed(d, name, slug, workflow, commit, cosign):
    who = f"https://github.com/{slug}/.github/workflows/{workflow}"
    r = subprocess.run([cosign, "verify-blob", "--bundle", d / (name + ".bundle"), "--certificate-identity", who,
                        "--certificate-oidc-issuer", ISSUER, "--certificate-github-workflow-sha", commit, d / name],
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace", timeout=300)
    need(r.returncode == 0, f"{name} is not signed by {who} at {commit}: {' '.join(r.stderr.split())[-300:]}")


def check(d, krel, arch, slug, cosign, approved, commit=None):
    """The small files and the signatures. Returns {file: sha256}; the caller compares the files."""
    need(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", slug), f"want owner/name, have {slug!r}")
    n = Names(krel, arch)
    files, commit = contents(d, n, approved, commit)
    signed(d, n.build_list, slug, "build.yml@refs/heads/main", commit, cosign)
    if approved:
        signed(d, n.kit_list, slug, f"approve.yml@refs/tags/{n.tag}", commit, cosign)
    return files


def compare(d, files):
    for f, h in files.items():
        need(sha256(d / f) == h, f"{f} does not match its list")


def sign(d, krel, arch, slug, cosign, approved, commit):
    """The signer counts the files itself; it takes no list from the job that made them."""
    n = Names(krel, arch)
    have = {p.name for p in d.iterdir()}
    want = set(n.all(True)) - {n.kit_list, n.kit_list + ".bundle"} if approved else n.build
    need(have == want, f"missing: {sorted(want - have)}; not expected: {sorted(have - want)}")
    for f in want:
        need((d / f).is_file() and not (d / f).is_symlink(), f"{f} is not a plain file")
        need(0 < (d / f).stat().st_size <= MAX_FILE, f"{f} is empty or over {MAX_FILE} bytes")
    if approved:
        compare(d, check(d, krel, arch, slug, cosign, False, commit))
    name, members = (n.kit_list, n.kit) if approved else (n.build_list, n.build)
    (d / name).write_text("".join(f"{sha256(d / f)}  {f}\n" for f in sorted(members)))
    contents(d, n, approved, commit)
    subprocess.run([cosign, "sign-blob", "--yes", "--bundle", d / (name + ".bundle"), d / name], check=True, stdout=subprocess.DEVNULL)
    compare(d, check(d, krel, arch, slug, cosign, approved, commit))


def main(verb, kind, *a):
    need(verb in ("names", "sign", "verify") and kind in ("candidate", "approved"), __doc__)
    approved = kind == "approved"
    if verb == "names":
        print("\n".join(Names(*a).all(approved)))
        return
    d, krel, arch, commit = pathlib.Path(a[0]), a[1], a[2], a[3] if len(a) > 3 else None
    slug = os.environ.get("REPO_SLUG") or os.environ.get("GITHUB_REPOSITORY") or ""
    cosign = os.environ.get("COSIGN", "cosign")
    if verb == "sign":
        need(commit and COMMIT.fullmatch(commit), "sign needs the commit")
        sign(d, krel, arch, slug, cosign, approved, commit)
    else:
        compare(d, check(d, krel, arch, slug, cosign, approved, commit))
    print(f"kit: {krel} {arch} is a good {kind} release")


if __name__ == "__main__":
    if len(sys.argv) < 5 or sys.argv[1] != "names" and len(sys.argv) < 6:
        sys.exit(__doc__)
    try:
        main(*sys.argv[1:])
    except (Refused, OSError, subprocess.SubprocessError) as e:
        sys.exit(f"kit: {e}")
