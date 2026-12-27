"""ca-certs' host side: hand the container the extra root certificates this machine trusts, for
networks behind a TLS-intercepting proxy (the image ships only Debian's bundle, so every HTTPS call
from inside fails with "self-signed certificate in certificate chain"). Public certs, mounted ro.

    on_start    the certificates of the directory (CA_CERTS_DIR, else the system store: the run's plan's copy of it, plugin.json's `hostFiles`), PEM, as files at
                /opt/ca-certs (pass_files), for root-init.sh (CA-02), and as one PEM bundle for the build
                (EXTRA_CA_CERTS)
"""
import os
import re
import subprocess

from common.host import warn

DEFAULT_DIR = "/usr/local/share/ca-certificates"


def register(api):
    api.on_start(start)


def start(run):
    directory = run.env.get("CA_CERTS_DIR") or DEFAULT_DIR
    if not os.path.isdir(directory):
        run.die(f"its certificates directory is not there: {directory} "
                "(set it in the sandbox's settings, or switch the plugin off; the sandbox sees only what ./install.sh mounted: run it again, and with --mount DIR for "
                "one that no setting names)")
    # The build needs them as well (curl/apt/npm/pip during `docker build`), as one PEM bundle;
    # DER files are converted here for the same reason root-init.sh does, and anything else is
    # skipped as it is there.
    bundle, handed = "", {}
    files = [p for p in sorted(os.path.join(directory, f) for f in os.listdir(directory) if not f.startswith("."))
             if os.path.isfile(p)]
    skipped = []
    for path in files:
        cert = pem(path)
        if cert is None:
            skipped.append(path)
            continue
        bundle += cert + "\n"
        handed[named(os.path.basename(path), handed)] = cert + "\n"
    if skipped:  # one line for them all (LOG-27), the run going on without them (LOG-05, CA-05)
        warn("ca-certs", skipped_line(skipped, len(files)))
    if not bundle:
        run.die(f"No certificates in {directory} — nothing for the ca-certs plugin to install.")
    run.pass_files("/opt/ca-certs", handed)
    run.pass_build_arg("EXTRA_CA_CERTS", bundle)


def named(file: str, taken) -> str:
    """The certificate `file`'s own name, or one close to it where pass_files takes none such or another of `taken` differs in
    its extension alone: root-init.sh installs each under its name without that."""
    stems = {t.rsplit(".", 1)[0] for t in taken}
    if re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", file) and file.rsplit(".", 1)[0] not in stems:
        return file
    own = re.sub(r"[^A-Za-z0-9_-]", "_", file.rsplit(".", 1)[0]).lstrip("-")[:50] or "certificate"
    stem, n = own, 1
    while stem in stems:
        n += 1
        stem = f"{own}-{n}"
    return f"{stem}.crt"


def skipped_line(skipped: list, total: int) -> str:
    """LOG-27: how many of how many files were skipped, and which."""
    return (f"{len(skipped)} of {total} certificates skipped, not certificates openssl can read: "
            f"{', '.join(skipped)}; the run goes on without them")


def pem(path: str):
    """The certificate in the file, PEM (as openssl prints it, without its last newline), read as
    PEM, else as DER; None where openssl reads neither."""
    for form in ([], ["-inform", "DER"]):
        done = subprocess.run(["openssl", "x509", *form, "-in", path], capture_output=True, text=True, check=False)
        if done.returncode == 0:
            return done.stdout.rstrip("\n")
    return None
