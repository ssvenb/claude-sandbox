"""plugins/project-setup: the tools and commands a project's image and boot get, and its boot running them."""
import json

import pytest

# --- project-setup -------------------------------------------------------------------------

def test_project_setup_without_config_builds_the_default_and_runs_nothing(sb):
    run = sb.plugin("project-setup").ok()
    assert run.args == [] and run.builds == {}  # the Dockerfile's default: every recipe


def test_project_setup_hands_the_build_its_lists_and_the_boot_its_commands(sb):
    sb.config({"plugins": {"project-setup": {
        "tools": ["ruff", "chromium"], "apt": ["ripgrep"], "npm": ["pnpm@9", "./local-pkg"],
        "pip": ["ruff==0.6.*", "pkg>=1.0", "git+https://github.com/a/b"],
        "setup": ["pnpm install --frozen-lockfile", "make bootstrap && echo $HOME"]}}})
    run = sb.plugin("project-setup").ok()
    assert run.builds == {
        "BUILD_TOOLS": "ruff chromium", "BUILD_TOOLS_APT": "ripgrep", "BUILD_TOOLS_NPM": "pnpm@9 ./local-pkg",
        "BUILD_TOOLS_PIP": "ruff==0.6.* pkg>=1.0 git+https://github.com/a/b"}
    assert run.env == {"PROJECT_SETUP": '["pnpm install --frozen-lockfile","make bootstrap && echo $HOME"]'}
    assert "2 setup command(s)" in run.out
    sb.config({"plugins": {"project-setup": {"tools": []}}})
    assert sb.plugin("project-setup").ok().builds == {"BUILD_TOOLS": ""}


def test_project_setup_rejects_unknown_tools(sb):
    sb.config({"plugins": {"project-setup": {"tools": ["nope"]}}})
    sb.plugin("project-setup").dies("must list only")


@pytest.mark.parametrize("key, value", [("apt", ["two words"]), ("apt", ["x;reboot"]), ("npm", ["$(id)"]),
                                        ("pip", ["`id`"]), ("pip", ["a|b"]), ("apt", ["a&b"]),
                                        ("npm", [1]), ("pip", "ruff")])
def test_project_setup_rejects_anything_but_package_names(sb, key, value):
    sb.config({"plugins": {"project-setup": {key: value}}})
    sb.plugin("project-setup").dies("must be an array of package names")


@pytest.mark.parametrize("value", ["make", [["x"]]])
def test_project_setup_commands_must_be_an_array_of_strings(sb, value):
    sb.config({"plugins": {"project-setup": {"setup": value}}})
    sb.plugin("project-setup").dies("must be an array of strings")


def test_project_setup_runs_its_commands_in_the_workspace_and_says_so(sb, relocated):
    ws = sb.tmp / "ws"
    ws.mkdir()
    assert relocated("project-setup", {"/workspace": ws}).ok().prompt == ""  # none: nothing run, nothing said
    cmds = ["pwd >ran", "", "exit 3", "echo again >>ran"]
    run = relocated("project-setup", {"/workspace": ws}, PROJECT_SETUP=json.dumps(cmds),
                    after='echo "still booting in $(pwd)"').ok()
    assert (ws / "ran").read_text() == f"{ws}\nagain\n"  # a failed one reported, the rest still run
    assert "⚠️  project-setup: setup command failed: exit 3" in run.err
    assert run.out.splitlines()[-1] == f"still booting in {ws}"  # sourced: the boot goes on
    assert run.prompt == (f"Project setup commands were already run for you in {ws} during boot "
                          "(pwd >ran; exit 3; echo again >>ran); do not repeat them unless something is missing.\n")


def test_project_setup_without_a_workspace_skips_its_commands(sb, relocated):
    run = relocated("project-setup", {"/workspace": sb.tmp / "absent"}, PROJECT_SETUP='["touch x"]').ok()
    assert run.prompt == "" and not (sb.tmp / "x").exists()
