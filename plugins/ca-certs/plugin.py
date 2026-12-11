"""ca-certs' host side: hand the container the extra root certificates this machine trusts, for
networks behind a TLS-intercepting proxy (the image ships only Debian's bundle, so every HTTPS call
from inside fails with "self-signed certificate in certificate chain"). Public certs, mounted ro.

    on_start    the certificates directory (CA_CERTS_DIR, else the system store) mounted read-only
                at /opt/ca-certs, for root-init.sh (CA-02), and its certificates as one PEM bundle
                for the build (EXTRA_CA_CERTS)
"""
import os
import subprocess
import sys

DEFAULT_DIR = "/usr/local/share/ca-certificates"


def register(api):
    api.on_start(start)


def start(run):
    directory = run.env.get("CA_CERTS_DIR") or DEFAULT_DIR
    if not os.path.isdir(directory):
        run.die(f"its certificates directory is not there: {directory} "
                "(set it in the sandbox's settings, or switch the plugin off)")
    # The build needs them as well (curl/apt/npm/pip during `docker build`), as one PEM bundle;
    # DER files are converted here for the same reason root-init.sh does, and anything else is
    # skipped as it is there.
    bundle = ""
    for path in sorted(os.path.join(directory, f) for f in os.listdir(directory) if not f.startswith(".")):
        if not os.path.isfile(path):
            continue
        cert = pem(path)
        if cert is None:
            print(f"⚠️  ca-certs: skipping {path}: not a certificate openssl can read", file=sys.stderr, flush=True)
            continue
        bundle += cert + "\n"
    if not bundle:
        run.die(f"No certificates in {directory} — nothing for the ca-certs plugin to install.")
    run.pass_mount(directory, "/opt/ca-certs", "ro")
    run.pass_build_arg("EXTRA_CA_CERTS", bundle)


def pem(path: str):
    """The certificate in the file, PEM (as openssl prints it, without its last newline), read as
    PEM, else as DER; None where openssl reads neither."""
    for form in ([], ["-inform", "DER"]):
        done = subprocess.run(["openssl", "x509", *form, "-in", path], capture_output=True, text=True, check=False)
        if done.returncode == 0:
            return done.stdout.rstrip("\n")
    return None
