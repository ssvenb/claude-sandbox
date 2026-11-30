"""plugins/project-setup: the tools, Node and commands a project's image and boot get, and its boot running them."""
import json

import pytest

# --- project-setup -------------------------------------------------------------------------

def test_project_setup_without_config_builds_the_default_and_runs_nothing(sb):
    run = sb.plugin("project-setup").ok()
    # Every recipe, said: the Dockerfile's default is none, for a project with project-setup off.
    assert run.spec == [] and run.builds == {"BUILD_TOOLS": "python-pip terraform ruff chromium playwright"}


def test_project_setup_hands_the_build_its_lists_and_the_boot_its_commands(sb):
    sb.config({"plugins": {"project-setup": {
        "node": "22", "tools": ["ruff", "chromium"], "apt": ["ripgrep"], "npm": ["pnpm@9", "./local-pkg"],
        "pip": ["ruff==0.6.*", "pkg>=1.0", "git+https://github.com/a/b"],
        "setup": ["pnpm install --frozen-lockfile", "make bootstrap && echo $HOME"]}}})
    run = sb.plugin("project-setup").ok()
    assert run.builds == {
        "BUILD_NODE": "22", "BUILD_TOOLS": "ruff chromium", "BUILD_TOOLS_APT": "ripgrep", "BUILD_TOOLS_NPM": "pnpm@9 ./local-pkg",
        "BUILD_TOOLS_PIP": "ruff==0.6.* pkg>=1.0 git+https://github.com/a/b"}
    assert run.env == {"PROJECT_SETUP": '["pnpm install --frozen-lockfile","make bootstrap && echo $HOME"]'}
    assert "2 setup command(s)" in run.out
    sb.config({"plugins": {"project-setup": {"tools": []}}})
    assert sb.plugin("project-setup").ok().builds == {"BUILD_TOOLS": ""}


@pytest.mark.parametrize("version", ["24", "22.13.0"])
def test_project_setup_hands_the_build_the_projects_node(sb, version):
    sb.config({"plugins": {"project-setup": {"node": version}}})
    assert sb.plugin("project-setup").ok().builds["BUILD_NODE"] == version


@pytest.mark.parametrize("value", [22, "lts", "v22", "22.1", "22.1.0.1", "22; id", "22\n1", ""])
def test_project_setup_takes_a_node_major_or_release_only(sb, value):
    sb.config({"plugins": {"project-setup": {"node": value}}})
    sb.plugin("project-setup").dies("must be a Node major")


def test_project_setup_npm_packages_need_the_projects_node(sb):
    """The image has no Node of the project's unless it names one, and no npm with it."""
    sb.config({"plugins": {"project-setup": {"npm": ["pnpm@9"]}}})
    sb.plugin("project-setup").dies("needs a Node to install with")
    sb.config({"plugins": {"project-setup": {"npm": []}}})
    assert "BUILD_TOOLS_NPM" not in sb.plugin("project-setup").ok().builds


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
    # The briefing tells the failed command apart from the ones that ran, rather than claiming all ran.
    assert run.prompt == (f"Project setup commands ran in {ws} during boot, but not all of them succeeded. "
                          "Failed, so what they install or build may be missing: `exit 3` (exit status 3). "
                          "Find out why, fix it and rerun them. Succeeded, so do not repeat them unless "
                          "something is missing: `pwd >ran`; `echo again >>ran`.\n")


def test_project_setup_says_its_commands_ran_when_all_succeed(sb, relocated):
    ws = sb.tmp / "ws"
    ws.mkdir()
    run = relocated("project-setup", {"/workspace": ws}, PROJECT_SETUP='["cat", "touch second"]').ok()
    assert (ws / "second").exists()  # the first did not read the rest of the list off its stdin
    assert run.prompt == (f"Project setup commands were already run for you in {ws} during boot "
                          "(cat; touch second); do not repeat them unless something is missing.\n")


def test_project_setup_reports_a_command_the_agent_has_not_got(sb, relocated):
    """Issue #160: `npm ci` with no Node in the image failed, and the briefing said it ran."""
    ws = sb.tmp / "ws"
    ws.mkdir()
    run = relocated("project-setup", {"/workspace": ws}, PROJECT_SETUP='["no-such-npm ci"]').ok()
    assert "Failed, so what they install or build may be missing: `no-such-npm ci` (exit status 127)." in run.prompt
    assert "were already run" not in run.prompt


@pytest.mark.parametrize("cmd", ["npm ci --prefix web", "cd web && pnpm install", "npx vite build", "yarn", "node build.js"])
def test_project_setup_warns_of_node_commands_without_a_node(sb, cmd):
    """Issue #160: setup ran `npm ci` in an image built without the project's Node."""
    sb.config({"plugins": {"project-setup": {"setup": [cmd]}}})
    assert "set .plugins[\"project-setup\"].node" in sb.plugin("project-setup").ok().err
    sb.config({"plugins": {"project-setup": {"setup": [cmd], "node": "22"}}})
    assert "node" not in sb.plugin("project-setup").ok().err


@pytest.mark.parametrize("cmd", ["uv sync", "make node_modules", "./node-gyp-free.sh", "rm -rf node_modules"])
def test_project_setup_does_not_warn_of_commands_that_only_mention_node(sb, cmd):
    sb.config({"plugins": {"project-setup": {"setup": [cmd]}}})
    assert sb.plugin("project-setup").ok().err == ""


def test_project_setup_without_a_workspace_skips_its_commands(sb, relocated):
    run = relocated("project-setup", {"/workspace": sb.tmp / "absent"}, PROJECT_SETUP='["touch x"]').ok()
    assert run.prompt == "" and not (sb.tmp / "x").exists()
