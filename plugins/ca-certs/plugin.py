"""ca-certs' host side: hand the container the extra root certificates this machine trusts, for
networks behind a TLS-intercepting proxy (the image ships only Debian's bundle, so every HTTPS call
from inside fails with "self-signed certificate in certificate chain"). Public certs, mounted ro.

    on_start    the certificates that were added to the host by hand, as ./install.sh handed them over (the run's plan's: plugin.json's `hostCertificates`), PEM, as files at
                /opt/ca-certs (pass_files), for root-init.sh (CA-02), and as one PEM bundle for the build
                (EXTRA_CA_CERTS)
"""
import os
import re
import subprocess

from common.host import warn

HOSTS = "/usr/local/share/ca-certificates"  # where they are on the host


def register(api):
    api.on_start(start)


def start(run):
    directory = run.env.get("SANDBOX_HOST_CERTIFICATES") or ""
    # The build needs them as well (curl/apt/npm/pip during `docker build`), as one PEM bundle;
    # DER files are converted here for the same reason root-init.sh does, and anything else is
    # skipped as it is there.
    bundle, handed = "", {}
    files = sorted(os.path.join(top, f) for top, _, names in os.walk(directory) for f in names) if directory else []
    skipped = []
    for path in files:
        cert = pem(path)
        if cert is None:
            skipped.append(os.path.relpath(path, directory))
            continue
        bundle += cert + "\n"
        handed[named(os.path.basename(path), handed)] = cert + "\n"
    if skipped:  # one line for them all (LOG-27), the run going on without them (LOG-05, CA-05)
        warn("ca-certs", skipped_line(skipped, len(files)))
    if not bundle:
        run.die(f"./install.sh handed over no certificate of {HOSTS}: put them there on this machine, as root, and run ./install.sh again, or switch the plugin off.")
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
    """LOG-27: how many of how many files were skipped, and which, as they are called below HOSTS."""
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
