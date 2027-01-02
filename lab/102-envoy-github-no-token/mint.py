"""Mints a GitHub App installation token for one repository, as the token-auth plugin does (TOK-21): a JWT signed with the
App's private key (RS256), then POST /app/installations/{id}/access_tokens scoped to the repo. Prints the token.
Usage: mint.py <app_id> <private_key.pem> <owner/repo> [perm=access...]  — run OUTSIDE the container (it needs the key)."""
import base64, json, os, sys, time, urllib.request, ssl
try:
    from cryptography.hazmat.primitives import serialization, hashes
    from cryptography.hazmat.primitives.asymmetric import padding
except Exception:
    print("need: pip install cryptography", file=sys.stderr); sys.exit(2)
app_id, keyfile, repo = sys.argv[1], sys.argv[2], sys.argv[3]
owner, name = repo.split("/")
def b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=")
key = serialization.load_pem_private_key(open(keyfile,"rb").read(), password=None)
now = int(time.time())
hdr = b64(json.dumps({"alg":"RS256","typ":"JWT"}).encode())
pl  = b64(json.dumps({"iat":now-60,"exp":now+540,"iss":app_id}).encode())
sig = b64(key.sign(hdr+b"."+pl, padding.PKCS1v15(), hashes.SHA256()))
jwt = (hdr+b"."+pl+b"."+sig).decode()
def api(path, method="GET", data=None, token=None, jwt=None):
    req = urllib.request.Request("https://api.github.com"+path, method=method,
        data=json.dumps(data).encode() if data else None,
        headers={"Accept":"application/vnd.github+json","Authorization":f"Bearer {jwt or token}","User-Agent":"lab-mint","X-GitHub-Api-Version":"2022-11-28"})
    return json.load(urllib.request.urlopen(req, timeout=15))
inst = api(f"/repos/{owner}/{name}/installation", jwt=jwt)
body = {"repositories":[name]}
tok = api(f"/app/installations/{inst['id']}/access_tokens", "POST", body, jwt=jwt)
print(tok["token"])
