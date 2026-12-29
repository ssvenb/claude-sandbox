"""Acceptance tests of the model check over the root's `spec/` and every component's (SPEC-02, SPEC-06, SPEC-07, SPEC-12, SPEC-48 to SPEC-50, CMP-03 to
CMP-05), through its command line: `spec/check.py --root ROOT …`, its exit status and what it prints. Each runs on a small repository of its own, which Git
tracks, with two plugins, a driver that one of them is built on (`builtOn` of its manifest, CMP-22) and the rules of this repository's architecture check.

What the requirements leave open and these tests fix: `spec/models/shared.txt` is written as the exempt list is, `(shared "FILE: Heading › Subheading"
"reason")`; `spec/models/ids.txt` has a line for each area, the highest ID ever used in it (`AA-07`), and lines that begin with `;` for whoever reads it."""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
CHECK = REPO / "spec/check.py"
Z3 = shutil.which("z3") or str(Path(sys.executable).parent / "z3")  # its absence fails the tests (test_coverage.py)
ONE, TWO, DRIVER = "plugins/one", "plugins/two", "drivers/below"


def ref(rid, text) -> str:
    """SPEC-03, of a text that is normalized as it stands."""
    return f"{rid}@{hashlib.sha256(text.encode()).hexdigest()[:12]}"


def document(title, **headings) -> str:
    """A document: {heading: {ID with _ for -: text}}."""
    return f"# {title}\n" + "".join(f"\n## {h}\n\n" + "".join(f"- **{rid.replace('_', '-')}** {text}\n" for rid, text in its.items()) for h, its in headings.items())


def model(sections, marks) -> str:
    return "\n".join(["(sections " + " ".join(f'"{s}"' for s in sections) + ")", "(declare-const a Bool)", "(outcome x (yes no) false)",
                      *(f'(not-modelled {m} "a standalone fact")' for m in marks)]) + "\n"


TEXT = {"AA_01": "The root shall hold.", "SG_01": "The root shall guard.", "ON_01": "The plugin one shall do x.", "ON_02": "The plugin one shall guard.",
        "TW_01": "The plugin two shall do y.", "DR_01": "The driver shall do z."}
REFS = {rid: ref(rid.replace("_", "-"), text) for rid, text in TEXT.items()}


def has(*ids) -> dict:
    return {rid: TEXT[rid] for rid in ids}


def good() -> dict:
    """A repository that passes: {path: text}. Each component's model names its own headings; `one` is built on the driver; the root's model `across` names the
    root's own and what `one` is to guard."""
    return {
        "spec/REQUIREMENTS.md": document("Requirements", Area=has("AA_01")),
        "spec/SECURITY.md": document("Security", Guard=has("SG_01")),
        "spec/models/across/across.smt2": model(["REQUIREMENTS.md: Area", "SECURITY.md: Guard", f"{ONE}/spec/SECURITY.md: Keys"], [REFS["AA_01"], REFS["SG_01"], REFS["ON_02"]]),
        "spec/models/shared.txt": '; headings of the root\'s\n(shared "REQUIREMENTS.md: Area" "it holds of all")\n(shared "SECURITY.md: Guard" "it holds of all")\n',
        "spec/models/ids.txt": "; the highest ever used\nAA-01\nSG-01\nON-07\nTW-01\nDR-01\n",
        "spec/models/exempt.txt": "",
        f"{ONE}/spec/REQUIREMENTS.md": document("One", Work=has("ON_01")),
        f"{ONE}/spec/SECURITY.md": document("One", Keys=has("ON_02")),
        f"{ONE}/spec/models/one/one.smt2": model(["REQUIREMENTS.md: Work"], [REFS["ON_01"]]),
        f"{TWO}/spec/REQUIREMENTS.md": document("Two", Work=has("TW_01")),
        f"{TWO}/spec/models/two/two.smt2": model(["REQUIREMENTS.md: Work"], [REFS["TW_01"]]),
        f"{DRIVER}/spec/REQUIREMENTS.md": document("Below", Work=has("DR_01")),
        f"{DRIVER}/spec/models/below/below.smt2": model(["REQUIREMENTS.md: Work"], [REFS["DR_01"]]),
        f"{ONE}/plugin.json": json.dumps({"builtOn": DRIVER}), f"{TWO}/plugin.json": "{}", f"{DRIVER}/driver.json": "{}",
        "tests/unit/test_architecture.py": (REPO / "tests/unit/test_architecture.py").read_text(), ".github/ci.py": (REPO / ".github/ci.py").read_text(),
    }


def check(tmp_path, changed, *args) -> tuple[int, str, str]:
    """The check with these arguments on `good()` with these files changed (None: gone): its status, standard output and standard error."""
    for path, text in {**good(), **changed}.items():
        if text is not None:
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / path).write_text(text)
    shutil.copytree(REPO / "tests/support", tmp_path / "tests/support", ignore=shutil.ignore_patterns("__pycache__"))
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    p = subprocess.run([sys.executable, "-I", str(CHECK), "--root", str(tmp_path), "--z3", Z3, *args], capture_output=True, text=True, timeout=120, cwd=tmp_path)
    return p.returncode, p.stdout, p.stderr


def passes(tmp_path, changed, *args) -> str:
    status, out, err = check(tmp_path, changed, *args)
    assert status == 0, out + err
    return out


def fails(tmp_path, changed, *args, naming) -> None:
    status, out, err = check(tmp_path, changed, *args)
    assert status == 1, f"it passes:\n{out}{err}"
    lacking = [n for n in naming if n not in err]
    assert not lacking, f"the failure does not name {lacking}:\n{err}"
    assert "Traceback" not in err, err


STALE = model(["REQUIREMENTS.md: Work"], ["ON-01@000000000000"])  # a reference whose text is another now (SPEC-13)


# --- SPEC-06, SPEC-50: every folder, or one component's ---------------------------------------------------------------------

def test_spec_06_spec_50_without_a_component_it_checks_the_root_s_and_every_component_s_models(tmp_path):
    out = passes(tmp_path, {})
    for its in ("spec/models/across/across.smt2", f"{ONE}/spec/models/one/one.smt2", f"{TWO}/spec/models/two/two.smt2", f"{DRIVER}/spec/models/below/below.smt2"):
        assert [line for line in out.splitlines() if line.startswith(its) and line.endswith("passed")], f"{its} was not checked:\n{out}"


def test_spec_06_a_component_s_model_that_fails_fails_the_check(tmp_path):
    fails(tmp_path, {f"{ONE}/spec/models/one/one.smt2": STALE}, naming=["ON-01", "000000000000"])


def test_spec_50_given_a_component_it_fails_for_that_one_s(tmp_path):
    fails(tmp_path, {f"{ONE}/spec/models/one/one.smt2": STALE}, ONE, naming=["ON-01"])


@pytest.mark.parametrize("beside", [{f"{ONE}/spec/models/one/one.smt2": STALE}, {"spec/models/shared.txt": ""}, {"spec/REQUIREMENTS.md": document("R", Area=has("AA_01"), Other={"AA_09": "It is not modelled."})}],
                         ids=["another's model is stale", "the root's list lacks its headings", "a heading of the root's is in no model"])
def test_spec_50_given_a_component_it_checks_that_one_s_alone(tmp_path, beside):
    out = passes(tmp_path, beside, TWO)
    assert f"{TWO}/spec/models/two/two.smt2" in out and "one.smt2" not in out and "across.smt2" not in out, out


def test_spec_50_given_a_component_it_takes_what_other_models_name_of_its_headings(tmp_path):
    """SPEC-50, SPEC-48: `one`'s Keys is named by the root's model alone, and that is enough; with no model that names it, it is not."""
    passes(tmp_path, {}, ONE)
    other = tmp_path / "other"
    other.mkdir()
    fails(other, {"spec/models/across/across.smt2": model(["REQUIREMENTS.md: Area", "SECURITY.md: Guard"], [REFS["AA_01"], REFS["SG_01"]])}, ONE, naming=["Keys"])


# --- SPEC-07, SPEC-08, SPEC-12: what a model may name -------------------------------------------------------------------------

def naming_too(section, *marks) -> dict:
    return {f"{ONE}/spec/models/one/one.smt2": model(["REQUIREMENTS.md: Work", section], [REFS["ON_01"], *marks])}


def test_spec_07_a_component_s_model_may_name_a_section_of_what_it_is_built_on(tmp_path):
    passes(tmp_path, naming_too(f"{DRIVER}/spec/REQUIREMENTS.md: Work", REFS["DR_01"]))


@pytest.mark.parametrize("args", [(), (ONE,)], ids=["with every component", "of that component"])
def test_spec_07_a_component_s_model_that_names_another_s_section_fails(tmp_path, args):
    fails(tmp_path, naming_too(f"{TWO}/spec/REQUIREMENTS.md: Work", REFS["TW_01"]), *args, naming=[TWO, "one.smt2"])


def test_spec_07_what_is_below_may_not_name_what_is_built_on_it(tmp_path):
    fails(tmp_path, {f"{DRIVER}/spec/models/below/below.smt2": model(["REQUIREMENTS.md: Work", f"{ONE}/spec/REQUIREMENTS.md: Work"], [REFS["DR_01"], REFS["ON_01"]])}, naming=[ONE, "below.smt2"])


def test_spec_08_a_heading_that_a_component_s_document_does_not_have_fails_naming_it(tmp_path):
    fails(tmp_path, naming_too(f"{DRIVER}/spec/REQUIREMENTS.md: Play"), naming=["Play"])


def test_spec_12_a_reference_to_an_id_that_no_document_has_fails_naming_it(tmp_path):
    fails(tmp_path, {f"{TWO}/spec/models/two/two.smt2": model(["REQUIREMENTS.md: Work"], [REFS["TW_01"], "ZZ-01@123456789abc"])}, naming=["ZZ-01"])


# --- SPEC-48, SPEC-49: each folder's own exempt list --------------------------------------------------------------------------------

MORE = {f"{TWO}/spec/REQUIREMENTS.md": document("Two", Work=has("TW_01"), Rest={"TW_02": "It shall rest."}),
        "spec/models/ids.txt": good()["spec/models/ids.txt"].replace("TW-01", "TW-02")}


def test_spec_48_a_component_s_heading_that_no_model_names_fails_naming_it_and_its_file(tmp_path):
    fails(tmp_path, MORE, naming=[f"{TWO}/spec/REQUIREMENTS.md", "Rest"])


def test_spec_48_the_component_s_own_exempt_list_leaves_it_out(tmp_path):
    passes(tmp_path, {**MORE, f"{TWO}/spec/models/exempt.txt": '(exempt "REQUIREMENTS.md: Rest" "nothing to conflict with")\n'})


def test_spec_48_the_root_s_exempt_list_does_not(tmp_path):
    fails(tmp_path, {**MORE, "spec/models/exempt.txt": '(exempt "REQUIREMENTS.md: Rest" "nothing to conflict with")\n'}, naming=[f"{TWO}/spec/REQUIREMENTS.md", "Rest"])


@pytest.mark.parametrize("entry", ['(exempt "REQUIREMENTS.md: Gone" "it was there")', '(exempt "REQUIREMENTS.md: Work" "modelled anyway")', '(exempt "REQUIREMENTS.md: Rest" "")'],
                         ids=["no such heading", "a model names it", "no reason"])
def test_spec_49_an_entry_of_a_component_s_exempt_list_is_held_to_the_same(tmp_path, entry):
    heading = entry.split('"')[1].partition(": ")[2]
    fails(tmp_path, {**MORE, f"{TWO}/spec/models/exempt.txt": entry + "\n"}, naming=[heading])


# --- SPEC-02: a link's target is no part of the text -----------------------------------------------------------------------------------

def hash_of(tmp_path, name, text) -> str:
    """What the check gives as the reference of a requirement of this text."""
    root = tmp_path / name
    root.mkdir()
    return passes(root, {"spec/REQUIREMENTS.md": document("Requirements", Area={"AA_01": text})}, "--hash", "AA-01").strip()


def test_spec_02_a_link_s_target_is_no_part_of_the_hash_and_all_else_is(tmp_path):
    """SPEC-02: `[text](target)` counts as `[text]`, so a document that moves keeps its hashes; the link's words, its brackets and other markup count."""
    said = "See [the rules](ARCHITECTURE.md#rules) and [more](x.md)."
    was = hash_of(tmp_path, "was", said)
    assert was == ref("AA-01", "See [the rules] and [more].")
    assert hash_of(tmp_path, "moved", "See [the rules](../../spec/ARCHITECTURE.md#rules) and [more](../x.md).") == was
    for n, other in enumerate(("See [the rule](ARCHITECTURE.md#rules) and [more](x.md).", "See the rules and more.", "See [the `rules`](ARCHITECTURE.md#rules) and [more](x.md).")):
        assert hash_of(tmp_path, f"other{n}", other) != was, other


# --- CMP-03: the root's list of what it shares --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("shared, heading", [
    ('(shared "REQUIREMENTS.md: Area" "it holds of all")\n', "Guard"),
    (good()["spec/models/shared.txt"] + '(shared "REQUIREMENTS.md: Gone" "it was there")\n', "Gone"),
    (good()["spec/models/shared.txt"].replace('"SECURITY.md: Guard" "it holds of all"', '"SECURITY.md: Guard" ""'), "Guard"),
    (good()["spec/models/shared.txt"].replace('"SECURITY.md: Guard" "it holds of all"', '"SECURITY.md: Guard"'), "Guard"),
    (None, "Area"),
], ids=["a heading that is not on it", "an entry for no heading", "an empty reason", "no reason", "no list"])
def test_cmp_03_the_root_s_headings_are_on_its_list_with_a_reason_or_the_check_fails_naming_them(tmp_path, shared, heading):
    fails(tmp_path, {"spec/models/shared.txt": shared}, naming=[heading])


def test_cmp_03_a_heading_that_holds_no_requirement_itself_needs_no_entry(tmp_path):
    passes(tmp_path, {"spec/REQUIREMENTS.md": document("Requirements", Area=has("AA_01")) + "\n## Built so far\n\nNothing.\n"})


# --- CMP-04: IDs ----------------------------------------------------------------------------------------------------------------------------

def test_cmp_04_an_id_that_two_requirements_have_fails_naming_it(tmp_path):
    fails(tmp_path, {f"{TWO}/spec/SECURITY.md": document("Two", Work={"ON_01": "It shall be another's too."})}, naming=["ON-01"])


def test_cmp_04_a_number_above_the_highest_ever_used_fails_naming_the_id(tmp_path):
    changed = {f"{ONE}/spec/REQUIREMENTS.md": document("One", Work={**has("ON_01"), "ON_08": "It shall be new."}),
               f"{ONE}/spec/models/one/one.smt2": model(["REQUIREMENTS.md: Work"], [REFS["ON_01"], ref("ON-08", "It shall be new.")])}
    fails(tmp_path, changed, naming=["ON-08"])
    other = tmp_path / "other"
    other.mkdir()
    passes(other, {**changed, "spec/models/ids.txt": good()["spec/models/ids.txt"].replace("ON-07", "ON-08")})


def test_cmp_04_an_area_that_the_list_does_not_have_fails_naming_the_id(tmp_path):
    fails(tmp_path, {"spec/models/ids.txt": good()["spec/models/ids.txt"].replace("TW-01\n", "")}, naming=["TW-01"])


@pytest.mark.parametrize("area, wanted", [("ON", "ON-08"), ("AA", "AA-02")], ids=["a later one is gone since", "the highest there is"])
def test_cmp_04_next_prints_the_id_after_the_highest_ever_used(tmp_path, area, wanted):
    assert passes(tmp_path, {}, "--next", area).split() == [wanted]


# --- CMP-05: where a requirement is ----------------------------------------------------------------------------------------------------------

def test_cmp_05_where_prints_the_file_and_the_line_of_each(tmp_path):
    out = passes(tmp_path, {}, "--where", "AA-01", "ON-02", "DR-01").splitlines()
    assert len(out) == 3, out
    for line, (rid, file) in zip(out, (("AA-01", "spec/REQUIREMENTS.md"), ("ON-02", f"{ONE}/spec/SECURITY.md"), ("DR-01", f"{DRIVER}/spec/REQUIREMENTS.md"))):
        at = next(n for n, said in enumerate(good()[file].splitlines(), 1) if rid in said)
        assert rid in line and f"{file}:{at}" in line, line


def test_cmp_05_where_exits_1_for_an_id_that_no_requirement_has_and_still_says_where_the_others_are(tmp_path):
    status, out, err = check(tmp_path, {}, "--where", "ZZ-01", "TW-01")
    assert status == 1 and f"{TWO}/spec/REQUIREMENTS.md:" in out and "ZZ-01" in out + err, out + err
