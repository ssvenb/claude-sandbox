"""src/services/sandbox/host/spec.sh: what a host stage is sourced with to hand the sandbox something
(pass_*, sibling_pass, spec_owner), the host's Docker (sandbox_docker), and what runs later
(after_host_stages, on_exit)."""
import json

import pytest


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
    sb.bash(f"spec_owner demo \"Plugin 'demo'\"\n{snippet}").dies("Plugin 'demo'")
    sb.bash(f"spec_owner demo \"Plugin 'demo'\"\n{snippet}").dies(message)


def test_mounting_a_missing_path_fails_naming_the_plugin(sb):
    sb.bash("spec_owner demo \"Plugin 'demo'\"\npass_mount /no/such/path /x").dies("Plugin 'demo' wants to mount '/no/such/path'")


@pytest.mark.parametrize("ending", ["true", "die boom"])
def test_exit_hooks_all_run_in_order_however_the_run_ends(sb, ending):
    log = sb.tmp / "hooks.log"
    sb.bash(f'on_exit "echo first >>{log}"\non_exit "echo second >>{log}"\n{ending}')
    assert log.read_text() == "first\nsecond\n"


def test_after_host_stages_takes_only_a_function(sb):
    sb.bash("after_host_stages nope").dies("after_host_stages names 'nope', which is not a shell function")


def test_nothing_after_the_host_stages_by_default(sb):
    assert sb.bash("stage_run_after_host").ok().out == ""


@pytest.mark.parametrize("call, message", [
    ("sibling_pass echo hi", "sibling_pass takes a pass_ helper (pass_env, pass_value, pass_mount, pass_feature, pass_port), not 'echo'"),
    ("sibling_pass pass_feature bogus", "wants the feature 'bogus'"),
])
def test_sibling_pass_takes_only_the_pass_helpers(sb, call, message):
    sb.bash(f"spec_owner demo \"Plugin 'demo'\"\n{call}").dies(message)


def test_entries_are_their_owners_and_a_sibling_takes_them_by_owner(sb):
    """spec_owner / spec_of: whoever sources a stage says whose entries follow; a container beside
    the sandbox takes an owner's, or only what that owner passed through sibling_pass."""
    run = sb.bash("pass_value NOBODY 0\n"
                  "spec_owner one \"Plugin 'one'\"\npass_value A 1\npass_feature tun\n"
                  "spec_owner two \"Plugin 'two'\"\npass_value B 2\nsibling_pass pass_value ONLY_SIBLINGS 3\n"
                  "spec_owner\npass_value AFTER 4\n"
                  'spec_of one; echo "one: ${SPEC_OF[*]}"\nspec_of two; echo "two: ${SPEC_OF[*]}"\n'
                  'spec_of one two; echo "both: ${SPEC_OF[*]}"\nspec_staged one && echo staged\nspec_staged three || echo "not staged"').ok()
    assert run.out == "one: env:A=1 feature:tun\ntwo: env:ONLY_SIBLINGS=3\nboth: env:A=1 feature:tun env:ONLY_SIBLINGS=3\nstaged\nnot staged\n"
    assert run.spec == ["env:NOBODY=0", "env:A=1", "feature:tun", "env:B=2", "env:AFTER=4"]
    sb.bash("spec_of nobody").dies("'nobody' handed the sandbox nothing yet")


def test_an_owner_may_be_kept_from_handing_siblings_anything(sb):
    """An agent's stages: the sandbox service does not know what an agent is, only that this owner has no say there."""
    sb.bash("spec_owner claude \"Agent 'claude'\" no\nsibling_pass pass_value X 1").dies("sibling_pass is for a plugin's host stage")
    sb.bash("sibling_pass pass_value X 1").dies("sibling_pass is for a plugin's host stage")  # nor nobody
    sb.bash("spec_owner claude \"Agent 'claude'\" no\npass_mount /no/such /x").dies("Agent 'claude' wants to mount '/no/such'")
    sb.bash("pass_mount /no/such /x").dies("A host stage wants to mount '/no/such'")


def test_sourcing_it_twice_keeps_what_was_handed(sb):
    """Every library that needs the helpers sources this file itself."""
    run = sb.bash('pass_value A 1\non_exit "echo hook"\n. src/services/sandbox/host/spec.sh\npass_value B 2').ok()
    assert run.spec == ["env:A=1", "env:B=2"] and run.out == "hook\n"
