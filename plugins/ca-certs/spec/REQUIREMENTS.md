# Requirements of `plugins/ca-certs`

What `plugins/ca-certs` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Plugins

### ca-certs

- **CA-01** The ca-certs plugin shall be off by default and available for any agent.
- **CA-02** Where the ca-certs plugin is enabled, it shall install every certificate, PEM or DER, that install.sh handed over from the host's `/usr/local/share/ca-certificates` (STK-37) into the container's trust store and the image build's, so HTTPS from inside the sandbox and during `docker build` verifies like it does on the host.
- **CA-03** Where the ca-certs plugin is enabled, it shall set `NODE_EXTRA_CA_CERTS`, `SSL_CERT_FILE` and `REQUESTS_CA_BUNDLE` in the container to its trust store's bundle, `/etc/ssl/certs/ca-certificates.crt`.
- **CA-04** If install.sh handed over no file that openssl reads as a certificate (STK-37), then the ca-certs plugin shall stop the run with an error message naming the host's `/usr/local/share/ca-certificates` and `./install.sh`.
- **CA-05** If a file that install.sh handed over (STK-37) is no certificate that openssl reads as PEM or DER, then the ca-certs plugin shall skip it with a warning naming the file and install the others.
