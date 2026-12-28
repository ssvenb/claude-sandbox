"""The plugin in the real image, booted (tests/support/image.py): tests/e2e/test_plugins.py runs these with the image's own."""
from support.image import boot


def test_ca_certs_joins_the_trust_store(image):
    bundle = "/etc/ssl/certs/ca-certificates.crt"
    probe = (f"openssl verify -CAfile {bundle} /opt/ca-certs/e2e-pem.crt\n"
             f"openssl x509 -inform DER -in /opt/ca-certs/e2e-der.cer -out /tmp/der.pem && "
             f"openssl verify -CAfile {bundle} /tmp/der.pem")
    b = boot(image, "ca-certs", probe)
    assert b.out.splitlines() == ["/opt/ca-certs/e2e-pem.crt: OK", "/tmp/der.pem: OK"]
    assert "added 2 extra CA certificate(s)" in b.log and "skipping /opt/ca-certs/README" in b.log
    assert b.env["NODE_EXTRA_CA_CERTS"] == b.env["SSL_CERT_FILE"] == b.env["REQUESTS_CA_BUNDLE"] == bundle
