"""src/contract/host/plugins.sh: what a host.sh or web.sh is sourced with (pass_*, on_exit,
after_host_stages, web_*)."""
import json

import pytest

# --- contract/host/plugins.sh: what a host.sh is sourced with ---------------------------------------

def test_pass_helpers_fill_the_sandboxs_spec_with_typed_entries(sb, tmp_path):
    run = sb.bash(f'SET=value EMPTY=""\npass_env SET EMPTY UNSET\npass_value COMPUTED "a b"\n'
                  f'pass_feature tun\npass_mount "{tmp_path}" /data ro\n'
                  f'pass_mount "{tmp_path}" /rw\npass_port 3000\npass_port 8080 18080 0.0.0.0\n'
                  f'pass_build_arg EXTRA "x y"').ok()
    assert run.spec == ["env:SET=value", "env:COMPUTED=a b", "feature:tun", f"mount:ro:/data:{tmp_path}",
                        f"mount:rw:/rw:{tmp_path}", "port:3000::127.0.0.1", "port:8080:18080:0.0.0.0"]
    assert run.build_args == ["--build-arg", "EXTRA=x y"]


def test_the_spec_is_sandbox_creates_fields(sb, tmp_path):
    """sandbox_docker spec: the entries as the broker's sandbox.create takes them, a value with
    colons, equals signs or newlines included."""
    run = sb.bash(f'pass_value TOKEN "a:b=c\nd"\npass_feature kvm\npass_mount "{tmp_path}" /data ro\npass_port 5173\n'
                  'sandbox_docker spec "${SANDBOX_SPEC[@]}"').ok()
    assert json.loads(run.out) == {"env": {"TOKEN": "a:b=c\nd"}, "features": ["kvm"],
                                   "mounts": [{"source": str(tmp_path), "target": "/data", "readonly": True}],
                                   "ports": [{"container": 5173, "host_port": None, "host_ip": "127.0.0.1"}]}


def test_the_spec_and_a_request_may_come_on_stdin(sb, tmp_path):
    """`-`: what carries a secret, on stdin rather than the command line every user may read (#84)."""
    run = sb.bash('pass_value TOKEN "a b\nc"\npass_feature kvm\n'
                  'printf "%s\\0" "${SANDBOX_SPEC[@]}" | sandbox_docker spec -').ok()
    assert json.loads(run.out) == {"env": {"TOKEN": "a b\nc"}, "features": ["kvm"], "mounts": [], "ports": []}
    run = sb.bash('echo \'{"name": "x", "image": "alpine"}\' | sandbox_docker sandbox.create -')
    assert run.code == 125 and "image 'alpine'" in run.err  # read, checked, refused


@pytest.mark.parametrize("snippet, message", [
    ("pass_feature privileged", "wants the feature 'privileged': there are tun, net_admin, kvm and sysbox"),
    ("pass_port 80x", "pass_port takes port numbers"),
    ('pass_mount "$HOME" /data shared', "pass_mount's mode is ro or rw, not 'shared'"),
    ('pass_mount "$HOME" data', "'data' is not an absolute path without ':'"),
    ('pass_mount "$HOME" /a:b', "'/a:b' is not an absolute path without ':'"),
])
def test_what_a_plugin_cannot_hand_the_sandbox_is_refused_naming_it(sb, snippet, message):
    sb.bash(f"PLUGIN_NAME=demo\n{snippet}").dies("Plugin 'demo'")
    sb.bash(f"PLUGIN_NAME=demo\n{snippet}").dies(message)


def test_mounting_a_missing_path_fails_naming_the_plugin(sb):
    sb.bash("PLUGIN_NAME=demo\npass_mount /no/such/path /x").dies("Plugin 'demo' wants to mount '/no/such/path'")


@pytest.mark.parametrize("ending", ["true", "die boom"])
def test_exit_hooks_all_run_in_order_however_the_run_ends(sb, ending):
    log = sb.tmp / "hooks.log"
    sb.bash(f'on_exit "echo first >>{log}"\non_exit "echo second >>{log}"\n{ending}')
    assert log.read_text() == "first\nsecond\n"


# --- after_host_stages: what runs once every host stage is done -----------------------------------

def test_after_host_stages_runs_once_every_host_stage_is_done(sb, fake_plugins):
    """For a value a plugin of a higher priority sets: one, a low one, sees two's REPO_URL."""
    fake_plugins("one", 'late() { echo "late sees ${REPO_URL:-nothing}"; pass_value LATE 1; }\nafter_host_stages late\n')
    fake_plugins("two", 'REPO_URL=https://github.com/o/r\npass_value TWO 1\n')
    run = sb.bash("plugins_host_stage\nplugins_after_host_stages", PLUGIN_ROOT=fake_plugins.root,
                  ENABLED_PLUGINS="one two").ok()
    assert run.out == "late sees https://github.com/o/r\n" and run.spec == ["env:TWO=1", "env:LATE=1"]


def test_after_host_stages_takes_only_a_function(sb):
    sb.bash("PLUGIN_NAME=demo\nafter_host_stages nope").dies("after_host_stages names 'nope', which is not a shell function")


def test_nothing_after_the_host_stages_by_default(sb):
    assert sb.bash("plugins_after_host_stages").ok().out == ""


def test_web_poll_keeps_the_shortest_interval(sb):
    out = sb.tmp / "web.json"
    sb.bash("""web_poll 120; web_poll 30; web_poll 300
printf '%s' "$WEB_JSON" >'""" + str(out) + "'").ok()
    said = json.loads(out.read_text())
    assert said["poll"] == 30 and "starts" not in said
    sb.bash("type web_start").dies("not found")
    sb.bash("web_poll soon").dies("web_poll takes seconds")


def test_the_kernel_puts_items_in_sections_or_on_a_runs_session_row(sb):
    """web_list makes a section, web_session_item puts an item on a run's row, web_tie_items hands
    a section's items to the run its filter names (null or "" leaves one where it is)."""
    out = sb.tmp / "web.json"
    sb.bash("""web_list Builds '[{"title": "a", "url": "ua", "job": "x/0a1b2c"}, {"title": "b", "url": "ub"}]'
web_session_item 0a1b2c '{"title": "Preview", "url": "up", "ref": "app"}'
PLUGIN_NAME=builds web_run_items '[{"title": "c", "url": "uc", "job": "y/0a1b2c", "on_delete": {"action": "cancel", "arg": "c"}},
                                   {"title": "d", "url": "ud"}]'
web_tie_items '(.job // "") | split("/") | .[1]'
printf '%s' "$WEB_JSON" >'""" + str(out) + "'").ok()
    said = json.loads(out.read_text())
    assert said["lists"] == [{"title": "Builds", "items": [
        {"title": "a", "url": "ua", "job": "x/0a1b2c", "run_id": "0a1b2c"}, {"title": "b", "url": "ub"}]}]
    assert said["session_items"] == [{"title": "Preview", "url": "up", "ref": "app", "run_id": "0a1b2c"}]
    # Run items: tied the same way; each on_delete names the plugin that will do it.
    assert said["run_items"] == [{"title": "c", "url": "uc", "job": "y/0a1b2c", "run_id": "0a1b2c",
                                  "on_delete": {"action": "cancel", "arg": "c", "plugin": "builds"}},
                                 {"title": "d", "url": "ud"}]


def test_the_web_helpers_describe_the_page(sb):
    """web_live_items, web_note, web_checkout, web_command, web_server, web_on_status (whose
    arguments are the command's, options too: jq took `--stat` for its own), and web_map_items
    over the items of sections and of runs alike."""
    out = sb.tmp / "web.json"
    sb.bash("""PLUGIN_NAME=demo
web_list A '[{"title": "a", "url": "u"}]'
web_run_items '[{"title": "r", "url": "v"}]'
web_map_items '.title |= ascii_upcase'
web_live_items /tmp/live.json
web_note "no token"
web_checkout '/m/*-{run_id}'
web_command diff git diff --stat
web_server node server.mjs "a b"
web_on_status ./notify.sh --quiet
printf '%s' "$WEB_JSON" >'""" + str(out) + "'").ok()
    said = json.loads(out.read_text())
    assert said["lists"] == [{"title": "A", "items": [{"title": "A", "url": "u"}]}]
    assert said["run_items"] == [{"title": "R", "url": "v"}]
    assert (said["live"], said["notes"], said["checkout"]) == (["/tmp/live.json"], ["no token"], "/m/*-{run_id}")
    assert said["commands"] == {"demo": {"diff": ["git", "diff", "--stat"]}}
    assert said["servers"] == {"demo": ["node", "server.mjs", "a b"]}
    assert said["on_status"] == {"demo": ["./notify.sh", "--quiet"]}


def test_a_later_plugin_takes_what_an_earlier_one_handed_the_sandbox(sb):
    """plugin_spec: only what that plugin's host stage added; plugin_siblings: the enabled
    ones whose manifest says "sibling": true, once their host stage ran."""
    root = sb.tmp / "plugins"
    for name, manifest, host in (
            ("proxy", {"sibling": True}, "pass_feature net_admin\npass_value P 1\n"),
            ("plain", {}, "pass_feature kvm\n"),
            ("taker", {}, ('plugin_spec proxy\necho "took ${PLUGIN_SPEC[*]}"\n'
                           'echo "siblings $(plugin_siblings | paste -sd, -)"\n')),
            ("late", {"sibling": True}, "pass_feature tun\n")):
        (root / name).mkdir(parents=True)
        (root / name / "plugin.json").write_text(json.dumps(manifest))
        (root / name / "host.sh").write_text(host)
    run = sb.bash("plugins_host_stage", PLUGIN_ROOT=root, ENABLED_PLUGINS="proxy plain taker late").ok()
    assert "took feature:net_admin env:P=1\nsiblings proxy\n" in run.out
    (root / "taker/host.sh").write_text("plugin_spec late\n")
    sb.bash("plugins_host_stage", PLUGIN_ROOT=root, ENABLED_PLUGINS="proxy taker late").dies(
        "Plugin 'taker' wants what 'late' hands the sandbox, but 'late' is not enabled or comes after it.")


def test_a_plugin_may_hand_a_sibling_other_than_what_it_hands_the_sandbox(sb):
    """sibling_pass: once a plugin calls it, a sibling takes only what that plugin handed through
    it (nothing, if it was called without arguments), and the sandbox never gets that."""
    root = sb.tmp / "plugins"
    for name, host in (
            ("own", "pass_value S 1\nsibling_pass pass_value D 2\nsibling_pass pass_feature tun\n"),
            ("none", "pass_value S 3\nsibling_pass\n"),
            ("same", "pass_value S 4\n"),
            ("taker", 'for p in own none same; do plugin_spec $p; echo "$p:${PLUGIN_SPEC[*]}"; done\n')):
        (root / name).mkdir(parents=True)
        (root / name / "plugin.json").write_text(json.dumps({"sibling": True}))
        (root / name / "host.sh").write_text(host)
    run = sb.bash("plugins_host_stage", PLUGIN_ROOT=root, ENABLED_PLUGINS="own none same taker").ok()
    assert "own:env:D=2 feature:tun\nnone:\nsame:env:S=4\n" in run.out
    assert run.spec == ["env:S=1", "env:S=3", "env:S=4"]


@pytest.mark.parametrize("call, message", [
    ("sibling_pass echo hi", "sibling_pass takes a pass_ helper (pass_env, pass_value, pass_mount, pass_feature, pass_port), not 'echo'"),
    ("sibling_pass pass_feature bogus", "wants the feature 'bogus'"),
])
def test_sibling_pass_takes_only_the_pass_helpers(sb, call, message):
    sb.bash(f"PLUGIN_NAME=demo\n{call}").dies(message)


def test_the_agents_home_spec_is_kept_for_a_sibling(sb):
    agent = sb.tmp / "agent"
    agent.mkdir()
    (agent / "home.sh").write_text('pass_mount "$HOME" /home/node\n')
    run = sb.bash('pass_value BEFORE 1\nagent_home_stage\npass_value AFTER 1\necho "${AGENT_HOME_SPEC[*]}"', AGENT_DIR=agent).ok()
    home = f"mount:rw:/home/node:{sb.home}"
    assert run.out == home + "\n" and run.spec == ["env:BEFORE=1", home, "env:AFTER=1"]
    assert sb.bash('agent_home_stage\necho "[${AGENT_HOME_SPEC[*]}]"', AGENT_DIR=sb.tmp).ok().out == "[]\n"


@pytest.mark.parametrize("enabled, web, message", [
    ("other", None, "Plugin 'demo' is not enabled for this project."),
    ("demo", None, "Plugin 'demo' has no web.sh."),
    ("demo", "web_note 'Not allowed: 403'\n", "❌ Not allowed: 403"),
    ("demo", "false\n", "❌ demo did not do 'close'"),
])
def test_a_web_action_fails_unless_its_plugin_says_it_did_it(sb, enabled, web, message):
    root = sb.tmp / "plugins"
    (root / "demo").mkdir(parents=True)
    if web:
        (root / "demo/web.sh").write_text(web)
    sb.bash("plugins_web_action demo close 3", PLUGIN_ROOT=root, ENABLED_PLUGINS=enabled).dies(message)


def test_project_plugin_setting_without_a_project_file_is_the_default(sb):
    assert sb.bash('echo "[$(project_plugin_setting demo .x dflt)][$(project_plugin_setting demo .x)]"').ok().out == "[dflt][]\n"
