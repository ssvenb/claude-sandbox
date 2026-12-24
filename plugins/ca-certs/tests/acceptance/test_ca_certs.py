"""Acceptance tests of REQUIREMENTS.md's Plugins › ca-certs (CA-02..CA-05): the host stage (plugin.py)
on its certificates directory (CA_CERTS_DIR), what it hands the sandbox (its certificates as
files at /opt/ca-certs, PLG-70) and the image build (the EXTRA_CA_CERTS build arg, which the Dockerfile folds into the
build's trust store), and its root stage (root-init.sh) as the boot sources it, the container's paths
swapped for the test's own and update-ca-certificates a stand-in that records it ran."""
import subprocess

import pytest
from support.harness import REPO

BUNDLE = "/etc/ssl/certs/ca-certificates.crt"
CONTAINER_DIR = "/opt/ca-certs"
STORE = "/usr/local/share/ca-certificates"


def openssl(*args):
    subprocess.run(["openssl", *map(str, args)], check=True, capture_output=True)


def certificate(path, cn, sb):
    """A self-signed CA certificate, PEM, at `path`, its subject CN `cn`."""
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", f"/CN={cn}", "-days", "1",
            "-keyout", sb.tmp / f"{cn}.key", "-out", path)


@pytest.fixture
def certs(sb):
    """A certificates directory with one PEM (pem.crt, CN "PEM CA") and one DER (der.cer, CN "DER CA")."""
    d = sb.tmp / "certs"
    d.mkdir()
    certificate(d / "pem.crt", "PEM CA", sb)
    certificate(sb.tmp / "der.pem", "DER CA", sb)
    openssl("x509", "-in", sb.tmp / "der.pem", "-outform", "DER", "-out", d / "der.cer")
    return d


def subjects(bundle: str) -> list[str]:
    """The subject CN of every certificate in a PEM bundle, in order."""
    found, block = [], []
    for line in bundle.splitlines():
        block.append(line)
        if line == "-----END CERTIFICATE-----":
            out = subprocess.run(["openssl", "x509", "-noout", "-subject", "-nameopt", "multiline"],
                                 input="\n".join(block) + "\n", capture_output=True, text=True, check=True).stdout
            found += [s.split("=", 1)[1].strip() for s in out.splitlines() if "commonName" in s]
            block = []
    return found


def root_stage(sb, mounted, store, after=""):
    """ca-certs' root-init.sh as the boot sources it, /opt/ca-certs being `mounted` and the trust
    store's certificates directory `store`; update-ca-certificates records that it ran."""
    store.mkdir(exist_ok=True)
    ran = sb.tmp / "update-ca-certificates.ran"
    sb.stub("update-ca-certificates", f'echo ran >>"{ran}"\n')
    script = (REPO / "plugins/ca-certs/root-init.sh").read_text()
    script = script.replace(CONTAINER_DIR, str(mounted)).replace(STORE, str(store))
    copy = sb.tmp / "ca-certs-root-init.sh"
    copy.write_text(script)
    return sb.sh(f". {copy}\n{after}", PLUGIN_DIR=REPO / "plugins/ca-certs"), ran


# --- CA-02 -----------------------------------------------------------------------------------------

def handed(sb, run) -> list[str]:
    """The subject CN of every certificate a run was handed at /opt/ca-certs, sorted, as its root stage installs them there."""
    assert run.mounts == [], f"PLG-70: a path of the host is mounted: {run.mounts}"
    assert list(run.files) == [CONTAINER_DIR], run.files
    given, store = sb.tmp / "given", sb.tmp / "given-store"
    given.mkdir()
    for name, data in run.files[CONTAINER_DIR].items():
        (given / name).write_bytes(data)
    stage, _ = root_stage(sb, given, store)
    stage.ok()
    return sorted(subjects("".join(p.read_text() for p in store.iterdir())))


def test_CA_02_the_host_stage_hands_the_container_every_certificate_of_the_directory(sb, certs):
    """CA-02, PLG-70: every certificate of the directory CA_CERTS_DIR names, PEM or DER, is handed the container as a
    file at /opt/ca-certs, from where its root stage takes them all into the trust store; no path of the host is mounted."""
    run = sb.plugin("ca-certs", CA_CERTS_DIR=certs).ok()
    assert handed(sb, run) == ["DER CA", "PEM CA"]


def test_CA_02_certificates_whose_files_differ_in_their_extension_or_have_odd_names_all_arrive(sb, certs):
    """CA-02: every certificate: also two whose files' names differ in the extension alone, and one whose name
    pass_files takes none such (PLG-70, CRED-04: a space, a letter that is not ASCII)."""
    certificate(certs / "pem.pem", "Same Stem CA", sb)
    certificate(certs / "Büro Root CA.crt", "Odd Name CA", sb)
    run = sb.plugin("ca-certs", CA_CERTS_DIR=certs).ok()
    assert handed(sb, run) == ["DER CA", "Odd Name CA", "PEM CA", "Same Stem CA"]


def test_CA_02_the_image_build_gets_every_certificate_pem_and_der(sb, certs):
    """CA-02: the image build's trust store gets every certificate of the directory, the PEM one and
    the DER one alike, as one PEM bundle (EXTRA_CA_CERTS)."""
    run = sb.plugin("ca-certs", CA_CERTS_DIR=certs).ok()
    assert sorted(subjects(run.builds["EXTRA_CA_CERTS"])) == ["DER CA", "PEM CA"]


def test_CA_02_the_image_build_folds_the_bundle_into_its_trust_store():
    """CA-02: the Dockerfile takes EXTRA_CA_CERTS into the build's trust store (update-ca-certificates)
    before anything of the build reaches out."""
    dockerfile = (REPO / "Dockerfile").read_text()
    arg = dockerfile.index("ARG EXTRA_CA_CERTS")
    assert "update-ca-certificates" in dockerfile[arg:dockerfile.index("\n\n", arg)]


def test_CA_02_unset_the_directory_is_the_hosts_store(sb):
    """CA-02: with no CA_CERTS_DIR the directory is /usr/local/share/ca-certificates: its certificates are
    handed over, or, where it holds none, it is named in the refusal (CA-04)."""
    run = sb.plugin("ca-certs", CA_CERTS_DIR=None)
    if run.code == 0:
        named = subprocess.run(["sh", "-c", f'for f in {STORE}/*; do [ -f "$f" ] || continue; openssl x509 -in "$f" 2>/dev/null || '
                                'openssl x509 -inform DER -in "$f" 2>/dev/null; done; true'], capture_output=True, text=True, check=True).stdout
        assert handed(sb, run) == sorted(subjects(named))
    else:
        assert STORE in run.err, run.err


def test_CA_02_the_root_stage_installs_every_certificate_pem_and_der_into_the_trust_store(sb, certs):
    """CA-02: in the container, every certificate of /opt/ca-certs, PEM or DER, is put as PEM into the
    trust store's certificates directory, and the store is rebuilt (update-ca-certificates)."""
    store = sb.tmp / "store"
    stage, ran = root_stage(sb, certs, store)
    stage.ok()
    installed = sorted(p.name for p in store.iterdir())
    assert len(installed) == 2 and all(n.endswith(".crt") for n in installed), installed
    assert sorted(subjects("".join(p.read_text() for p in store.iterdir()))) == ["DER CA", "PEM CA"]
    assert ran.exists(), "update-ca-certificates never ran"


# --- CA-03 -----------------------------------------------------------------------------------------

def test_CA_03_the_container_points_node_python_and_openssl_at_the_trust_stores_bundle(sb, certs):
    """CA-03: NODE_EXTRA_CA_CERTS, SSL_CERT_FILE and REQUESTS_CA_BUNDLE are each the trust store's
    bundle, /etc/ssl/certs/ca-certificates.crt, for what the boot runs after the root stage."""
    stage, _ = root_stage(sb, certs, sb.tmp / "store", after='sh -c \'echo "NODE=$NODE_EXTRA_CA_CERTS"; '
                          'echo "SSL=$SSL_CERT_FILE"; echo "REQUESTS=$REQUESTS_CA_BUNDLE"\'')
    stage.ok()
    said = dict(line.split("=", 1) for line in stage.out.splitlines() if "=" in line)
    assert {k: said.get(k) for k in ("NODE", "SSL", "REQUESTS")} == {"NODE": BUNDLE, "SSL": BUNDLE, "REQUESTS": BUNDLE}


# --- CA-04 -----------------------------------------------------------------------------------------

def test_CA_04_a_certificates_directory_that_is_not_there_stops_the_run_naming_it(sb):
    """CA-04: CA_CERTS_DIR names nothing: the run stops, the error naming the directory."""
    missing = sb.tmp / "no-such-dir"
    run = sb.plugin("ca-certs", CA_CERTS_DIR=missing)
    assert run.code != 0
    assert str(missing) in run.err, run.err


def test_CA_04_a_certificates_directory_that_is_a_file_stops_the_run_naming_it(sb, certs):
    """CA-04: CA_CERTS_DIR names a file (a certificate even), not a directory: the run stops, naming it."""
    run = sb.plugin("ca-certs", CA_CERTS_DIR=certs / "pem.crt")
    assert run.code != 0
    assert str(certs / "pem.crt") in run.err, run.err


@pytest.mark.parametrize("contents", ["empty", "not certificates", "a subdirectory only"])
def test_CA_04_a_directory_without_a_certificate_stops_the_run_naming_it(sb, certs, contents):
    """CA-04: a directory holding no file openssl reads as a certificate (nothing, files that are no
    certificate, a certificate only in a subdirectory): the run stops, the error naming the directory."""
    d = sb.tmp / "nothing"
    d.mkdir()
    if contents == "not certificates":
        (d / "README").write_text("not a certificate\n")
        (d / "key.pem").write_bytes((sb.tmp / "PEM CA.key").read_bytes())
    elif contents == "a subdirectory only":
        (d / "sub").mkdir()
        (d / "sub/pem.crt").write_bytes((certs / "pem.crt").read_bytes())
    run = sb.plugin("ca-certs", CA_CERTS_DIR=d)
    assert run.code != 0, run.out
    assert str(d) in run.err, run.err


# --- CA-05 -----------------------------------------------------------------------------------------

def test_CA_05_the_host_stage_skips_a_file_that_is_no_certificate_with_a_warning_naming_it(sb, certs):
    """CA-05: a file of the directory that is no certificate: a warning naming the file, the run goes
    on, and the image build and the container get the others."""
    (certs / "notes.txt").write_text("not a certificate\n")
    run = sb.plugin("ca-certs", CA_CERTS_DIR=certs).ok()
    assert str(certs / "notes.txt") in run.err, run.err
    assert handed(sb, run) == ["DER CA", "PEM CA"]
    assert sorted(subjects(run.builds["EXTRA_CA_CERTS"])) == ["DER CA", "PEM CA"]


def test_CA_05_the_root_stage_skips_a_file_that_is_no_certificate_with_a_warning_naming_it(sb, certs):
    """CA-05: in the container, a file of /opt/ca-certs that is no certificate: a warning naming it, the
    others installed into the trust store."""
    (certs / "notes.txt").write_text("not a certificate\n")
    store = sb.tmp / "store"
    stage, _ = root_stage(sb, certs, store)
    stage.ok()
    assert "notes.txt" in stage.err, stage.err
    assert sorted(subjects("".join(p.read_text() for p in store.iterdir()))) == ["DER CA", "PEM CA"]
