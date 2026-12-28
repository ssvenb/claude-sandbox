"""src/interfaces/driver/host/mounted.py: what of the user's own files the user's executor is to have mounted, by the settings (USR-20 to USR-22), over the stand-ins of tests/stubs."""
import json
import os

import pytest

from interfaces.driver.host import federated, mounted

OF_THE_MACHINE = "/usr/local/share"  # where the stand-in plugin has its host files by default; the directory above where there are none


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    return home


def of(home, *extra, **env) -> dict:
    """{path: (source, write)} without this machine's own; what cannot be, with why."""
    found = mounted.wanted({"HOME": str(home), **env}, list(extra))
    assert all(set(m) <= {"path", "source", "write", "named", "why"} for m in found) and len({m["path"] for m in found}) == len(found)
    return {m["path"]: (m["source"], m["write"], *([m["why"]] if "why" in m else [])) for m in found if not m["path"].startswith(OF_THE_MACHINE)}


def settings(home, file, content):
    path = home / ".config/claude-sandbox" / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content))
    path.chmod(0o600)


def written(home):
    return {str(home / d): (str(home / d), True) for d in (".config/claude-sandbox", ".an-agent")}


def test_USR_20_the_written_ones_are_made_and_what_is_read_is_there_or_left_out(home):
    assert of(home) == written(home)
    assert all((home / d).stat().st_mode & 0o777 == 0o700 for d in (".config", ".config/claude-sandbox", ".an-agent"))
    (home / ".config/gcloud").mkdir()
    (home / ".another-agent").mkdir()
    (home / ".an-agent.json").write_text("{}")  # directly in the home: alone (USR-22)
    assert of(home) == {**written(home), **{str(home / d): (str(home / d), False) for d in (".config/gcloud", ".another-agent", ".an-agent.json")}}


def test_USR_20_a_setting_of_this_machines_stands_in_the_defaults_place_and_a_projects_beside_it(home, tmp_path, monkeypatch):
    for name in ("an-agent", "another-agent", "of-a-project"):
        (tmp_path / name).mkdir()
    (home / ".another-agent").mkdir()
    settings(home, "settings.json", {"agents": {"an-agent": {"dir": str(tmp_path / "an-agent")}, "another-agent": {"dir": str(tmp_path / "another-agent")}}})
    found = of(home)
    assert found[str(tmp_path / "an-agent")][1] and not found[str(tmp_path / "another-agent")][1] and str(home / ".another-agent") not in found and str(home / ".an-agent") not in found
    owner = next(o for o in mounted.config.declared({"HOME": str(home)}) if o.where == ("agents", "another-agent"))
    [declared] = owner.manifest["userFiles"]
    its = lambda *content: [str(p) for p in mounted.places({"HOME": str(home)}, owner, declared, list(content))]  # noqa: E731
    assert its(("project", {"agents": {"another-agent": {"dir": "~/x"}}})) == [str(home / "x"), str(home / ".another-agent")]
    assert its(("project", {"agents": "no object"}), ("role", {"agents": {"another-agent": None}})) == [str(home / ".another-agent")]


def test_USR_20_a_link_is_followed_for_the_source_alone(home, tmp_path):
    (tmp_path / "dotfiles").mkdir()
    (home / ".an-agent").symlink_to(tmp_path / "dotfiles")
    assert of(home)[str(home / ".an-agent")] == (str(tmp_path / "dotfiles"), True)


def test_USR_20_settings_that_cannot_be_read_stop_nothing(home):
    settings(home, "groups/g.json", {})
    for file in ("settings.json", "roles.json", "auth.json", "groups/g.json"):
        (home / ".config/claude-sandbox" / file).write_text("no json")
    assert of(home) == written(home)


def test_USR_20_one_that_cannot_be_made_says_why(home, tmp_path):
    (tmp_path / "file").write_text("")
    settings(home, "settings.json", {"agents": {"an-agent": {"dir": str(tmp_path / "file/an-agent")}}})
    assert "it could not be made" in of(home)[str(tmp_path / "file/an-agent")][2]


def test_USR_12_the_directories_of_what_a_federated_credential_names_whether_or_not_the_file_is_there(home, tmp_path):
    for name in ("tokens", "certificates", "chain", "adc"):
        (tmp_path / name).mkdir()
    pairs = tmp_path / "certificates/config.json"
    pairs.write_text(json.dumps({"cert_configs": {"workload": {"cert_path": str(tmp_path / "certificates/c.pem"), "key_path": "relative"}}}))
    settings(home, "auth.json", {"cloud": {"type": "gcp-service-account"}, "other": {"type": "a-token"}})
    settings(home, "auth-files/cloud/credential", {"type": "external_account", "credential_source": {"file": str(tmp_path / "tokens/none-yet")}})
    settings(home, "auth-files/other/credential", {"type": "external_account", "credential_source": {"file": "/etc/hostname"}})
    adc = tmp_path / "adc/my.json"
    adc.write_text(json.dumps({"type": "external_account", "credential_source": {"certificate": {"certificate_config_location": str(pairs), "trust_chain_path": str(tmp_path / "chain/t.pem")}}}))
    found = of(home, GOOGLE_APPLICATION_CREDENTIALS=str(adc))
    assert {k: v[1] for k, v in found.items() if k not in written(home)} == {str(tmp_path / n): False for n in ("tokens", "certificates", "chain", "adc")}


def test_USR_22_a_file_directly_in_a_home_that_is_a_link_is_alone_by_either_spelling(tmp_path):
    """Regression: a credential that names the home's real path had the whole home mounted."""
    home, real = tmp_path / "home", tmp_path / "data/alice"
    real.mkdir(parents=True)
    home.symlink_to(real)
    settings(home, "auth.json", {"cloud": {"type": "gcp-service-account"}})
    settings(home, "auth-files/cloud/credential", {"type": "external_account", "credential_source": {"file": str(real / "token")}})
    (real / "token").write_text("t")
    (real / ".an-agent.json").write_text("{}")
    assert {k: v for k, v in of(home).items() if not v[1]} == {str(real / "token"): (str(real / "token"), False), str(home / ".an-agent.json"): (str(real / ".an-agent.json"), False)}


def test_what_a_credential_names_is_told_without_its_files():
    assert federated.named(b"no json", {}) == [] == federated.named(b'{"type": "authorized_user"}', {})
    assert federated.named(json.dumps({"type": "external_account", "credential_source": {"file": 3, "certificate": {"use_default_certificate_config": True}}}).encode(), {"HOME": "/h"}) == ["/h/.config/gcloud/certificate_config.json"]


def test_USR_20_mount_names_directories_to_read_and_what_is_within_another_is_named_too(home, tmp_path):
    (home / ".an-agent/sub").mkdir(parents=True)
    settings(home, "auth.json", {"cloud": {"type": "gcp-service-account"}})
    settings(home, "auth-files/cloud/credential", {"type": "external_account", "credential_source": {"file": str(home / ".an-agent/sub/token")}})
    assert of(home) == {**written(home), str(home / ".an-agent/sub"): (str(home / ".an-agent/sub"), False)}, "whether the outer one may be mounted is not known here"
    found = mounted.wanted({"HOME": str(home)}, [str(tmp_path), str(home / "none"), str(home / ".an-agent")])
    named = {m["path"]: (m["write"], m.get("why")) for m in found if m["named"]}
    assert named == {str(tmp_path): (False, None), str(home / "none"): (False, "there is no such directory"), str(home / ".an-agent"): (True, None)}


def test_it_answers_json_as_a_program_of_its_own(home):
    import subprocess
    import sys
    done = subprocess.run([sys.executable, "-I", mounted.__file__, "/usr"], capture_output=True, text=True, env={"HOME": str(home), "PATH": os.environ["PATH"]}, check=True)
    assert "/usr" in [m["path"] for m in json.loads(done.stdout)]
