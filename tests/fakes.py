"""Shared by the Python tests: counting, a stand-in for cosign, and whole made-up releases."""
import hashlib, importlib.util, json, os, pathlib, shutil, subprocess, sys, tempfile
from threading import Lock, local

sys.dont_write_bytecode = True   # leave no __pycache__ in the repo
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
R = pathlib.Path(__file__).resolve().parent.parent
T = pathlib.Path(tempfile.mkdtemp())
SLUG, COMMIT = "o/r", "c" * 40
RUN = "3f2b8c1e-9a4d-4e6f-8b7a-5c0d1e2f3a4b"
IGC_ID = "18a17ee3de1025c389ac8e4f41f3b1bc5ed9cb82"
count = {True: 0, False: 0}
_said, _lock = local(), Lock()


def load(path):
    spec = importlib.util.spec_from_file_location(pathlib.Path(path).stem, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


kit = load(R / "ci/kit.py")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def ok(got, want, name):
    with _lock:
        count[got == want] += 1
    if got != want:
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def run(main):
    try:
        main()
    finally:
        shutil.rmtree(T, ignore_errors=True)
    print(f"{count[True]} passed, {count[False]} failed")
    raise SystemExit(1 if count[False] or not count[True] else 0)


# A "bundle" says who signed which bytes, at which commit; every argument must fit it, as with the real
# one. Signing takes the name from FAKE_WHO and FAKE_COMMIT, and no two bundles are the same.
COSIGN = """#!/usr/bin/python3 -I
import hashlib, json, os, sys
a = sys.argv[1:]
verb, blob = a.pop(0), a.pop()
sha = hashlib.sha256(open(blob, "rb").read()).hexdigest()
if verb == "sign-blob":
    a.remove("--yes")
    assert a[0] == "--bundle" and len(a) == 2
    json.dump({"sha": sha, "who": os.environ["FAKE_WHO"], "commit": os.environ["FAKE_COMMIT"], "n": os.urandom(8).hex()}, open(a[1], "w"))
    sys.exit(0)
assert verb == "verify-blob"
o = dict(zip(a[::2], a[1::2]))
b = json.load(open(o.pop("--bundle")))
ok = b["sha"] == sha and o.pop("--certificate-identity") == b["who"]
ok = ok and o.pop("--certificate-oidc-issuer") == "https://token.actions.githubusercontent.com"
ok = ok and o.pop("--certificate-github-workflow-sha") == b["commit"] and not o
sys.exit(0 if ok else "no matching signatures")
"""


def cosign(folder):
    p = folder / "cosign"
    p.write_text(COSIGN)
    p.chmod(0o755)
    return p


def who(workflow, slug=SLUG):
    return f"https://github.com/{slug}/.github/workflows/{workflow}"


def bundle(data, workflow, commit=COMMIT, slug=SLUG):
    return json.dumps({"sha": sha(data), "who": who(workflow, slug), "commit": commit, "n": os.urandom(8).hex()}).encode()


def seal(files, name, members, workflow, commit=COMMIT):
    """Make and sign the list `name` over `members`."""
    files[name] = "".join(f"{sha(files.get(m, b''))}  {m}\n" for m in sorted(members)).encode()
    files[name + ".bundle"] = bundle(files[name], workflow, commit)


def env(keys, **v):
    return "".join(f"{k}={v[k]}\n" for k in keys if k in v).encode()


def candidate(krel, arch, commit=COMMIT, **change):
    """{file: bytes} of a whole candidate."""
    n = kit.Names(krel, arch)
    f = {m: f"{m}\n".encode() * 300 for m in n.build}
    facts = dict(ARCH=arch, KREL=krel, COMMIT=commit, EPOCH="1700000000", IGC_BUILD_ID=IGC_ID, FIXES="igc-xdp-ring-reset") | change
    f[n.built] = env(kit.BUILD_FACTS, **facts)
    seal(f, n.build_list, n.build, "build.yml@refs/heads/main", commit)
    return f


def approved(krel, arch, commit=COMMIT, by=None, **change):
    n = kit.Names(krel, arch)
    f = candidate(krel, arch, commit)
    f[n.marker] = b"marker " * 50
    facts = dict(ARCH=arch, KREL=krel, COMMIT=commit, KIT="1", IMAGE=n.image, FIXES_PKG=n.marker, FIXES="igc-xdp-ring-reset", IGC_BUILD_ID=IGC_ID,
                 MARKER="stress-pass", STRESS_RUN=RUN, STRESS_CYCLES="5000", STRESS_EVIDENCE_SHA256="e" * 64) | change
    f[n.released] = env(kit.KIT_FACTS, **facts)
    seal(f, n.kit_list, n.kit, by or f"approve.yml@refs/tags/{n.tag}", commit)
    return f


def write(files, folder):
    folder.mkdir(parents=True, exist_ok=True)
    for n, b in files.items():
        (folder / n).write_bytes(b)
    return folder


def sh(*cmd, **e):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, env=os.environ | {k: str(v) for k, v in e.items()})
    _said.text = r.stdout + r.stderr
    return r.returncode


def said():
    """What the last sh() of this thread printed."""
    return _said.text
