"""Acceptance tests of the model check's coverage rule (SPEC-48, SPEC-49) and the CI model (SPEC-47),
through its command line: `spec/check.py --root ROOT`, its exit status and what it prints. Each runs on a
small repository of its own: REQUIREMENTS.md, SECURITY.md, a model under spec/models and an exempt list."""
import shutil
import subprocess
import sys
from pathlib import Path


REPO = Path(__file__).resolve().parents[3]
CHECK = REPO / "spec/check.py"
# The spec group's pinned solver: the model check's tests run only where it is (SPEC-10, CI-01: the model
# check's job, on pull requests), so its absence fails them rather than skipping them (#410).
Z3 = shutil.which("z3") or str(Path(sys.executable).parent / "z3")

REQS = """# Requirements

## Area

Holds no requirement itself.

### Part

- **AA-01** The thing shall do x.

### Other

- **BB-01** The other thing shall do y.
"""

SEC = """# Security

## Guard

- **SG-01** The guard shall hold.
"""


def model(*sections):
    """A model naming these sections, marking every requirement of them as not modelled."""
    ids = {"REQUIREMENTS.md: Area › Part": "AA-01", "REQUIREMENTS.md: Area › Other": "BB-01",
           "SECURITY.md: Guard": "SG-01"}
    return "\n".join([
        "(sections " + " ".join(f'"{s}"' for s in sections) + ")",
        "(declare-const a Bool)",
        "(outcome x (yes no) false)",
        *(f'(not-modelled {{{ids[s]}}} "a standalone fact")' for s in sections),
    ]) + "\n"


def run(tmp_path, sections, exempt=None):
    """The check on the small repository: its status and its whole output."""
    (tmp_path / "spec/models/m").mkdir(parents=True)
    (tmp_path / "spec/REQUIREMENTS.md").write_text(REQS)
    (tmp_path / "spec/SECURITY.md").write_text(SEC)
    text = model(*sections)
    for rid in ("AA-01", "BB-01", "SG-01"):
        if "{" + rid + "}" in text:
            ref = subprocess.run([sys.executable, "-I", str(CHECK), "--root", str(tmp_path), "--hash", rid],
                                 capture_output=True, text=True, check=True).stdout.strip()
            text = text.replace("{" + rid + "}", ref)
    (tmp_path / "spec/models/m/m.smt2").write_text(text)
    if exempt is not None:
        (tmp_path / "spec/models/exempt.txt").write_text(exempt)
    p = subprocess.run([sys.executable, "-I", str(CHECK), "--root", str(tmp_path), "--z3", Z3],
                       capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


ALL = ("REQUIREMENTS.md: Area › Part", "REQUIREMENTS.md: Area › Other", "SECURITY.md: Guard")


def test_spec_48_every_heading_with_requirements_named_by_a_model_passes(tmp_path):
    status, out = run(tmp_path, ALL, exempt="")
    assert status == 0, out


def test_spec_48_a_heading_with_requirements_named_by_no_model_fails_naming_it(tmp_path):
    status, out = run(tmp_path, ("REQUIREMENTS.md: Area › Part",), exempt="")
    assert status == 1, out
    assert "Area › Other" in out
    assert "Guard" in out
    # Area holds no requirement directly: the rule does not ask for it.
    assert not any(line.rstrip().endswith("REQUIREMENTS.md: Area") for line in out.splitlines()), out


def test_spec_48_a_heading_on_the_exempt_list_with_a_reason_needs_no_model(tmp_path):
    status, out = run(tmp_path, ("REQUIREMENTS.md: Area › Part", "SECURITY.md: Guard"),
                      exempt='(exempt "REQUIREMENTS.md: Area › Other" "checked elsewhere")\n')
    assert status == 0, out


def test_spec_48_without_an_exempt_list_an_unnamed_heading_fails(tmp_path):
    status, out = run(tmp_path, ("REQUIREMENTS.md: Area › Part", "SECURITY.md: Guard"))
    assert status == 1, out
    assert "Area › Other" in out


def test_spec_49_an_exempt_entry_naming_a_heading_its_file_lacks_fails_naming_it(tmp_path):
    status, out = run(tmp_path, ALL, exempt='(exempt "REQUIREMENTS.md: Area › Missing" "gone")\n')
    assert status == 1, out
    assert "Area › Missing" in out


def test_spec_49_an_exempt_entry_naming_a_heading_a_model_names_fails_naming_it(tmp_path):
    status, out = run(tmp_path, ALL, exempt='(exempt "REQUIREMENTS.md: Area › Part" "modelled anyway")\n')
    assert status == 1, out
    assert "Area › Part" in out


def test_spec_49_an_exempt_entry_with_an_empty_reason_fails_naming_it(tmp_path):
    status, out = run(tmp_path, ("REQUIREMENTS.md: Area › Part", "SECURITY.md: Guard"),
                      exempt='(exempt "REQUIREMENTS.md: Area › Other" "")\n')
    assert status == 1, out
    assert "Area › Other" in out


def test_spec_49_an_exempt_entry_with_no_reason_fails_naming_it(tmp_path):
    status, out = run(tmp_path, ("REQUIREMENTS.md: Area › Part", "SECURITY.md: Guard"),
                      exempt='(exempt "REQUIREMENTS.md: Area › Other")\n')
    assert status == 1, out
    assert "Area › Other" in out


def test_spec_49_an_exempt_entry_naming_a_heading_another_entry_names_fails_naming_it(tmp_path):
    status, out = run(tmp_path, ("REQUIREMENTS.md: Area › Part", "SECURITY.md: Guard"),
                      exempt='(exempt "REQUIREMENTS.md: Area › Other" "checked elsewhere")\n'
                             '(exempt "REQUIREMENTS.md: Area › Other" "and again")\n')
    assert status == 1, out
    assert "Area › Other" in out


def test_spec_47_the_ci_model_names_tests_in_ci_and_passes():
    text = (REPO / "spec/models/ci/ci.smt2").read_text()
    assert '"REQUIREMENTS.md: Tests in CI"' in text
    p = subprocess.run([sys.executable, "-I", str(CHECK), "--z3", Z3, str(REPO / "spec/models/ci/ci.smt2")],
                       capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stderr
    assert "spec/models/ci/ci.smt2: " in p.stdout and ": passed" in p.stdout
