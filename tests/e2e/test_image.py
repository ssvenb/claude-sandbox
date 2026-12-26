"""Boot the real image: everything that needs root, a PID namespace or the image's own layout.

Needs a sandbox image built from the Dockerfile with every plugin installed (ENABLED_PLUGINS
empty), named by SANDBOX_E2E_IMAGE; SANDBOX_E2E_AGENT says which agent it was built for. A
test layer (tests/e2e/Dockerfile) adds a stand-in agent that reports how it was launched and then
runs a probe as the agent user.
"""
import json
import os
import subprocess
import time

import pytest
from support.harness import REPO

from acceptance.services import SANDBOX, open_run, own_block, prepare, service_daemon, token  # noqa: F401
from interfaces.service.host.client import TOKEN_VARIABLE

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
AGENT = os.environ.get("SANDBOX_E2E_AGENT", "claude")
MANAGED = json.loads((REPO / "agents" / AGENT / "agent.json").read_text()).get("managedSettings")  # none: deepseek
PREFIX = json.loads((REPO / "agents" / AGENT / "agent.json").read_text())["git"]["branchPrefix"]
# DeepSeek Harness has no terminal interface: its launch.sh refuses one, so a boot into the stand-in
# agent, which every terminal test below is, is not its to run.
TERMINAL = AGENT != "deepseek"
ROLE_BRIEFING = "## Coding agent\n\nEvery change comes with tests."  # what a role of roles.json says
pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set")


@pytest.fixture(scope="module")
def image():
    tag = f"sandbox-e2e-test:{AGENT}"
    done = subprocess.run(["docker", "build", "-q", "-t", tag, "--build-arg", f"IMAGE={BASE}",
                           "-f", "tests/e2e/Dockerfile", "."], cwd=REPO, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return tag


class Boot:
    def __init__(self, stdout, stderr, code):
        self.code = code
        before, marker, after = stdout.partition("E2E-REPORT ")
        assert marker, f"the agent never started (exit {code}):\n{stdout}\n{stderr}"
        line, _, self.out = after.partition("\n")
        self.log = before + stderr
        report = json.loads(line)
        self.argv, self.env, self.uid = report["argv"], report["env"], report["uid"]
        self.groups, self.cwd = report["groups"], report["cwd"]

    @property
    def briefing(self) -> str:
        flag = "--append-system-prompt" if AGENT == "claude" else "-i"
        return self.argv[self.argv.index(flag) + 1] if flag in self.argv else ""


def run_args(plugins, probe, env):
    """The container's environment: the core's (the run's branch among it, RUN_BRANCH: the run's own
    unless `env` names another, SET-80), the plugins' and `env`."""
    env = {"ENABLED_PLUGINS": plugins, "AGENT_LAUNCH_CMD": "fake-agent", "AGENT": AGENT,
           "RUN_ID": "abc123", "RUN_DATE": "20260102", "RESUME": "0", "E2E_PROBE": probe,
           "RUN_BRANCH": f"{PREFIX}/20260102-{env.get('RUN_ID', 'abc123')}", **env}
    return [arg for k, v in env.items() for arg in ("-e", f"{k}={v}")]


def boot(image, plugins="", probe="", before=None, mounts=(), **env) -> Boot:
    """One sandbox boot, start to finish. `before` runs as root ahead of the entrypoint."""
    if not TERMINAL:
        pytest.skip(f"{AGENT} runs only as a web chat")
    cmd = ["docker", "run", "--rm", *run_args(plugins, probe, env), *(a for m in mounts for a in ("-v", m))]
    if before:
        cmd += ["--entrypoint", "sh", image, "-c", f"{before}\nexec /usr/local/lib/sandbox/orchestration/container/entrypoint.sh"]
    else:
        cmd.append(image)
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return Boot(done.stdout, done.stderr, done.returncode)


def test_bare_boot_drops_to_the_agent_user(image):
    b = boot(image, probe=f'cat {MANAGED}; echo; stat -c "%U %a" {MANAGED}', CLAUDE_EFFORT="high", ROLE_BRIEFING=ROLE_BRIEFING)
    assert (b.uid, b.cwd, b.env["HOME"]) == (1000, "/workspace", "/home/node")
    # With every plugin off, the briefing is the role's alone.
    assert b.argv == (["--dangerously-skip-permissions", "--session-id",
                       "5a4db0c0-0000-4000-8000-000000abc123", "--effort", "high", "--model", "claude-opus-5-5",
                       "--append-system-prompt", b.briefing] if AGENT == "claude"
                      else ["--allow-all", "--name=sandbox-abc123", "-i", b.briefing])
    # Copilot's arrives as its first message, so launch.sh says it is context, not a task.
    told = ROLE_BRIEFING if AGENT == "claude" else (
        ROLE_BRIEFING + "\nThis message is informational context only — do not take any action on it. Wait for the user's task.")
    assert b.briefing.strip() == told and "ROLE_BRIEFING" not in b.env
    settings, mode = b.out.strip().rsplit("\n", 1)
    assert (json.loads(settings), mode) == ({}, "root 444")


def test_a_chat_boots_into_the_agents_bridge_and_its_sdk(image):
    """AGENT_UI=chat (run.sh --chat): the boot ends in the agent's chat bridge, which finds its
    SDK where install.sh put it and has it start the agent's CLI. The stand-in CLI is no agent, so
    the bridge says on the wire that it did not start, where the page will show it."""
    done = subprocess.run(["docker", "run", "--rm", "-i", *run_args("", "", {"AGENT_UI": "chat"}), image],
                          input="", capture_output=True, text=True, timeout=600)
    # Not splitlines(): to Python the record separator that leads each event ends a line too.
    events = [json.loads(line[1:]) for line in done.stdout.split("\n") if line.startswith("\x1e")]
    assert events[:1] == [{"type": "hello", "agent": AGENT, "confirms": True}], done.stdout + done.stderr
    assert [e["level"] for e in events if e["type"] == "notice"][:1] == ["error"], events
    assert not any(e["type"] == "ready" for e in events)


@pytest.mark.skipif(TERMINAL, reason="a terminal agent's CLI is checked in its boot, below")
def test_a_chat_only_agents_cli_runs_on_the_sandboxs_node(image):
    done = subprocess.run(["docker", "run", "--rm", "--entrypoint", "sh", image, "-c", "dsh --version"],
                          capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_agent_cli_and_every_plugins_tools_are_installed(image):
    tools = ["/usr/bin/gh", "docker", "gcloud", "qemu-img", "cloud-localds", "sudo",
             "terraform", "ruff", "chromium", "/usr/local/bin/netbird", "openconnect", "dnsmasq", "ip", "ssh", "vm", AGENT]
    if AGENT == "claude":
        tools.append("playwright-mcp")
    probe = (f"for t in {' '.join(tools)}; do command -v $t >/dev/null || echo missing $t; done\n"
             f"ls /usr/bin/qemu-system-* >/dev/null || echo missing qemu-system\n"
             f"{AGENT} --version >/dev/null || echo broken {AGENT}\n"
             f"ssh -V 2>/dev/null || echo broken ssh\n"  # gcp-vm's `ssh vm`
             f"vm >/dev/null 2>&1; [ $? = 1 ] || echo broken vm")  # its usage, on the image's python3
    assert boot(image, probe=probe).out == ""


def test_the_agent_has_no_node_until_the_project_names_one(image):
    """The sandbox's own Node runs the agent's CLI, off the agent's PATH: its shell has none."""
    probe = ('for t in node npm npx corepack; do command -v $t >/dev/null && echo has $t; done\n'
             '"$SANDBOX_NODE" --version')
    out = boot(image, probe=probe).out.splitlines()
    assert len(out) == 1 and out[0].startswith("v24."), out


def test_project_setups_node_is_the_agents_and_leaves_the_cli_on_its_own(image):
    """project-setup's install.sh with "node": "22", run as root before the boot instead of at build."""
    probe = (f"command -v node; command -v npm\nnode --version\nnpm --version >/dev/null 2>&1 && echo npm runs\n"
             f"{AGENT} --version >/dev/null 2>&1 && echo cli runs\n\"$SANDBOX_NODE\" --version")
    b = boot(image, probe=probe,
             before="BUILD_TOOLS= BUILD_NODE=22 sh /opt/plugins/project-setup/install.sh >/dev/null")
    out = b.out.splitlines()
    assert out[:2] == ["/opt/node/bin/node", "/opt/node/bin/npm"], b.out + b.log
    assert out[2].startswith("v22.") and out[-1].startswith("v24."), b.out
    assert out[3:5] == ["npm runs", "cli runs"], b.out


def test_the_agent_does_not_edit_its_guardrails_by_accident(image):
    probe = f"""touch /opt/plugins/x 2>/dev/null && echo plugins writable
touch /opt/agents/x 2>/dev/null && echo agents writable
rm -f {MANAGED} 2>/dev/null; [ -f {MANAGED} ] || echo policy removed
[ -x /opt/plugins/git-workspace/bin/hooks/pre-push ] || echo hook not executable"""
    assert boot(image, "git-workspace", probe).out == ""


def test_NB_14_netbird_enrols_with_the_setup_key_in_run_credentials(image):
    b = boot(image, "vpn", "cat /var/log/netbird-up.args", VPN_SERVICES="netbird", NB_MANAGEMENT_URL="https://nb.example")
    assert not any("e2e-setup-key" in v for v in b.env.values())
    # Its resolver beside the plugin's dnsmasq, which answers names without a dot from Docker's (NET-02): said only once that one runs.
    assert b.out.strip() == ("up --setup-key e2e-setup-key --hostname sandbox-abc123 --dns-resolver-address 127.0.0.2:5053 "
                             "--management-url https://nb.example")
    assert b.env["NB_ENROLLED"] == "1" and "NetBird peer named sandbox-abc123" in b.briefing


def test_a_failed_netbird_enrolment_still_boots(image):
    b = boot(image, "vpn", VPN_SERVICES="netbird", E2E_NETBIRD_FAIL=1)
    assert b.env["NB_ENROLLED"] == "0" and "failed to join its NetBird mesh" in b.briefing


def test_an_anyconnect_service_that_cannot_connect_still_boots(image):
    """AC-14 in the image: no session to connect on (none in /run/credentials), the boot goes on and
    the agent is told what is not reachable."""
    b = boot(image, "vpn", VPN_SERVICES="anyconnect", VPN_AC_SERVER="vpn.example", VPN_AC_ROUTES="10.99.0.0/16",
             VPN_AC_DOMAINS="corp.example")
    assert b.env["VPN_AC_CONNECTED"] == "0"
    assert "failed to connect to the AnyConnect VPN at vpn.example" in b.briefing and "10.99.0.0/16" in b.briefing


def test_openconnects_script_runs_as_the_image_ships_it(image):
    """openconnect runs the --script the AnyConnect root stage passes with `/bin/sh -c`: under the
    image's permissions (a plugin's files 444 but bin/'s) it must still run (exit 0, not 126)."""
    probe = r"""cmd=$(sed -n 's/.*--script "\([^"]*\)".*/\1/p' /opt/plugins/vpn/container/anyconnect-root.sh)
PLUGIN_DIR=/opt/plugins/vpn
eval "cmd=\"$cmd\""
echo "cmd=$cmd"
/bin/sh -c "$cmd" >/dev/null 2>&1; echo "exit=$?"
"""
    out = boot(image, "", probe).out
    assert "exit=0" in out and "cmd=/bin/sh /opt/plugins/vpn/container/anyconnect-script.sh" in out, out


GIT_PROBE = ("cd /workspace; git rev-parse --abbrev-ref HEAD; git config user.name; git config user.email; "
             "git log -1 --format=%s; stat -c %U .")


def test_git_workspace_creates_the_runs_branch(image):
    b = boot(image, "git-workspace", GIT_PROBE, REPO_URL="/srv/origin.git", BASE_BRANCH="main", BRANCH_GUARD="1")
    branch = f"{PREFIX}/20260102-abc123"
    name = json.loads((REPO / "agents" / AGENT / "agent.json").read_text())["git"]["userName"]
    assert b.out.splitlines() == [branch, name, f"{AGENT}@sandbox.local", "initial", "node"]
    assert (b.env["AGENT_BRANCH"], b.env["AGENT_BRANCH_PREFIX"]) == (branch, PREFIX)
    assert f"on the branch {branch}, created for this sandbox run (RUN_ID=abc123) off main" in b.briefing
    assert "Only this branch can be pushed: a pre-push hook rejects any other ref." in b.briefing


def test_without_a_repo_the_run_gets_an_empty_one_of_its_own(image):
    b = boot(image, "git-workspace", "cd /workspace; git symbolic-ref --short HEAD; git remote; git config user.email; stat -c %U .",
             BRANCH_GUARD="1")
    assert b.out.splitlines() == [f"{PREFIX}/20260102-abc123", f"{AGENT}@sandbox.local", "node"]
    assert "a new git repository at /workspace, with no remote" in b.briefing
    assert "allows pushes" not in b.briefing


@pytest.fixture
def on_the_service(short_tmp, own_block):  # noqa: F811  the fixture, by name
    """`on_the_service(run_id, plugin)`: the run open on a sandbox service of a HOME of its own, on this user's own
    Docker, and held open: the environment a page command of `plugin` runs with for it (SVC-67)."""
    env = {**os.environ, "HOME": str(short_tmp), "CLAUDE_SANDBOX_BROKER": ""}
    prepare(short_tmp, env)
    daemon = service_daemon(short_tmp, SANDBOX, env)

    def go(run_id, plugin):
        run = f"{run_id}-00000000"
        said = open_run(short_tmp, run, {**env, "RUN_ID": run_id}, SANDBOX[1], agent=AGENT, plugins=[{"name": plugin, "sibling": False}])
        assert "ok" in said, said
        return {**env, "WEB_RUN_ID": run_id, TOKEN_VARIABLE: token(short_tmp, f"plugin:{plugin}@{run}")}
    yield go
    daemon.stop()


def test_the_web_server_lists_a_running_runs_changes_as_its_agent_user(image, on_the_service):
    """changes.py from the host, as the run's executor runs it (WEB_RUN_ID, the plugin's token of the run): into
    the run's container, through the sandbox service, as the agent. The entrypoint renumbers node to the host user's uid, which `docker exec -u node`
    misses: git there would refuse the checkout as someone else's and find no repository."""
    if not TERMINAL:
        pytest.skip(f"{AGENT} runs only as a web chat")
    run_id = os.urandom(3).hex()
    name = f"sandbox-{run_id}"
    subprocess.run(["docker", "run", "-d", "--rm", "--name", name, "--label", f"claude-sandbox.owner={os.getuid()}",
                    *run_args("git-workspace", "touch /workspace/new.txt; exec sleep 300", {"HOST_UID": "4242"}), image],
                   check=True, capture_output=True)
    try:
        for _ in range(120):
            if subprocess.run(["docker", "exec", name, "test", "-e", "/workspace/new.txt"], check=False).returncode == 0:
                break
            time.sleep(1)
        done = subprocess.run([REPO / "plugins/git-workspace/host/changes.py"], env=on_the_service(run_id, "git-workspace"),
                              capture_output=True, text=True, timeout=60, check=False)
        assert done.returncode == 0, done.stderr
        assert json.loads(done.stdout) == [{"path": "new.txt", "status": "A", "removed": 0, "added": 0}]
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, check=False)


def test_an_explicit_branch_prefix_is_also_the_identity(image):
    b = boot(image, "git-workspace", GIT_PROBE, REPO_URL="/srv/origin.git", BASE_BRANCH="main",
             BRANCH_PREFIX="feature", RUN_BRANCH="feature/20260102-abc123")  # the core names the branch by it (SET-23)
    assert b.out.splitlines()[:3] == ["feature/20260102-abc123", "feature", "feature@sandbox.local"]
    b = boot(image, "git-workspace", GIT_PROBE, REPO_URL="/srv/origin.git", BASE_BRANCH="main",
             BRANCH_PREFIX="feature", RUN_BRANCH="feature/20260102-abc123",
             GIT_USER_NAME="Bot", GIT_USER_EMAIL="bot@x")  # the project's identity wins
    assert b.out.splitlines()[:3] == ["feature/20260102-abc123", "Bot", "bot@x"]


def test_without_a_base_branch_the_clones_default_branch_is_cut_from(image):
    b = boot(image, "git-workspace", GIT_PROBE, REPO_URL="/srv/origin.git")  # a URL repo's run
    assert b.out.splitlines()[3] == "initial"
    assert "created for this sandbox run (RUN_ID=abc123) off main" in b.briefing


def test_resume_finds_the_runs_branch_and_its_pull_request(image):
    b = boot(image, "git-workspace", GIT_PROBE, REPO_URL="/srv/origin.git", BASE_BRANCH="main",
             RESUME=1, RUN_ID="dead01", RUN_BRANCH="claude-code/20251231-dead01")  # the name the core kept (SET-79)
    assert b.out.splitlines()[0] == "claude-code/20251231-dead01"   # the day it was created
    assert b.out.splitlines()[3] == "previous work"
    assert "resuming an existing sandbox run (RUN_ID=dead01) on its existing branch claude-code/20251231-dead01" \
        in b.briefing
    assert "A pull request is already open for this branch: #7 https://github.com/e2e/repo/pull/7." in b.briefing


def test_the_branch_guard_lets_the_agent_push_only_its_own_branch(image):
    probe = """cd /workspace && git clone -q --bare /srv/origin.git /tmp/o.git && git remote set-url origin /tmp/o.git
git commit -q --allow-empty -m work
git push -q origin "$AGENT_BRANCH" 2>/dev/null; echo "own=$?"
git push -q origin HEAD:main 2>/dev/null; echo "main=$?"
git push -q --no-verify origin HEAD:main 2>/dev/null; echo "no-verify=$?" """  # a guardrail, not a wall
    assert boot(image, "git-workspace", probe, REPO_URL="/srv/origin.git", BASE_BRANCH="main",
                BRANCH_GUARD="1").out.splitlines() == ["own=0", "main=1", "no-verify=0"]
    assert boot(image, "git-workspace", probe, REPO_URL="/srv/origin.git",
                BASE_BRANCH="main").out.splitlines() == ["own=0", "main=0", "no-verify=0"]


def test_github_logs_gh_in_with_the_runs_token(image):
    """GH-04, GH-06, GH-07, GH-09: what the host minted (the token interface's, here the fixture's)."""
    probe = ("cat /tmp/gh.log; git config --global --get-all credential.https://github.com.helper; "
             "git config --global --get-all credential.https://github.com/e2e/repo.git.helper")
    b = boot(image, "github", probe, REPO_URL="https://github.com/e2e/repo", ROLE_BRIEFING=ROLE_BRIEFING)
    assert b.out.splitlines() == ["auth login --hostname github.com --with-token | ghs_e2e",
                                  "auth setup-git --hostname github.com",
                                  "", "!GH_TOKEN=$(cat /run/credentials/github-token-all) /usr/bin/gh auth git-credential",
                                  "", "!/usr/bin/gh auth git-credential"]
    assert b.briefing.startswith(ROLE_BRIEFING)  # the plugins' briefings follow the role's
    assert "which it may use with these permissions and no others: " in b.briefing and "github-token-all" in b.briefing


def test_github_without_a_token_logs_nothing_in(image):
    """GH-11."""
    b = boot(image, "github", "cat /tmp/gh.log 2>/dev/null; echo done", before="rm /run/credentials/github-token",
             REPO_URL="https://github.com/e2e/repo", ROLE_BRIEFING=ROLE_BRIEFING)
    assert b.out.splitlines() == ["done"] and "## GitHub" not in b.briefing


def test_token_auth_without_kinds_logs_nothing_in(image):
    b = boot(image, "token-auth", "cat /tmp/gh.log 2>/dev/null; echo done")
    assert b.out.splitlines() == ["done"] and "GCE_METADATA_HOST" not in b.env


def test_token_auths_github_app_has_no_container_side(image):
    """gh and git are the github plugin's: token-auth's github-app kind logs nothing in."""
    b = boot(image, "token-auth", "cat /tmp/gh.log 2>/dev/null; echo done", TOKEN_AUTH_KINDS="github-app")
    assert b.out.splitlines() == ["done"]


def test_ca_certs_joins_the_trust_store(image):
    bundle = "/etc/ssl/certs/ca-certificates.crt"
    probe = (f"openssl verify -CAfile {bundle} /opt/ca-certs/e2e-pem.crt\n"
             f"openssl x509 -inform DER -in /opt/ca-certs/e2e-der.cer -out /tmp/der.pem && "
             f"openssl verify -CAfile {bundle} /tmp/der.pem")
    b = boot(image, "ca-certs", probe)
    assert b.out.splitlines() == ["/opt/ca-certs/e2e-pem.crt: OK", "/tmp/der.pem: OK"]
    assert "added 2 extra CA certificate(s)" in b.log and "skipping /opt/ca-certs/README" in b.log
    assert b.env["NODE_EXTRA_CA_CERTS"] == b.env["SSL_CERT_FILE"] == b.env["REQUESTS_CA_BUNDLE"] == bundle


def test_docker_and_device_groups_reach_the_agent(image):
    # No Sysbox here, so the sandbox's own dockerd cannot start: reported, not fatal.
    b = boot(image, "virtualization", "id -nG", VIRTUALIZATION_DOCKER="1", VIRTUALIZATION_KVM="1", KVM_DEVICE_GID=100)
    assert 100 in b.groups
    assert {"docker", "users"} <= set(b.out.split())
    assert "Docker daemon did not start" in b.log


def test_permissions_are_off_until_allowed(image):
    b = boot(image, "permissions", 'sudo -n true 2>/dev/null || echo refused\necho "${NPM_CONFIG_PREFIX-unset}"')
    assert b.out.splitlines() == ["refused", "unset"]


def test_permissions_allow_only_the_chosen_tools(image):
    probe = ("sudo -n apt-get --version >/dev/null && echo apt\n"
             "sudo -n chown node /usr/local/lib/sandbox/interfaces/plugin/container/plugins.sh && echo chown\n"
             'sudo -n true 2>/dev/null || echo refused\necho "$NPM_CONFIG_PREFIX"')
    b = boot(image, "permissions", probe, PERMISSIONS_TOOLS="apt chown", PERMISSIONS_HOME_INSTALLS="1")
    assert b.out.splitlines() == ["apt", "chown", "refused", "/home/node/.npm-global"]
    assert "`sudo` for these only: /usr/bin/apt, /usr/bin/apt-get, /usr/bin/dpkg, " in b.briefing


def test_permissions_full_sudo(image):
    b = boot(image, "permissions", "sudo -n id -u", PERMISSIONS_SUDO="1")
    assert b.out.strip() == "0" and "for any command" in b.briefing


def test_project_setup_runs_as_the_agent(image):
    probe = "cat /workspace/setup-user /workspace/setup-cwd"
    setup = ["id -un > setup-user", "false", "pwd > setup-cwd"]
    b = boot(image, "git-workspace project-setup", probe, REPO_URL="/srv/origin.git", BASE_BRANCH="main",
             PROJECT_SETUP=json.dumps(setup))
    assert b.out.splitlines() == ["node", "/workspace"]
    assert "setup command failed: false" in b.log
    assert ("ran in /workspace during boot, but not all of them succeeded. Failed, so what they install or "
            "build may be missing: `false` (exit status 1).") in b.briefing
    assert "do not repeat them unless something is missing: `id -un > setup-user`; `pwd > setup-cwd`." in b.briefing


def test_entrypoint_hands_the_workspace_to_the_agent(image):
    b = boot(image, "", "stat -c %U /workspace/sub /workspace/sub/f",
             before="mkdir /workspace/sub && touch /workspace/sub/f")
    assert b.out.splitlines() == ["node", "node"]


def test_token_auth_gcp_service_account_serves_the_hosts_token_as_a_metadata_server(image):
    url = "http://$GCE_METADATA_HOST/computeMetadata/v1/instance/service-accounts/default/token"
    b = boot(image, "token-auth", f"curl -sf -H 'Metadata-Flavor: Google' {url}", TOKEN_AUTH_KINDS="gcp-service-account",
             GCP_SERVICE_ACCOUNT="sa@e2e-proj.iam.gserviceaccount.com", GCP_PROJECT="e2e-proj")
    token = json.loads(b.out)
    assert token["access_token"] == "ya29.e2e" and 0 < token["expires_in"] <= 3600
    assert b.env["CLOUDSDK_AUTH_ACCESS_TOKEN_FILE"] == "/run/credentials/gcp-token"
    assert b.env["CLOUDSDK_CORE_PROJECT"] == b.env["GOOGLE_CLOUD_PROJECT"] == "e2e-proj"
    assert "`sa@e2e-proj.iam.gserviceaccount.com` (project `e2e-proj`)" in b.briefing


def test_token_auth_gcp_service_account_without_a_token_fails_the_boot(image):
    cmd = ["docker", "run", "--rm", *run_args("token-auth", "", {"TOKEN_AUTH_KINDS": "gcp-service-account",
                                                                 "GCP_SERVICE_ACCOUNT": "sa@p.iam.gserviceaccount.com",
                                                                 "GCP_PROJECT": "p"}),
           "--entrypoint", "sh", image, "-c", "rm /run/credentials/gcp-token; exec /usr/local/lib/sandbox/orchestration/container/entrypoint.sh"]
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    assert done.returncode == 1 and "gcp-token is missing" in done.stderr
    assert "E2E-REPORT" not in done.stdout


def test_upstream_proxy_reaches_the_upstream_with_the_hosts_credential(image):
    """The core's forwarder (agent-setup.sh) has the route at its loopback port, as the file of the routes
    says, and tunnels to the credential proxy with the container's token (CPX-08)."""
    b = boot(image, "e2e-upstream upstream-proxy",
             "curl -sf -H 'Authorization: Bearer placeholder' http://127.0.0.1:8099/hello", CLAUDE_SANDBOX_SERVICES="credproxy=127.0.0.1:17814")
    seen = json.loads(b.out)
    assert seen["path"] == "/hello" and seen["headers"]["Authorization"] == "Bearer upstream-secret"
    assert "upstream-secret" not in json.dumps(b.env)
    assert "- `api` at http://127.0.0.1:8099" in b.briefing


def test_dev_server_starts_the_projects_server_at_boot(image):
    """And the agent controls it with its MCP tools, as the agent starts them (from
    $AGENT_MCP_SERVERS: python3 -I, the agent service's mcp_tools from $SANDBOX_LIB), not by a
    paragraph of its briefing."""
    call = '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"status","arguments":{}}}'
    probe = ("sleep 2; /opt/plugins/dev-server/bin/sandbox-server status >/dev/null && echo running\n"
             "curl -fsS -o /dev/null http://127.0.0.1:8124/ && echo serving\n"
             "cmd=$(printf '%s' \"$AGENT_MCP_SERVERS\" | jq -r '.\"dev-server\" | [.command] + .args | @sh')\n"
             f"printf '%s\\n' '{call}' | eval \"$cmd\" | jq -r '.result.content[0].text'")
    b = boot(image, "dev-server", probe, DEV_SERVER_COMMAND="python3 -m http.server 8124")
    out = b.out.splitlines()
    assert out[:2] == ["running", "serving"]
    assert out[2].startswith("Running (pid ") and out[2].endswith("): python3 -m http.server 8124"), b.log
    assert "8124" not in b.briefing and "sandbox-server" not in b.briefing
