"""The plugin and agent manifests, and the invariants they must keep."""
import json
import os
import re
import subprocess

import pytest
from support.harness import REPO

from interfaces.driver.host import auth, config

PLUGINS = sorted(p.parent.name for p in REPO.glob("plugins/*/plugin.json"))
AGENTS = sorted(p.parent.name for p in REPO.glob("agents/*/agent.json"))
FEATURES = {f for p in REPO.glob("agents/*/agent.json") for f in json.loads(p.read_text()).get("features", [])}


def manifest(name: str) -> dict:
    return json.loads((REPO / "plugins" / name / "plugin.json").read_text())


def test_every_plugin_and_agent_directory_has_a_manifest():
    assert sorted(p.name for p in (REPO / "plugins").iterdir() if p.is_dir()) == PLUGINS
    assert sorted(p.name for p in (REPO / "agents").iterdir() if p.is_dir()) == AGENTS


@pytest.mark.parametrize("name", PLUGINS)
def test_plugin_manifest_is_well_formed(name):
    m = manifest(name)
    assert m["name"] == name
    assert isinstance(m.get("priority", 50), int)
    assert "defaultEnabled" not in m  # every plugin is off until a file switches it on
    assert m.get("enabledBy", "switch") in ("switch", "settings")
    assert isinstance(m.get("requiredEnv", []), list)
    # Plugins are independent of each other: none requires, provides or conflicts with another.
    assert not {"provides", "requires", "conflicts"} & set(m)
    assert "enabledByCore" not in m  # gone: a plugin runs by its own switch or settings alone
    assert "secrets" not in m  # gone: nothing in the container is kept from the agent
    assert m.get("requiredAgent", AGENTS[0]) in {*AGENTS, *FEATURES}  # an agent, or what one has
    assert "retired" not in m  # gone: a key no owner declares is the project file's (CFG-26)


@pytest.mark.parametrize("name", AGENTS)
def test_agent_manifest_is_well_formed(name):
    m = json.loads((REPO / "agents" / name / "agent.json").read_text())
    assert m["name"] == name
    assert m.get("managedSettings", "/").startswith("/")  # optional: an agent that reads no policy file omits it
    assert m["git"]["branchPrefix"] and m["git"]["name"]
    assert (REPO / "agents" / name / "launch.sh").is_file()


@pytest.mark.parametrize("name", PLUGINS)
def test_every_required_variable_is_a_declared_setting(name):
    """A plugin requires a setting of its own, so the project's file (and the form) can set it."""
    declared = {s.get("env") for s in manifest(name).get("settings", [])}
    assert set(manifest(name).get("requiredEnv", [])) <= declared


def setting_vars(settings):
    """The variables settings are read from: each one's env, and each kind's of a kinds setting."""
    return [s["env"] for s in settings if "env" in s] + [k["env"] for s in settings for k in s.get("kinds", {}).values()]


SETTING_VARS = {v for path in [*REPO.glob("plugins/*/plugin.json"), *REPO.glob("agents/*/agent.json"),
                               REPO / "src/interfaces/driver/host/kernel.json"]
                for v in setting_vars(json.loads(path.read_text()).get("settings", []))}
AUTH_TYPES = auth.types({})
TYPES = {"boolean", "string", "path", "text", "integer", "enum", "list", "map", "object", "json", "auth", "role"}
# Who declares settings: the kernel, each agent, each plugin.
OWNERS = ([("kernel", REPO / "src/interfaces/driver/host/kernel.json")] + [(f"agents/{a}", REPO / "agents" / a / "agent.json") for a in AGENTS]
          + [(f"plugins/{p}", REPO / "plugins" / p / "plugin.json") for p in PLUGINS])


def check_spec(spec, where, top=False):
    assert spec["type"] in TYPES, where
    assert isinstance(spec.get("label", ""), str) and isinstance(spec.get("description", ""), str), where
    if top:
        assert "key" in spec, f"{where}: where it sits in the project's file"
    if spec["type"] == "auth":
        kinds = [spec["auth"]] if isinstance(spec["auth"], str) else spec["auth"]
        assert kinds and set(kinds) <= set(AUTH_TYPES), where
        if "fills" in spec:  # what an entry of that type holds, into variables no project may set
            assert isinstance(spec["auth"], str) and "env" in spec, where
            held = set(auth.fields(AUTH_TYPES[spec["auth"]]))
            assert set(spec["fills"]) <= held, f"{where}: fills what a {spec['auth']} does not hold"
            assert not set(spec["fills"].values()) & SETTING_VARS, f"{where}: a filled variable must not be a setting"
    if spec["type"] == "enum":
        if "choicesOf" not in spec:  # else its sibling's value picks them, as the server hands them out (choicesBy)
            assert spec["choices"] and spec.get("default", spec["choices"][0]) in spec["choices"], where
    if spec["type"] == "list":
        check_spec(spec.get("items", {"type": "string"}), where + "[]")
    if "kinds" in spec:  # {kind, auth} entries, each kind read from a variable of its own
        assert spec["type"] == "list" and spec["items"]["type"] == "object", where
        fields = {f["key"]: f for f in spec["items"]["fields"]}
        assert fields["kind"]["type"] == "enum" and fields["kind"]["choices"] == list(spec["kinds"]), where
        assert fields["auth"]["type"] == "auth" and fields["auth"]["auth"] == list(spec["kinds"]), where
        for kind, declared in spec["kinds"].items():
            assert kind in AUTH_TYPES and declared["env"], f"{where}: {kind}"
            assert set(declared["fills"]) <= set(auth.fields(AUTH_TYPES[kind])), f"{where}: fills what a {kind} does not hold"
            assert not set(declared["fills"].values()) & SETTING_VARS, f"{where}: a filled variable must not be a setting"
    if spec["type"] == "object":
        keys = [f["key"] for f in spec["fields"]]
        for f in spec["fields"]:  # drawn by a sibling's control: one that has a control of its plugin's
            assert "drawnBy" not in f or any(g["key"] == f["drawnBy"] and g.get("control") for g in spec["fields"]), where
        assert len(keys) == len(set(keys)), where
        for f in spec["fields"]:
            check_spec(f, f"{where}.{f['key']}")
            assert set(f.get("when", {})) <= set(keys), f"{where}.{f['key']}: when names a sibling"


@pytest.mark.parametrize("owner,path", OWNERS, ids=[o for o, _ in OWNERS])
def test_declared_settings_are_well_formed(owner, path):
    """What the web UI's settings form is drawn from (see ARCHITECTURE.md, "Declaring settings"):
    the kernel's as it is handed out, its agent setting's choices the agents shipped."""
    shipped = config.kernel({}) if owner == "kernel" else json.loads(path.read_text())
    settings = shipped.get("settings", [])
    for spec in settings:
        check_spec(spec, f"{owner}:{spec.get('key')}", top=True)
    keys = [s["key"] for s in settings]
    assert len(keys) == len(set(keys)), owner
    if owner == "kernel":  # they sit at the top of the file, beside these
        assert not set(keys) & {"agents", "plugins"}


@pytest.mark.parametrize("owner,path", OWNERS, ids=[o for o, _ in OWNERS])
def test_every_scope_is_one_of_the_files(owner, path):
    """Where each setting is made (src/interfaces/driver/host/scopes.py): the manifest's own, each
    setting's, which may be an agent's profile too (in this machine's settings)."""
    manifest = json.loads(path.read_text())
    assert manifest.get("scope", "project") in ("system", "group", "role", "project"), owner
    for scope in [s.get("scope", "project") for s in manifest.get("settings", [])]:
        assert scope in ("system", "group", "role", "project", "profile"), owner


def host_file_faults(manifests: dict) -> list[str]:
    """USR-08: what is wrong with the `hostFiles` of {path: manifest}: each entry names a variable, none that another manifest declares (in its own, or as a
    setting's or what an authentication fills), and is a file or a directory; the manifest and the entry named."""
    def variables(m):
        fills = [v for s in config.expand_kinds(m.get("settings") or []) for v in (s.get("fills") or {}).values()]
        return {*setting_vars(m.get("settings") or []), *fills}
    declared: dict = {}
    for path, m in manifests.items():
        for var in {*variables(m), *(f.get("env") for f in m.get("hostFiles") or [] if isinstance(f, dict))}:
            declared.setdefault(var, set()).add(path)
    wrong = []
    for path, m in manifests.items():
        for entry in m.get("hostFiles") or []:
            var = entry.get("env")
            why = "names no variable" if not isinstance(var, str) or not var else \
                f"is of the kind {entry.get('kind')!r}, neither file nor directory" if entry.get("kind") not in ("file", "directory") else \
                f"names {var}, which {', '.join(sorted(declared[var] - {path}))} declares too" if declared[var] != {path} else None
            if why:
                wrong.append(f"{path}: hostFiles: the entry {json.dumps(entry)} {why}")
    return wrong


def test_USR_08_every_host_file_is_declared_once_by_its_variable_and_its_kind():
    wrong = host_file_faults({str(path.relative_to(REPO)): json.loads(path.read_text()) for _, path in OWNERS})
    assert not wrong, "\n".join(wrong)


def test_USR_08_the_core_s_own_go_with_an_authentication_type_there_is():
    """USR-11: a run gets one by an entry of that type."""
    for entry in KERNEL["hostFiles"]:
        assert entry["authType"] in AUTH_TYPES, entry
    assert not [f for path in OWNERS[1:] for f in json.loads(path[1].read_text()).get("hostFiles") or [] if "authType" in f]


@pytest.mark.parametrize("entry, said", [
    ({"env": "A_FILE", "default": "~/a", "kind": "file"}, None), ({"default": "~/a", "kind": "file"}, "no variable"), ({"env": "", "kind": "file"}, "no variable"),
    ({"env": "A_FILE", "kind": "socket"}, "neither file nor directory"), ({"env": "A_FILE"}, "neither file nor directory"),
    ({"env": "B_DIR", "kind": "directory"}, "plugins/b/plugin.json declares too"), ({"env": "OWN_DIR", "kind": "directory"}, None),
])
def test_USR_08_a_host_file_that_is_none_is_named_with_its_manifest(entry, said):
    a = {"settings": [{"key": "dir", "env": "OWN_DIR", "type": "path"}], "hostFiles": [entry]}
    wrong = host_file_faults({"plugins/a/plugin.json": a, "plugins/b/plugin.json": {"settings": [{"key": "d", "env": "B_DIR", "type": "path"}]}})
    assert (wrong == []) if said is None else (len(wrong) == 1 and wrong[0].startswith("plugins/a/plugin.json: hostFiles") and said in wrong[0]), wrong


def user_file_faults(manifests: dict) -> list[str]:
    """USR-08, USR-17: what is wrong with the `userFiles` of {path: manifest}: each entry says by a variable, a default place or both where it is, by
    none that some manifest's `hostFiles` declare (whose files are in the plan, as these never are), is a file or a directory, and what may be written is in it."""
    planned = {f.get("env"): path for path, m in manifests.items() for f in m.get("hostFiles") or [] if isinstance(f, dict)}
    wrong = []
    for path, m in manifests.items():
        for entry in m.get("userFiles") or []:
            var, writes = entry.get("env"), entry.get("writes", [])
            out = [w for w in writes if not isinstance(w, str) or not w or w.startswith("/") or ".." in w.split("/")] if isinstance(writes, list) else [writes]
            why = "names neither a variable nor a default place" if not (var or entry.get("default")) else \
                f"is of the kind {entry.get('kind')!r}, neither file nor directory" if entry.get("kind") not in ("file", "directory") else \
                f"names {var}, which the hostFiles of {planned[var]} declare" if var in planned else \
                f"writes {json.dumps(out[0])}, which is no path within it" if out else \
                f"has {', '.join(sorted(set(entry) - {'env', 'default', 'kind', 'writes'}))}" if set(entry) - {"env", "default", "kind", "writes"} else None
            if why:
                wrong.append(f"{path}: userFiles: the entry {json.dumps(entry)} {why}")
    return wrong


def test_USR_08_what_an_agents_code_may_have_of_the_users_is_declared_by_its_place_and_kind():
    wrong = user_file_faults({str(path.relative_to(REPO)): json.loads(path.read_text()) for _, path in OWNERS})
    assert not wrong, "\n".join(wrong)
    assert not [p for _, p in OWNERS if not str(p.relative_to(REPO)).startswith("agents/") and "userFiles" in json.loads(p.read_text())], "an agent's alone"


@pytest.mark.parametrize("entry, said", [
    ({"env": "A_DIR", "kind": "directory"}, None), ({"default": "~/.a.json", "kind": "file"}, None),
    ({"env": "A_DIR", "default": "~/.a", "kind": "directory", "writes": ["a..b.json", "c/d"]}, None), ({"kind": "file"}, "neither a variable nor a default"),
    ({"default": "~/a", "kind": "socket"}, "neither file nor directory"), ({"env": "PLANNED", "kind": "file"}, "hostFiles of plugins/p/plugin.json"),
    ({"default": "~/.a", "kind": "directory", "writes": ["ok", "/etc/passwd"]}, '"/etc/passwd"'), ({"default": "~/.a", "kind": "directory", "writes": ["a/../../b"]}, "no path within"),
    ({"default": "~/.a", "kind": "directory", "write": ["b"]}, "has write"),
])
def test_USR_08_a_users_file_that_is_none_is_named_with_its_manifest(entry, said):
    wrong = user_file_faults({"agents/a/agent.json": {"userFiles": [entry]}, "plugins/p/plugin.json": {"hostFiles": [{"env": "PLANNED", "kind": "file"}]}})
    assert (wrong == []) if said is None else (len(wrong) == 1 and wrong[0].startswith("agents/a/agent.json: userFiles") and said in wrong[0]), wrong


def test_STK_05_host_packages_are_names_of_debian_packages():
    """What the runs' image installs (src/orchestration/host/stack.py, which refuses another)."""
    for owner, path in OWNERS:
        packages = json.loads(path.read_text()).get("hostPackages", [])
        assert isinstance(packages, list) and all(isinstance(p, str) and re.fullmatch(r"[a-z0-9][a-z0-9+.-]+", p) for p in packages), f"{owner}: {packages}"


KERNEL = json.loads((REPO / "src/interfaces/driver/host/kernel.json").read_text())
CORE_SECTIONS = {s["key"]: s["title"] for s in KERNEL["sections"]}


def sections_of(owner, path):
    """The sections an owner's settings are shown in: its own (the manifest's, else its name) and each setting's."""
    manifest = json.loads(path.read_text())
    home = manifest.get("section", manifest.get("title"))
    return {home} | {s["section"] for s in manifest.get("settings", []) if "section" in s}


@pytest.mark.parametrize("owner,path", OWNERS[1:], ids=[o for o, _ in OWNERS[1:]])
def test_every_agent_and_plugin_has_a_readable_name(owner, path):
    """What the settings form titles its section and its settings with, not its directory's name."""
    m = json.loads(path.read_text())
    assert isinstance(m.get("title"), str) and m["title"].strip() and m["title"] != m["name"], owner


def test_the_sandbox_defines_its_sections_once_and_puts_its_own_settings_in_them():
    assert len(CORE_SECTIONS) == len(KERNEL["sections"]) == len(set(CORE_SECTIONS.values()))
    assert all(s.get("section") in CORE_SECTIONS for s in KERNEL["settings"] if s.get("scope") != "profile")  # a profile's: in it


def test_a_section_is_the_sandboxs_or_its_owners_own():
    """A setting is shown in a section the sandbox defines (named by its key) or in one of its
    owner's own (named by its title): never in another agent's or plugin's, nor one titled like the sandbox's."""
    own = {}
    for owner, path in OWNERS[1:]:
        for name in sections_of(owner, path) - CORE_SECTIONS.keys():
            assert name not in CORE_SECTIONS.values(), f"{owner}: '{name}' is the sandbox's; name it by its key"
            assert own.setdefault(name, owner) == owner, f"'{name}' is {own[name]}'s section, not {owner}'s"


@pytest.mark.parametrize("name", AGENTS)
def test_an_agent_ties_nothing_to_a_plugin(name):
    """A plugin may be the agent's alone (requiredAgent); an agent is not a plugin's."""
    m = json.loads((REPO / "agents" / name / "agent.json").read_text())
    assert "requiredAgent" not in m and not any(set(s) & {"plugin", "requiredPlugin"} for s in m["settings"])


def test_every_settings_variable_is_declared_by_exactly_one_owner():
    """The stages read a setting from its variable, so two owners must not share one. Within one, a
    kinds list for a run and its twin for the configuration without a role (`withoutRole`, AUTH-18) fill the same variables, never both in one configuration."""
    declared = []
    for _, path in OWNERS:
        settings = json.loads(path.read_text()).get("settings", [])
        mine = setting_vars(settings)
        twins = [s for s in settings if "kinds" in s]
        if len(twins) == 2 and sorted(bool(s.get("withoutRole")) for s in twins) == [False, True]:
            assert twins[0]["kinds"] == twins[1]["kinds"], path
            mine = setting_vars([s for s in settings if not s.get("withoutRole")])
        assert len(mine) == len(set(mine)), f"{path}: declared twice"
        declared += mine
    assert len(declared) == len(set(declared)), "declared twice"


def test_the_kernel_offers_every_agent():
    """The agents shipped, worked out: adding one changes nothing in the kernel (ARCHITECTURE.md)."""
    raw = next(s for s in json.loads((REPO / "src/interfaces/driver/host/kernel.json").read_text())["settings"] if s.get("key") == "agent")
    assert "choices" not in raw
    agent = next(s for s in config.kernel({})["settings"] if s.get("key") == "agent")
    assert sorted(agent["choices"]) == AGENTS


def test_an_agent_takes_only_the_kernels_agent_settings_and_lists_the_models_it_takes():
    """SET-57, SET-77, SET-64: one that takes a model has a command to list them with. Which takes what: tests/real/test_manifests.py."""
    kernel = json.loads((REPO / "src/interfaces/driver/host/kernel.json").read_text())
    taken = {s["key"] for s in kernel["settings"] if s.get("agentTakes")}
    assert taken == {"model", "effort"}
    for name in AGENTS:
        manifest = json.loads((REPO / "agents" / name / "agent.json").read_text())
        assert set(manifest.get("takes", [])) <= taken and not {"model", "effort"} & {s["key"] for s in manifest["settings"]}
        if "model" in manifest.get("takes", []):
            assert manifest["models"][0] == "python3" and (REPO / "agents" / name / manifest["models"][1]).is_file()


def test_settings_fragments_are_json_objects():
    for path in REPO.glob("plugins/*/settings.json"):
        assert isinstance(json.loads(path.read_text()), dict), path


def test_scripts_run_directly_are_executable_in_git():
    """run.sh and the Dockerfile execute these by path, so a lost exec bit breaks a run."""
    listed = subprocess.run(["git", "ls-files", "-s"], cwd=REPO, capture_output=True, text=True,
                            check=True).stdout
    modes = {line.split("\t")[1]: line.split()[0] for line in listed.splitlines()}
    direct = ["run.sh", "install.sh", "src/interfaces/driver/host/holder.py", "src/services/sandbox/host/daemon.py",
              "src/orchestration/container/agent-setup.sh", "src/orchestration/host/configure-build-cache.sh",
              "src/interfaces/driver/host/executor.py", "src/services/credproxy/host/proxy.py", "src/services/credproxy/container/forward.py"] + [
        path for path in modes if re.match(r"plugins/(?!.*/tests/).+/(host|root|bin)/", path) and not path.endswith(".sh")
        or re.match(r"plugins/.+/mint\.py$|drivers/[^/]+/(main\.py|(run|serve)\.sh)$", path)]  # a host/*.sh would be sourced, not run
    for path in direct:  # a symlink runs its target, which is listed too
        assert modes[path] in ("100755", "120000"), path


def test_SVC_73_each_service_declares_a_port_of_its_own():
    """SVC-73: `port`, a number from 1024 to 32767 (the kernel hands none of them to an outgoing connection), no two the same."""
    ports, wrong = {}, []
    for file in sorted(REPO.glob("src/services/*/service.json")):
        name, port = str(file.relative_to(REPO)), json.loads(file.read_text()).get("port")
        if not isinstance(port, int) or isinstance(port, bool) or not 1024 <= port <= 32767:
            wrong.append(f"{name}: port {port!r} is none from 1024 to 32767")
        elif port in ports:
            wrong.append(f"{name}: port {port} is {ports[port]}'s too")
        ports.setdefault(port, name)
    assert not wrong, "\n".join(wrong)


@pytest.mark.parametrize("plugin", PLUGINS)
def test_a_plugins_suggest_is_a_program_of_its_own(plugin):
    """A plugin's `suggest` (ARCHITECTURE.md, "Declaring settings"): an executable in its directory."""
    program = json.loads((REPO / "plugins" / plugin / "plugin.json").read_text()).get("suggest")
    if program is not None:
        path = REPO / "plugins" / plugin / program
        assert ".." not in program.split("/") and path.is_file() and os.access(path, os.X_OK), plugin
