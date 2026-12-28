# A PEM and a DER certificate, and a file that is neither.
mkdir -p /opt/ca-certs
openssl req -x509 -newkey rsa:2048 -nodes -subj "/CN=Sandbox E2E PEM CA" -days 30 \
  -keyout /dev/null -out /opt/ca-certs/e2e-pem.crt 2>/dev/null
openssl req -x509 -newkey rsa:2048 -nodes -subj "/CN=Sandbox E2E DER CA" -days 30 \
  -keyout /dev/null -outform DER -out /opt/ca-certs/e2e-der.cer 2>/dev/null
echo "not a certificate" >/opt/ca-certs/README
