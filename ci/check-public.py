#!/usr/bin/env python3
"""Fail when this public repo holds something that must stay private.

  ci/check-public.py [DIR]           check the files git tracks in DIR and its commits' addresses
  ci/check-public.py --hash WORD...  print the lines to add to ci/private-words.sha256

It looks for: private keys and access tokens, IP and MAC addresses, e-mail addresses that are not
on the list below, names of internal machines, home directories, ticket numbers, and words whose
hash is in ci/private-words.sha256. That file keeps hashes so that it does not tell the words to a
reader; a person who guesses a word can still confirm it. It guards against slips, no more.
"""
import hashlib, ipaddress, pathlib, re, subprocess, sys, unicodedata

SALT = "kernel-public:"
# Addresses that may appear. The author of a patch stays in its From: and Signed-off-by: lines.
EMAIL_OK = re.compile(r"(?:[\w.+-]+@(?:vger\.|lists\.)?kernel\.org|kernel@tryfusion\.co|"
                      r"[\w.+-]+@users\.noreply\.github\.com|(?:git|noreply)@github\.com)", re.I)
AUTHOR_LINE = re.compile(r"^(From|Signed-off-by|Co-developed-by|Reported-by|Reviewed-by|Tested-by|Acked-by|Cc): ")
RULES = [
    ("private key", re.compile(r"BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-{5}")),
    ("certificate", re.compile(r"BEGIN CERTIFICATE-{5}")),
    ("access token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}|AKIA[0-9A-Z]{16}|"
                                r"xox[abprs]-[\w-]{10,}|eyJ[\w-]{20,}\.eyJ[\w-]{20,})")),
    ("secret value", re.compile(r"(?i)\b\w*(?:secret|password|passwd|access_key|token)\w*[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9/+_-]{20,}")),
    ("MAC address", re.compile(r"(?i)(?<![0-9a-f:])(?:[0-9a-f]{2}:){5}[0-9a-f]{2}(?![0-9a-f:])")),
    ("internal host name", re.compile(r"(?i)\b[a-z0-9-]+\.(?:local|lan|internal|localdomain)\b(?!/)")),
    ("home directory", re.compile(r"/home/[a-z]\w*")),
    ("ticket number", re.compile(r"\bFUS-\d+")),
]
IPV4 = re.compile(r"(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?![\w.]*\d)")
IPV6 = re.compile(r"(?i)(?<![\w:])(?:[0-9a-f]{1,4}:){2,7}(?::?[0-9a-f]{1,4}){1,7}(?![\w:])")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
WORD = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
BAD_PATH = re.compile(r"(?i)(^|/)(box-stick|evidence|results|history|upstream|drafts?)(/|$)|draft|"
                      r"\.(pem|key|p12|pfx|x509|der|kdbx|env)$|(^|/)\.env")


def fold(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).lower()


def digest(w):
    return hashlib.sha256((SALT + fold(w)).encode()).hexdigest()


def words(line):
    line = re.sub(r"\bCONFIG_\w+", " ", line)  # upstream's names, not ours
    for m in WORD.findall(fold(line)):
        parts = m.split("-")
        for i in range(len(parts)):
            for j in range(i + 1, len(parts) + 1):
                yield "-".join(parts[i:j])


def private_ip(text):
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    return not (ip.is_loopback or ip.is_unspecified or any(
        ip in ipaddress.ip_network(n) for n in
        ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32") if ip.version == ipaddress.ip_network(n).version))


def check_line(path, line, hashes):
    patch = path.startswith("patches/")
    author = patch and AUTHOR_LINE.match(line)
    for name, rx in RULES:
        if rx.search(line):
            yield name
    if any(private_ip(m) for m in IPV4.findall(line) + IPV6.findall(line)):
        yield "IP address"
    if not author:
        if any(not EMAIL_OK.fullmatch(m) for m in EMAIL.findall(line)):
            yield "e-mail address"
        if any(digest(w) in hashes for w in set(words(line))):
            yield "private word"


def git(root, *a):
    return subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True).stdout


def main():
    if sys.argv[1:2] == ["--hash"]:
        print("\n".join(digest(w) for w in sys.argv[2:]))
        return 0
    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).parent.parent)
    hashes = {l.strip() for l in open(pathlib.Path(__file__).parent / "private-words.sha256") if re.fullmatch(r"[0-9a-f]{64}\n?", l)}
    if not hashes:
        print("check-public: ci/private-words.sha256 is empty", file=sys.stderr)
        return 2
    bad = n = 0

    def report(where, what):
        nonlocal bad
        bad += 1
        print(f"{where}: {what}")

    files = [f for f in git(root, "ls-files", "-z").decode().split("\0") if f]
    for f in files:
        n += 1
        if BAD_PATH.search(f):
            report(f, "this kind of file does not belong here")
        for what in check_line("", f, hashes):
            report(f, what + " in the file name")
        raw = (root / f).read_bytes()
        if b"\0" in raw:
            report(f, "binary file")
            continue
        if f.startswith("keys/") and f.endswith(".asc"):
            if b"PRIVATE KEY" in raw or b"PUBLIC KEY BLOCK" not in raw:
                report(f, "not a public key")
            continue
        for i, line in enumerate(raw.decode("utf-8", "replace").splitlines(), 1):
            for what in check_line(f, line, hashes):  # the line itself is not printed: CI logs are public
                report(f"{f}:{i}", what)
    # Commit messages and addresses are public too. The patches' authors may commit.
    authors = set(re.findall(r"<([^>]+)>", "\n".join(
        l for p in root.glob("patches/*.patch") for l in p.read_text().splitlines() if AUTHOR_LINE.match(l))))
    log = git(root, "log", "--format=%x00%h%x01%ae%x01%ce%x01%B").decode("utf-8", "replace")
    for entry in log.split("\0")[1:]:
        h, ae, ce, body = entry.split("\1", 3)
        for a in {ae, ce} - authors:
            if not EMAIL_OK.fullmatch(a):
                report(f"commit {h}", "e-mail address of the author or committer")
        for line in body.splitlines():
            for what in check_line("", line, hashes):
                report(f"commit {h}", what + " in the message")
    print(f"check-public: {n} files, {bad} problem(s)")
    return 1 if bad else 0


sys.exit(main())
