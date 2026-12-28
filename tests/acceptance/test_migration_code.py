"""What the repository holds for the migration, and what it does not (REQUIREMENTS.md › Installation and running › The migration script: MIG-01, MIG-16; ARCHITECTURE.md › Migrations: The rule), checked on its files."""
import ast
import re
import subprocess

from support.harness import REPO

from acceptance.migrating import SCRIPT

REFUSES = {"install.sh", "install-host.sh", "src/interfaces/driver/host/installer.py"}  # the two installers, and what install.sh and install-host.sh have read by Python
# What the version before left on a host and no version of the stack has, and what the code that dealt with it said it was for.
LEFT = {"a service's old user unit": r"claude-sandbox-(agent|credentials|credproxy|plugin-data|poll|sandbox)\.service|claude-sandbox-\{[^}]*\}\.service", "an old unit of the sweep": r"claude-sandbox-sweep-runs\b",
        "a setting that went with step 6.2": r"\bhomeMount\b|\bhomeDir\b|\bCLAUDE_HOME_(MOUNT|DIR)\b|\bCOPILOT_HOME_(MOUNT|DIR)\b",
        "the unix socket a service listened on": r"\bdaemon\.sock\b", "the plan in a run's directory": r"\bplan\.next\b", "a session's record as the web UI's server once wrote it": r"\bOne the web UI's server wrote\b|\bdef current\(meta\b",
        "code for the version before": r"(?i)\bbefore (stage [34]|part 4|step \d of part)\b|\ban earlier version of the (sandbox|service)\b|\bunits? of an earlier version\b|\bin an earlier version\b"}


def product() -> dict:
    """{path: its text} of the product's code: no test, no document, nothing of lab/, research/ and CI, nor the script itself."""
    listed = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=REPO, capture_output=True, text=True, check=True).stdout.splitlines()
    ours = [p for p in listed if re.search(r"\.(py|sh|mjs|js|ts|tsx|yml|json)$", p) and not re.search(r"(^|/)tests/|^(lab|research|spec|examples|\.github)/|(^|/)package-lock\.json$|^conftest\.py$", p) and p != SCRIPT and (REPO / p).is_file()]
    return {p: (REPO / p).read_text(errors="replace") for p in ours}


def test_MIG_01_the_script_is_at_the_root_and_its_head_names_both_versions():
    """MIG-01, MIG-04: `migrate-to-stack.py` is a program that runs under `python3 -I`, and its head says that it migrates from the default branch's version of before the restructuring to the stack; no second script like it lies beside it."""
    file = REPO / SCRIPT
    assert file.is_file(), f"MIG-01: there is no {SCRIPT} at the repository's root"
    text = file.read_text()
    assert file.stat().st_mode & 0o111 and re.match(r"#!/usr/bin/(env -S )?python3 -I\b", text), f"MIG-04: it is no program that runs under `python3 -I`: {text[:60]!r}"
    head = ast.get_docstring(ast.parse(text)) or ""
    assert re.search(r"\bfrom\b", head) and "default branch" in head and re.search(r"\bto\b[^.]*\bstack\b", " ".join(head.split())), f"MIG-01: its head does not name the version it migrates from and the one it migrates to:\n{head[:800]}"
    assert [p.name for p in REPO.glob("migrat*")] == [SCRIPT], "MIG-01: more than one migration script"


def test_MIG_01_no_other_code_goes_by_what_the_version_before_left():
    """MIG-01: no line of the product's code names what only the version before had on a host, or says that it is there for that version; but for the sandbox service's unit in install.sh, or in what it runs, by which it refuses (MIG-03)."""
    wrong = []
    for path, text in product().items():
        for n, line in enumerate(text.splitlines(), 1):
            for what, pattern in LEFT.items():
                if (found := re.search(pattern, line)) and not (path in REFUSES and found[0] == "claude-sandbox-sandbox.service"):
                    wrong.append(f"{path}:{n}: {what}: {line.strip()[:140]}")
    assert not wrong, "MIG-01: what the migration script alone is to know:\n  " + "\n  ".join(wrong)


def test_MIG_01_INST_158_the_product_says_nothing_of_lingering_and_names_no_user_unit():
    """MIG-01, INST-158, MIG-15: that lingering is needed no longer the migration script alone says, and the old units of the drivers and of the user's executor it alone knows: no other line of the product's code names `loginctl`, lingering or such a unit."""
    pattern = r"\bloginctl\b|\blinger(ing)?\b|-linger\b|\bclaude-sandbox-(web|orchestrator|jobs)\.service\b"
    wrong = [f"{path}:{n}: {line.strip()[:140]}" for path, text in product().items() for n, line in enumerate(text.splitlines(), 1) if re.search(pattern, line)]
    assert not wrong, "INST-158:\n  " + "\n  ".join(wrong)


def test_MIG_16_nothing_of_the_product_but_the_refusals_names_the_script():
    """MIG-16: so that one change can delete it, no code of the product but the two installers', which refuse (MIG-02, MIG-03), names the script; and these do."""
    names = {path for path, text in product().items() if re.search(r"migrate[-_]to[-_]stack", text)}
    assert not names - REFUSES, f"MIG-16: named in {sorted(names - REFUSES)}"
    assert "install-host.sh" in names and names - {"install-host.sh"}, f"MIG-02, MIG-03: the script is named by {sorted(names)} alone"


def test_MIG_16_the_README_has_the_three_commands_of_the_update_in_their_order():
    """MIG-16 ("what the README … say of this one migration"), MIG-15: the README's reader, who comes from the version before, is told the three commands, the script's first."""
    text = (REPO / "README.md").read_text()
    at = text.find(f"sudo ./{SCRIPT} --user NAME")
    assert at >= 0, "MIG-16: the README does not name the script's command"
    host = text.find("sudo ./install-host.sh --user NAME", at)
    assert 0 <= host < text.find("./install.sh", host + 1), "MIG-16: the README does not name install-host.sh's command and then install.sh after it"
