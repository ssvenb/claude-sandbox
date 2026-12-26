"""plugins/ca-certs: the certificates it mounts and bundles."""
import subprocess

import pytest

# --- ca-certs ------------------------------------------------------------------------------

def test_ca_certs_needs_certificates(sb):
    sb.plugin("ca-certs", CA_CERTS_DIR=sb.tmp / "none").dies("its certificates directory is not there")
    (sb.tmp / "empty").mkdir()
    sb.plugin("ca-certs", CA_CERTS_DIR=sb.tmp / "empty").dies("No certificates")
    (sb.tmp / "empty/README").write_text("not a certificate")
    sb.plugin("ca-certs", CA_CERTS_DIR=sb.tmp / "empty").dies("No certificates")


@pytest.fixture
def ca_dir(sb):
    d = sb.tmp / "cas"
    d.mkdir()
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=Test CA",
                    "-days", "1", "-keyout", sb.tmp / "k.pem", "-out", d / "pem.crt"],
                   check=True, capture_output=True)
    subprocess.run(["openssl", "x509", "-in", d / "pem.crt", "-outform", "DER", "-out", d / "der.crt"],
                   check=True, capture_output=True)
    return d


def test_ca_certs_mounts_and_bundles_pem_and_der(sb, ca_dir):
    run = sb.plugin("ca-certs", CA_CERTS_DIR=ca_dir).ok()
    assert set(run.files) == {"/opt/ca-certs"} and all(b"BEGIN CERTIFICATE" in pem for pem in run.files["/opt/ca-certs"].values())
    assert run.builds["EXTRA_CA_CERTS"].count("-----BEGIN CERTIFICATE-----") == 2


def test_ca_certs_skips_files_that_are_not_certificates(sb, ca_dir):
    (ca_dir / "README").write_text("not a certificate")
    run = sb.plugin("ca-certs", CA_CERTS_DIR=ca_dir).ok()
    assert f"⚠️  ca-certs: 1 of 3 certificates skipped, not certificates openssl can read: {ca_dir}/README;" in run.err
    assert run.builds["EXTRA_CA_CERTS"].count("-----BEGIN CERTIFICATE-----") == 2


def test_ca_certs_says_the_files_it_skips_on_one_line(sb, ca_dir):
    """LOG-27: several files skipped: one warning naming how many of how many, and which."""
    (ca_dir / "README").write_text("not a certificate")
    (ca_dir / "notes").write_text("neither")
    run = sb.plugin("ca-certs", CA_CERTS_DIR=ca_dir).ok()
    warned = [line for line in run.err.splitlines() if "⚠️" in line]
    assert warned == [f"⚠️  ca-certs: 2 of 4 certificates skipped, not certificates openssl can read: "
                      f"{ca_dir}/README, {ca_dir}/notes; the run goes on without them"], run.err


def test_ca_certs_takes_what_the_directorys_glob_does(sb, ca_dir):
    """As a shell's `*` does: no hidden file, no subdirectory, every certificate in name order; and nothing is said of what it leaves out."""
    (ca_dir / ".hidden").write_text("not a certificate")
    (ca_dir / "sub").mkdir()
    run = sb.plugin("ca-certs", CA_CERTS_DIR=ca_dir).ok()
    assert "ca-certs" not in run.err and run.builds["EXTRA_CA_CERTS"].count("-----BEGIN CERTIFICATE-----") == 2
    assert run.builds["EXTRA_CA_CERTS"].endswith("-----END CERTIFICATE-----\n")
