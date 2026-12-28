"""plugins/ca-certs: the certificates it mounts and bundles."""
import subprocess

import pytest

# --- ca-certs ------------------------------------------------------------------------------

def test_ca_certs_needs_certificates(sb):
    why = "./install.sh handed over no certificate of /usr/local/share/ca-certificates"
    sb.plugin("ca-certs").dies(why)
    (sb.tmp / "empty").mkdir()
    sb.plugin("ca-certs", SANDBOX_HOST_CERTIFICATES=sb.tmp / "empty").dies(why)
    (sb.tmp / "empty/README").write_text("not a certificate")
    sb.plugin("ca-certs", SANDBOX_HOST_CERTIFICATES=sb.tmp / "empty").dies(why)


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
    run = sb.plugin("ca-certs", SANDBOX_HOST_CERTIFICATES=ca_dir).ok()
    assert set(run.files) == {"/opt/ca-certs"} and all(b"BEGIN CERTIFICATE" in pem for pem in run.files["/opt/ca-certs"].values())
    assert run.builds["EXTRA_CA_CERTS"].count("-----BEGIN CERTIFICATE-----") == 2


def test_ca_certs_skips_files_that_are_not_certificates(sb, ca_dir):
    (ca_dir / "README").write_text("not a certificate")
    run = sb.plugin("ca-certs", SANDBOX_HOST_CERTIFICATES=ca_dir).ok()
    assert "⚠️  ca-certs: 1 of 3 certificates skipped, not certificates openssl can read: README;" in run.err
    assert run.builds["EXTRA_CA_CERTS"].count("-----BEGIN CERTIFICATE-----") == 2


def test_ca_certs_says_the_files_it_skips_on_one_line(sb, ca_dir):
    """LOG-27: several files skipped: one warning naming how many of how many, and which."""
    (ca_dir / "README").write_text("not a certificate")
    (ca_dir / "notes").write_text("neither")
    run = sb.plugin("ca-certs", SANDBOX_HOST_CERTIFICATES=ca_dir).ok()
    warned = [line for line in run.err.splitlines() if "⚠️" in line]
    assert warned == ["⚠️  ca-certs: 2 of 4 certificates skipped, not certificates openssl can read: "
                      "README, notes; the run goes on without them"], run.err


def test_ca_certs_takes_those_of_the_directories_there_too(sb, ca_dir):
    """Each under a name of its own; one that is none is named by its path."""
    (ca_dir / "sub/deeper").mkdir(parents=True)
    (ca_dir / "sub/pem.crt").write_bytes((ca_dir / "pem.crt").read_bytes())
    (ca_dir / "sub/deeper/notes").write_text("not a certificate")
    run = sb.plugin("ca-certs", SANDBOX_HOST_CERTIFICATES=ca_dir).ok()
    assert sorted(run.files["/opt/ca-certs"]) == ["der.crt", "pem-2.crt", "pem.crt"] and "1 of 4 certificates skipped, not certificates openssl can read: sub/deeper/notes;" in run.err
    assert run.builds["EXTRA_CA_CERTS"].count("-----BEGIN CERTIFICATE-----") == 3 and run.builds["EXTRA_CA_CERTS"].endswith("-----END CERTIFICATE-----\n")
