#!/usr/bin/env python3
"""Add to a candidate what makes it a kit, once the stress run passed on it.

  ci/make-kit.py CANDIDATE_DIR KREL ARCH STRESS_PASS OUT_DIR     (the caller has checked the signature)

STRESS_PASS is what the person who ran the test hands in: every line of PASS below, once, nothing else.
The run must be clean, patched, of this architecture, with the paired layout and enough cycles, and on
THIS candidate: the sha256 of its image package and the build id of the igc module inside.
That proves that the record fits the candidate. It cannot prove that the test ran: a maintainer looks at
the evidence whose sha256 the record names, and that sha256 goes into the signed facts.

The record becomes public. So it names the run by a random UUID and the port by an alias; the real names stay
in the private evidence. The log is public too: a value that is refused is never printed.

OUT_DIR gets the candidate's files as they are, the marker package and release-ARCH.env.
"""
import os, pathlib, re, shutil, subprocess, sys, tempfile
sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import kit
from kit import need

PASS = ("arch", "verdict", "mode", "kernel", "igc_build_id", "image_sha256", "cycles", "layout", "iface", "taint",
        "run", "evidence_sha256")
MIN_CYCLES = 5000
RUN = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")   # random, so it holds no address
IFACE = re.compile(r"port[0-9]")
CONTROL = """Package: linux-fusion-fixes-{0}
Version: {0}
Architecture: {1}
Maintainer: Fusion kernel build <kernel@tryfusion.co>
Depends: linux-image-{0} (= {0})
Section: kernel
Priority: optional
Description: fixes carried by the Fusion kernel {0}
 Lists the Fusion fixes built into linux-image-{0}, so software can check
 the running kernel for a fix instead of guessing from its version.
"""


def main(cand, krel, arch, passed, out):
    cand, out, n = pathlib.Path(cand), pathlib.Path(out), kit.Names(krel, arch)
    files, commit = kit.contents(cand, n, False)
    kit.compare(cand, files)
    b = kit.facts((cand / n.built).read_bytes(), n.built, kit.BUILD_FACTS)
    text = "".join(l.strip() + "\n" for l in pathlib.Path(passed).read_text(errors="replace").splitlines() if l.strip())
    p = kit.facts(text.encode("ascii", "replace"), "stress pass", PASS)
    for k, want in {"arch": arch, "verdict": "CLEAN", "mode": "patched", "kernel": krel, "layout": "paired", "taint": "0",
                    "igc_build_id": b["IGC_BUILD_ID"], "image_sha256": files[n.image]}.items():
        need(p[k] == want, f"stress pass: {k} is not {want}")
    need(re.fullmatch(r"[1-9][0-9]{0,8}", p["cycles"]) and int(p["cycles"]) >= MIN_CYCLES, f"stress pass: cycles is not a number from {MIN_CYCLES} up")
    need(RUN.fullmatch(p["run"]), "stress pass: run is not a random UUID")
    need(IFACE.fullmatch(p["iface"]), "stress pass: iface is not an alias like port0")
    need(re.fullmatch(r"[0-9a-f]{64}", p["evidence_sha256"]), "stress pass: evidence_sha256 is not a sha256")
    need(not out.exists() or not any(out.iterdir()), f"{out} is not empty")
    igc = f"lib/modules/{krel}/kernel/drivers/net/ethernet/intel/igc"
    with tempfile.TemporaryDirectory() as t:
        t = pathlib.Path(t)
        subprocess.run(["dpkg-deb", "-x", cand / n.image, t / "image"], check=True)
        kos = list((t / "image" / igc).glob("igc.ko*")) + list((t / "image/usr" / igc).glob("igc.ko*"))
        need(len(kos) == 1, "the image holds no igc module, or more than one")
        bid = subprocess.run([pathlib.Path(__file__).parent / "igc-build-id.sh", kos[0]], check=True, capture_output=True, text=True).stdout.strip()
        need(bid == b["IGC_BUILD_ID"], f"the igc module in the image has build id {bid}, the facts say {b['IGC_BUILD_ID']}")
        d = t / "marker"
        m = d / "usr/lib/fusion/kernel-fixes" / krel
        m.parent.mkdir(parents=True)
        (d / "DEBIAN").mkdir()
        m.write_text(f"# Fixes carried by the Fusion kernel {krel}. Read by our box software.\nkernel={krel}\narch={arch}\n"
                     + "".join(f"fix={f}\n" for f in b["FIXES"].split())
                     + f"igc=/{igc}/{kos[0].name} sha256={kit.sha256(kos[0])}\nigc_build_id={bid}\n"
                     f"stress_run={p['run']} cycles={p['cycles']} layout=paired\n")
        (d / "DEBIAN/control").write_text(CONTROL.format(krel, arch))
        for x in [*d.rglob("*"), d]:
            x.chmod(0o755 if x.is_dir() else 0o644)
            os.utime(x, (int(b["EPOCH"]),) * 2)
        shutil.copytree(cand, out, dirs_exist_ok=True)
        subprocess.run(["dpkg-deb", "--root-owner-group", "-Zxz", "--build", d, out / n.marker], check=True, stdout=subprocess.DEVNULL,
                       env=os.environ | {"SOURCE_DATE_EPOCH": b["EPOCH"]})
    new = dict(ARCH=arch, KREL=krel, COMMIT=commit, KIT="1", IMAGE=n.image, FIXES_PKG=n.marker, FIXES=b["FIXES"], IGC_BUILD_ID=bid,
               MARKER="stress-pass", STRESS_RUN=p["run"], STRESS_CYCLES=p["cycles"], STRESS_EVIDENCE_SHA256=p["evidence_sha256"])
    (out / n.released).write_text("".join(f"{k}={new[k]}\n" for k in kit.KIT_FACTS))
    print(f"make-kit: {krel} {arch} in {out} (igc {bid}, run {p['run']})")


if __name__ == "__main__":
    if len(sys.argv) != 6:
        sys.exit(__doc__)
    try:
        main(*sys.argv[1:])
    except (kit.Refused, OSError, subprocess.SubprocessError) as e:
        sys.exit(f"make-kit: {e}")
