"""The requirements' model check (spec/check.py), on small models of their own: SPEC-01 to SPEC-25, SPEC-48 to SPEC-50 and CMP-03 to CMP-05. That the repository's own
models pass is the check's own run in CI (SPEC-10)."""
import importlib.util
import os
import re
import shutil
import stat
import sys
from pathlib import Path

import pytest

SPEC = Path(__file__).resolve().parent.parent
REPO = SPEC.parent
_spec = importlib.util.spec_from_file_location("spec_check", SPEC / "check.py")
check = importlib.util.module_from_spec(_spec)
sys.modules["spec_check"] = check
_spec.loader.exec_module(check)
# The pinned solver: the z3-solver wheel's binary, in the environment that runs this (uv's spec group).
Z3 = shutil.which("z3") or str(Path(sys.executable).parent / "z3")

DOC = """# Requirements

## Area

### Part

- **AA-01** When `a`, the thing shall do x.
- **AA-02** When b, the thing shall do y.
- **AA-03** The thing shall keep this block:

```json
{ "k": 1 }
```

  Note: not part of AA-03.
- **AA-04** A standalone fact.
"""


def ref(rid, root):
    reqs = {}
    for doc in check.DOCS:
        for r in check.requirements(doc, (root / check.DOCS_DIR / doc).read_text())[0]:
            reqs[r.id] = r
    return f"{rid}@{reqs[rid].hash}"


def run(tmp_path, capsys, model, doc=DOC, *args):
    """The check on a model of DOC's Area › Part: its status, stdout and stderr. In the model,
    {AA-01} stands for AA-01's reference."""
    (tmp_path / "spec").mkdir(exist_ok=True)
    (tmp_path / "spec/REQUIREMENTS.md").write_text(doc)
    (tmp_path / "spec/SECURITY.md").write_text("# Security\n")
    model = re.sub(r"\{([A-Z]+-\d+)\}", lambda m: ref(m.group(1), tmp_path), model)
    (tmp_path / "m.smt2").write_text(model)
    status = check.main(["--root", str(tmp_path), "--z3", Z3, *args, str(tmp_path / "m.smt2")])
    out = capsys.readouterr()
    return status, out.out, out.err


HEAD = """(sections "REQUIREMENTS.md: Area › Part")
(declare-const a Bool)
(declare-const b Bool)
(outcome x (yes no) false)
(not-modelled {AA-03} "a standalone fact, cannot conflict")
(not-modelled {AA-04} "a standalone fact, cannot conflict")
"""


# --- SPEC-01..SPEC-05: text, hash, reference --------------------------------------------------------------

def test_spec_01_a_requirements_text_is_its_bullet_line_and_a_code_block_right_after_it_without_its_note():
    found, headings = check.requirements("REQUIREMENTS.md", DOC)
    by = {r.id: r for r in found}
    assert by["AA-01"].text == "When `a`, the thing shall do x."
    assert check.normalize(by["AA-03"].text) == 'The thing shall keep this block: { "k": 1 }'
    assert "Note" not in by["AA-03"].text
    assert by["AA-01"].section == "Area › Part" and {"Area", "Area › Part"} <= headings


def test_spec_01_a_code_block_after_text_between_is_not_the_requirements():
    found, _ = check.requirements("R.md", "## A\n\n- **AA-01** x.\n\nprose\n\n```\nblock\n```\n")
    assert found[0].text == "x."


def test_spec_02_normalized_text_is_nfc_with_whitespace_runs_one_space_and_markup_kept():
    assert check.normalize("  á\n\t `b`  *c*  ") == "á `b` *c*"
    assert check.digest("a `b`") != check.digest("a b")  # markup alone changes the hash
    assert check.digest("a\n  b") == check.digest("a b")


@pytest.mark.parametrize("text, wanted", [
    ("See [the rules](ARCHITECTURE.md#rules).", "See [the rules]."), ("[the `rules`](a.md) [b](https://e.org/x_(y))", "[the `rules`] [b]"),
    ("`[a](b)` stays, being code", "`[a](b)` stays, being code"), ("f(x) [y] (z)", "f(x) [y] (z)"),
])
def test_spec_02_a_links_target_is_left_out(text, wanted):
    assert check.normalize(text) == wanted


def test_spec_03_the_hash_is_the_first_12_hex_digits_of_the_sha256_of_the_normalized_text():
    import hashlib
    assert check.digest(" When x,  y. ") == hashlib.sha256(b"When x, y.").hexdigest()[:12]
    assert re.fullmatch(r"[0-9a-f]{12}", check.digest("x"))


def test_spec_05_a_reference_not_of_the_form_id_at_hash_fails_naming_file_and_line(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause AA-01 a (x yes))\n(clause {AA-02} b (x yes))\n")
    assert status == 1 and "m.smt2:7: AA-01 is no reference of the form ID@HASH (SPEC-05)" in err


def test_spec_04_the_hash_command_gives_each_requirements_reference(tmp_path, capsys):
    (tmp_path / "spec").mkdir(exist_ok=True)
    (tmp_path / "spec/REQUIREMENTS.md").write_text(DOC)
    (tmp_path / "spec/SECURITY.md").write_text("")
    assert check.main(["--root", str(tmp_path), "--hash", "AA-01"]) == 0
    assert capsys.readouterr().out.strip() == f"AA-01@{check.digest('When `a`, the thing shall do x.')}"


# --- SPEC-06..SPEC-11, SPEC-23..SPEC-25: models, sections, CI, limits --------------------------------------

def test_spec_06_a_model_in_step_with_its_text_and_free_of_findings_passes(tmp_path, capsys):
    model = HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} (and b (not a)) (x no))\n"
    status, out, err = run(tmp_path, capsys, model)
    assert status == 0, err
    assert "m.smt2: 2 clauses, 2 not modelled, 1 outcomes: passed" in out


def test_spec_08_a_heading_the_file_does_not_have_fails_naming_it(tmp_path, capsys):
    model = HEAD.replace('"REQUIREMENTS.md: Area › Part"', '"REQUIREMENTS.md: Area › Part" "SECURITY.md: Nowhere"')
    status, _, err = run(tmp_path, capsys, model + "(clause {AA-01} a (x yes))\n(clause {AA-02} (and b (not a)) (x no))\n")
    assert status == 1 and "SECURITY.md: Nowhere: no such heading (SPEC-08)" in err


def fake_z3(tmp_path, body):
    z3 = tmp_path / "fake-z3"
    z3.write_text(f"#!/bin/sh\ncat >/dev/null\n{body}\n")
    z3.chmod(z3.stat().st_mode | stat.S_IXUSR)
    return str(z3)


def test_spec_23_a_query_the_solver_does_not_answer_in_time_is_stopped_and_fails_naming_its_ids(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x yes))\n",
                         DOC, "--z3", fake_z3(tmp_path, "sleep 5"), "--query-seconds", "0.5")
    assert status == 1
    assert "the solver did not answer the query of AA-01 within 0.5 s: stopped (SPEC-23)" in err


def test_spec_24_unknown_fails_naming_the_querys_ids_and_the_solvers_reason(tmp_path, capsys):
    z3 = fake_z3(tmp_path, 'echo unknown; echo \'(:reason-unknown "incomplete quantifiers")\'')
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x yes))\n",
                         DOC, "--z3", z3)
    assert status == 1
    assert 'unknown on the query of AA-01: (:reason-unknown "incomplete quantifiers") (SPEC-24)' in err


def test_spec_25_a_check_running_longer_than_its_limit_stops_and_fails(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x yes))\n",
                         DOC, "--z3", fake_z3(tmp_path, "sleep 5"), "--total-seconds", "0.5")
    assert status == 1 and "ran longer than 0.5 s: stopped (SPEC-25)" in err


def test_spec_23_25_the_limits_are_60_seconds_a_query_and_10_minutes_in_all():
    assert check.QUERY_SECONDS == 60 and check.TOTAL_SECONDS == 600


# --- SPEC-12..SPEC-16: model and text in step -------------------------------------------------------------

def test_spec_12_a_reference_to_no_requirement_fails_naming_it(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x yes))\n"
                         "(not-modelled ZZ-09@0123456789ab \"gone\")\n")
    assert status == 1 and "ZZ-09@0123456789ab: no requirement has the ID ZZ-09 (SPEC-12)" in err


def test_spec_13_a_stale_hash_fails_naming_the_id_and_both_hashes(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause AA-01@0123456789ab a (x yes))\n(clause {AA-02} b (x yes))\n")
    now = check.digest("When `a`, the thing shall do x.")
    assert status == 1 and f"AA-01: the reference's hash 0123456789ab is not its text's {now} (SPEC-13)" in err


def test_spec_14_a_requirement_of_a_modelled_section_with_neither_clause_nor_mark_fails(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n")
    assert status == 1 and "AA-02 is in a modelled section but has neither a clause nor a not-modelled mark (SPEC-14)" in err


def test_spec_15_a_mark_with_no_reason_fails_naming_the_id(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(not-modelled {AA-02})\n")
    assert status == 1 and re.search(r"the mark leaving AA-02@\w+ out of the model gives no reason", err)
    status, _, err = run(tmp_path, capsys, HEAD + '(clause {AA-01} a (x yes))\n(not-modelled {AA-02} "  ")\n')
    assert status == 1 and "AA-02" in err and "gives no reason" in err


def test_spec_16_a_requirement_with_a_clause_and_a_mark_fails_naming_it(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x yes))\n"
                         '(not-modelled {AA-01} "both")\n')
    assert status == 1 and "AA-01 has both a clause and a not-modelled mark (SPEC-16)" in err


# --- SPEC-17..SPEC-22: what the check finds ---------------------------------------------------------------

def test_spec_17_two_clauses_demanding_different_values_in_one_situation_fail_with_ids_outcome_values_and_situation(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x no))\n")
    assert status == 1
    assert "contradiction: AA-01 demands x=yes and AA-02 demands x=no, both in the situation: a=true, b=true (SPEC-17)" in err


def test_spec_17_clauses_that_never_apply_together_do_not_contradict(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(assert (not (and a b)))\n(clause {AA-01} a (x yes))\n(clause {AA-02} b (x no))\n")
    assert status == 0, err


def test_spec_18_a_clause_no_situation_satisfies_fails_naming_it(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(assert (not b))\n(clause {AA-01} a (x yes))\n(clause {AA-02} b (x no))\n")
    assert status == 1 and "AA-02: no situation the model allows satisfies its condition (SPEC-18)" in err
    assert "redundancy" not in err  # an unreachable clause is said once


def test_spec_19_an_outcome_to_be_decided_where_no_clause_decides_it_fails_with_a_situation(tmp_path, capsys):
    model = HEAD.replace("(outcome x (yes no) false)", "(outcome x (yes no) true)")
    status, _, err = run(tmp_path, capsys, model + "(clause {AA-01} (and a (not b)) (x yes))\n(clause {AA-02} (and b (not a)) (x no))\n")
    assert status == 1 and re.search(r"gap: no clause decides x in the situation: a=(true|false), b=\1 \(SPEC-19\)", err)


def test_spec_21_a_waived_gap_is_listed_and_does_not_fail(tmp_path, capsys):
    model = HEAD.replace("(outcome x (yes no) false)", "(outcome x (yes no) true)")
    model += "(clause {AA-01} (and a (not b)) (x yes))\n(clause {AA-02} (and b (not a)) (x no))\n"
    status, out, err = run(tmp_path, capsys, model + '(waive gap x (= a b) "neither or both: said elsewhere")\n')
    assert status == 0, err
    assert "waived: the gap in x where (= a b): neither or both: said elsewhere (SPEC-21)" in out
    # Only where it says: a gap outside it still fails.
    status, _, err = run(tmp_path, capsys, model + '(waive gap x (and a b) "both: said elsewhere")\n')
    assert status == 1 and "gap: no clause decides x in the situation: a=false, b=false" in err


def test_spec_20_a_clause_others_always_cover_fails_naming_it_and_the_clauses_needed(tmp_path, capsys):
    doc = DOC + "- **AA-05** Another.\n"
    model = HEAD + '(clause {AA-01} a (x yes))\n(clause {AA-02} (and a b) (x yes))\n(clause {AA-05} (not a) (x no))\n'
    status, _, err = run(tmp_path, capsys, model, doc)
    assert status == 1
    assert "redundancy: AA-02 demands nothing that AA-01 do not demand too wherever it applies (SPEC-20)" in err
    assert "redundancy: AA-01" not in err  # AA-01 holds where AA-02 does not


def test_spec_21_a_waived_redundancy_is_listed_and_does_not_fail(tmp_path, capsys):
    model = HEAD + '(clause {AA-01} a (x yes))\n(clause {AA-02} (and a b) (x yes))\n(waive redundancy {AA-02} "kept for its own test")\n'
    status, out, err = run(tmp_path, capsys, model)
    assert status == 0, err
    assert re.search(r"waived: the redundancy of AA-02: kept for its own test \(SPEC-21\)", out)


def test_spec_22_a_waiver_with_no_reason_fails_naming_it(tmp_path, capsys):
    model = HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} (and a b) (x yes))\n(waive redundancy {AA-02})\n"
    status, _, err = run(tmp_path, capsys, model)
    assert status == 1 and re.search(r"the waiver of the redundancy of AA-02@\w+ gives no reason", err)
    model = HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x yes))\n(waive gap x a)\n"
    status, _, err = run(tmp_path, capsys, model)
    assert status == 1 and "the waiver of the gap in x where a gives no reason" in err


def test_a_directive_of_no_known_form_fails(tmp_path, capsys):
    status, _, err = run(tmp_path, capsys, HEAD + "(clause {AA-01} a (x yes))\n(clause {AA-02} b (x maybe))\n(check-sat)\n")
    assert status == 1 and "(x maybe): no such outcome, or no such value of it" in err and "(check-sat)" in err


# --- the installer's model, on the repository's requirements ----------------------------------------------

# --- SPEC-48, SPEC-49: coverage and the exempt list ------------------------------------------------------

COVER_DOC = "# R\n\n## Area\n\n### Part\n\n- **AA-01** x.\n\n### Other\n\n- **BB-01** y.\n"


def coverage(tmp_path, exempt, named):
    (tmp_path / "exempt.txt").write_text(exempt)
    reqs = {r.id: r for r in check.requirements("spec/REQUIREMENTS.md", COVER_DOC)[0]}
    headings = {"spec/REQUIREMENTS.md": check.requirements("REQUIREMENTS.md", COVER_DOC)[1], "spec/SECURITY.md": set()}
    entries, errors = check.read_list(tmp_path / "exempt.txt", "exempt.txt", "exempt", "spec", "SPEC-49")
    return errors + check.check_coverage(reqs, headings, named, entries, "exempt.txt")


def test_spec_48_only_headings_directly_holding_requirements_need_a_model(tmp_path):
    out = coverage(tmp_path, "", {("spec/REQUIREMENTS.md", "Area › Part")})
    assert len(out) == 1 and "REQUIREMENTS.md: Area › Other" in out[0] and "SPEC-48" in out[0]


def test_spec_48_an_exempt_heading_needs_no_model(tmp_path):
    assert coverage(tmp_path, '; note\n(exempt "REQUIREMENTS.md: Area › Other" "why")\n',
                    {("spec/REQUIREMENTS.md", "Area › Part")}) == []


def test_spec_48_no_exempt_list_is_an_empty_one(tmp_path):
    assert check.read_list(tmp_path / "none.txt", "none.txt", "exempt", "spec", "SPEC-49") == ([], [])


@pytest.mark.parametrize("entry, named, says", [
    ('(exempt "REQUIREMENTS.md: Area › Gone" "why")', set(), "no such heading"),
    ('(exempt "REQUIREMENTS.md: Area › Other" "why")', {("spec/REQUIREMENTS.md", "Area › Other")}, "a model names it"),
    ('(exempt "REQUIREMENTS.md: Area › Other" "  ")', set(), "no reason"),
    ('(exempt "REQUIREMENTS.md: Area › Other")', set(), "no reason"),
])
def test_spec_49_a_bad_exempt_entry_fails_naming_it(tmp_path, entry, named, says):
    out = coverage(tmp_path, entry + "\n", named | {("spec/REQUIREMENTS.md", "Area › Part")})
    assert any(says in f and "exempt.txt:1" in f and entry.split('"')[1].split(": ")[1] in f for f in out), out


def test_an_exempt_entry_of_no_known_form_fails(tmp_path):
    out = coverage(tmp_path, "(exempted x)\n", {("spec/REQUIREMENTS.md", "Area › Part"), ("spec/REQUIREMENTS.md", "Area › Other")})
    assert len(out) == 1 and "exempt.txt:1" in out[0]


def copy_repo(tmp_path):
    """The repository's documents, the root's and every component's, with the installer's model alone."""
    for doc in (d for folder in check.Repository(REPO).folders for d in (f"{folder}/{name}" for name in check.DOCS) if (REPO / d).is_file()):
        (tmp_path / doc).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / doc, tmp_path / doc)
    (tmp_path / "spec/models/installer").mkdir(parents=True)
    shutil.copy(SPEC / "models/installer/installer.smt2", tmp_path / "spec/models/installer/installer.smt2")
    return tmp_path


def test_restoring_an_old_contradictory_wording_fails_with_the_ids_and_a_situation(tmp_path, capsys):
    """INST-56, removed: a run without --bind after one with it kept the web UI on the old HOST, which
    another requirement, the first whose clause demands loopback, now puts back there."""
    root = copy_repo(tmp_path)
    old = "When install.sh is run without `--bind` after a run with it, the sandbox shall keep the web UI listening on the HOST the last `--bind` gave."
    now = re.search(r"\(clause ([A-Z]+-\d+)@\w+ .*\(listen loopback\)\)", (root / "spec/models/installer/installer.smt2").read_text())[1]
    file = root / check.Repository(root).reqs[now].file
    file.write_text(file.read_text().replace(f"- **{now}**", f"- **INST-56** {old}\n- **{now}**", 1))
    with open(root / "spec/models/installer/installer.smt2", "a") as model:
        model.write(f"(clause INST-56@{check.digest(old)} (and web-applies (not bind) prev-bind) (listen host))\n")
    assert check.main(["--root", str(root), "--z3", Z3]) == 1
    err = capsys.readouterr().err
    found = re.search(rf"contradiction: (?:INST-56 demands listen=host and {now} demands listen=loopback|{now} demands listen=loopback and INST-56 demands listen=host), both in "
                      r"the situation: (.*) \(SPEC-17\)", err)
    assert found, err
    situation = dict(kv.split("=") for kv in found.group(1).split(", "))
    assert situation["script"] == "install-sh" and situation["bind"] == "false" and situation["prev-bind"] == "true"


def test_changing_a_modelled_requirement_fails_until_its_clause_is_checked(tmp_path, capsys):
    root = copy_repo(tmp_path)
    text = (root / "spec/REQUIREMENTS.md").read_text()
    (root / "spec/REQUIREMENTS.md").write_text(text.replace("shall restart Docker only right after finding no container running",
                                                       "shall restart Docker only after finding no container running"))
    assert check.main(["--root", str(root), "--z3", Z3]) == 1
    assert re.search(r"INST-15: the reference's hash \w{12} is not its text's \w{12} \(SPEC-13\)", capsys.readouterr().err)


@pytest.mark.skipif(not os.access(Z3, os.X_OK), reason="no z3")
def test_the_pinned_solver_is_the_one_pyproject_names():
    import subprocess
    pinned = re.search(r'z3-solver==([\d.]+)', (REPO / "pyproject.toml").read_text()).group(1)
    said = subprocess.run([Z3, "--version"], capture_output=True, text=True).stdout
    assert said.startswith(f"Z3 version {'.'.join(pinned.split('.')[:3])}")


def test_only_spec_models_area_area_smt2_is_checked_and_stray_smt2_files_are_ignored(tmp_path, capsys):
    (tmp_path / "spec").mkdir()
    (tmp_path / "spec/REQUIREMENTS.md").write_text(DOC)
    (tmp_path / "spec/SECURITY.md").write_text("# Security\n")
    models = tmp_path / "spec/models"
    for rel in ["area/area.smt2", "foo.smt2", "area/extra.smt2", "area/deep/deep.smt2", "a/b/b.smt2"]:
        (models / rel).parent.mkdir(parents=True, exist_ok=True)
        (models / rel).write_text("(oops")
    assert check.main(["--root", str(tmp_path), "--z3", Z3]) == 1
    err = capsys.readouterr().err
    assert "spec/models/area/area.smt2" in err
    for stray in ["foo.smt2", "extra.smt2", "deep.smt2", "b.smt2"]:
        assert stray not in err


def test_spec_49_an_exempt_entry_naming_a_heading_another_entry_names_fails(tmp_path):
    out = coverage(tmp_path, '(exempt "REQUIREMENTS.md: Area › Other" "a")\n(exempt "REQUIREMENTS.md: Area › Other" "b")\n',
                   {("spec/REQUIREMENTS.md", "Area › Part")})
    assert len(out) == 1 and "exempt.txt:2" in out[0] and "line 1" in out[0] and "SPEC-49" in out[0]


# --- the folders: SPEC-07, SPEC-50, CMP-03..CMP-05 (their ways through the command line: acceptance/test_components.py) ------

@pytest.fixture
def folders(tmp_path):
    """A plugin beside the root, each with a requirement."""
    for file, text in {"spec/REQUIREMENTS.md": "## A\n\n- **AA-01** x.\n", "plugins/p/spec/SECURITY.md": "## B\n\n### C\n\n- **PP-02** y.\n"}.items():
        (tmp_path / file).parent.mkdir(parents=True)
        (tmp_path / file).write_text(text)
    return tmp_path


def test_each_requirement_is_found_by_its_file_its_line_and_its_section(folders):
    there = check.Repository(folders)
    assert there.folders == ["spec", "plugins/p/spec"]
    assert {(r.id, r.file, r.line, r.section) for r in there.reqs.values()} == {("AA-01", "spec/REQUIREMENTS.md", 3, "A"), ("PP-02", "plugins/p/spec/SECURITY.md", 5, "B › C")}


def test_a_models_section_is_of_its_own_folder_unless_it_gives_a_path(folders):
    file = folders / "plugins/p/spec/models/m/m.smt2"
    file.parent.mkdir(parents=True)
    file.write_text('(sections "SECURITY.md: B › C" "drivers/d/spec/SECURITY.md: D")')
    there = check.Repository(folders)
    m, errors = check.read_model(file, "m.smt2", there.folder_of(file))
    assert not errors and [f for f, _, _ in m.sections] == ["plugins/p/spec/SECURITY.md", "drivers/d/spec/SECURITY.md"]


def test_cmp_04_the_highest_ids_are_read_by_area_and_notes_are_not(tmp_path):
    (tmp_path / "ids.txt").write_text("; a note\nAA-07\n\nBB-120\n")
    assert check.read_ids(tmp_path / "ids.txt") == {"AA": "AA-07", "BB": "BB-120"} and check.read_ids(tmp_path / "none") == {}


def test_a_folder_that_no_component_has_fails(folders, capsys):
    assert check.main(["--root", str(folders), "plugins/gone"]) == 1 and "plugins/gone/spec: there is no such folder" in capsys.readouterr().err
