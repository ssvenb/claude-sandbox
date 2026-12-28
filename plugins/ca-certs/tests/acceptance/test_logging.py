"""Acceptance tests of REQUIREMENTS.md › Logging as the ca-certs plugin's host stage does it: a
certificate skipped is a warning to the run's user, `⚠️  ca-certs: MESSAGE` (LOG-02, LOG-05, CA-05),
and several skipped are one line naming how many of how many and which, not a line each (LOG-27)."""
import re
import subprocess

STAMPED = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d (ERROR|WARNING|INFO|DEBUG) ([a-z][\w .-]*): (.*)$")


def certificate(path, cn, sb):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", f"/CN={cn}", "-days", "1",
                    "-keyout", str(sb.tmp / f"{cn}.key"), "-out", str(path)], check=True, capture_output=True)


def test_LOG_02_LOG_05_a_skipped_certificate_is_a_warning_naming_ca_certs_first(sb):
    """LOG-02, LOG-05 (CA-05): a file that is no certificate: the run is warned on standard error with
    `⚠️  ca-certs: MESSAGE` naming the file, and goes on."""
    d = sb.tmp / "certs"
    d.mkdir()
    certificate(d / "a.crt", "A CA", sb)
    (d / "notes.txt").write_text("not a certificate\n")
    run = sb.plugin("ca-certs", SANDBOX_HOST_CERTIFICATES=d).ok()
    warned = [line for line in run.err.splitlines() if "⚠️" in line]
    assert warned and all(line.startswith("⚠️  ca-certs: ") for line in warned), f"LOG-02: {warned}\n{run.err}"
    assert any("notes.txt" in line for line in warned), run.err
    assert "⚠️" not in run.out, f"LOG-02: a warning on standard output:\n{run.out}"


def test_LOG_27_several_skipped_certificates_are_one_line_naming_how_many_of_how_many_and_which(sb):
    """LOG-27 (CA-05, LOG-05): two of four files are no certificate: one warning line for the
    operation naming both, not a line each; a diagnostic line of it, where written, says `2 of 4`."""
    d = sb.tmp / "certs"
    d.mkdir()
    certificate(d / "a.crt", "A CA", sb)
    certificate(d / "b.crt", "B CA", sb)
    (d / "notes.txt").write_text("not a certificate\n")
    (d / "readme.md").write_text("neither\n")
    run = sb.plugin("ca-certs", SANDBOX_HOST_CERTIFICATES=d).ok()
    naming = [line for line in run.err.splitlines() if "notes.txt" in line or "readme.md" in line]
    warned = [line for line in naming if "⚠️" in line]
    assert len(warned) == 1, f"LOG-27: not one warning for the certificates skipped:\n{run.err}"
    assert "notes.txt" in warned[0] and "readme.md" in warned[0], warned[0]
    logged = [m.groups() for m in map(STAMPED.match, naming) if m]
    assert len(logged) <= 1, f"LOG-27: a diagnostic line a certificate:\n{run.err}"
    if logged:
        assert logged[0][1] == "ca-certs" and "2 of 4" in logged[0][2] and "notes.txt" in logged[0][2] \
            and "readme.md" in logged[0][2], f"LOG-27: {logged[0]}"
