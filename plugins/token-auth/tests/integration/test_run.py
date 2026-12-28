"""A run with a token of the plugin's, end to end: what its host stage, its minter and the credentials service make of one, with `docker` and the minter stood in for."""
import json
import re
import shutil

from support.harness import REPO
from support.runs import BASE, calls, env_of
from support.standins import PLUGINS


def test_token_auth_mints_a_token_and_mounts_it_for_the_run(sb, run_sh):
    """The tokens list, end to end: the entry resolved and filled, only its kind built in, its token
    minted on the host after every host stage and mounted read-only."""
    root = sb.tmp / "plugins"
    root.mkdir()
    for p in PLUGINS.iterdir():
        (root / p.name).symlink_to(p)
    shutil.copytree(REPO / "plugins/token-auth", root / "token-auth")
    (root / "token-auth/gcp-service-account/mint.py").write_text('#!/bin/sh\necho "ya29.for-$GCP_SERVICE_ACCOUNT"\n')
    auth = json.loads(run_sh.auth.read_text())
    run_sh.auth.write_text(json.dumps({**auth, "data": {"type": "gcp-service-account",
                                                                   "serviceAccount": "sa@p.iam.gserviceaccount.com"}}))
    uploaded = run_sh.auth.parent / "auth-files/data/credential"
    uploaded.parent.mkdir(parents=True)
    uploaded.write_text(json.dumps({"type": "service_account", "client_email": "sa@p.iam.gserviceaccount.com"}))
    config = json.loads(json.dumps(BASE))
    config["plugins"]["token-auth"] = {"tokens": [{"kind": "gcp-service-account", "auth": "data"}]}
    run_sh.own(plugins_dir=root)
    done = run_sh(config=config)
    assert done.returncode == 0, done.stderr
    [build], [run] = calls(done, "build"), calls(done, "run")
    assert "TOKEN_AUTH_KINDS=gcp-service-account" in build
    env = env_of(run)
    assert (env["GCP_SERVICE_ACCOUNT"], env["GCP_PROJECT"]) == ("sa@p.iam.gserviceaccount.com", "p")
    assert any(re.fullmatch(r"\S+/credentials:/run/credentials:ro", a) for a in run["HostConfig"]["Binds"])
    assert "🔑 Credentials: gcp-token" in done.stdout and "🔐 Authentication: data" in done.stdout
