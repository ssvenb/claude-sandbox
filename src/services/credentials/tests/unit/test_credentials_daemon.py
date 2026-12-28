"""The credentials service's daemon (src/services/credentials/host/daemon.py), served in this process,
its jobs answered by job executors of the test's own (conftest.py's `play`): a run's credentials put and removed
(CRED-02..CRED-05), its timed ones minted and refreshed (CRED-06, TOK-09..TOK-19), tokens answered and
reused (CRED-11, CRED-12, CRED-15); and its typed wrappers (client.py, SVC-48)."""
import stat
import threading
import types
from pathlib import Path

import pytest

from acceptance.services import token
from support.poll import until
from services.credentials.host import daemon as credentials_daemon
from interfaces.service.host.credentials import Credentials, wrong_declaration
from services.credentials.host.tokens import TokenError
from services.interface.server import Error, jobs

RUN = "0a1b2c"


@pytest.fixture
def svc(home, env, serve, play):
    """The daemon and its callers. A job answers what `svc.answers` says for its kind and arguments, {"warn", "value"} with
    a word on its standard error, {"fail": why} failing so; `svc.log()`: the starts of all of them, the run's executor's
    and the user's, each with its `argv`."""
    s = types.SimpleNamespace(service=serve(credentials_daemon.Credentials()), home=home, env=env, said={}, started=[])
    s.run_env = {**env, "RUN_VAR": "r"}

    def answer(job):
        argv = [job["kind"], *job["args"]]
        s.started.append({**job, "argv": argv})
        said = s.said.get(" ".join(argv))
        if isinstance(said, dict) and "fail" in said:
            raise SystemExit(said["fail"])
        return (said["value"], said["warn"] + "\n") if isinstance(said, dict) and "warn" in said else said
    s.play = lambda identity: play("credentials", answer, identity)
    s.answers = lambda said: setattr(s, "said", said)
    s.log = lambda: list(s.started)
    s.driver = Credentials(None, env)
    s.as_ = lambda identity: Credentials(token(home, identity), env)
    s.executor = s.play("executor")
    return s


def opened(s, credentials=(), providers=()):
    """The run opened, its executor connected."""
    said = s.driver.open_run(RUN, s.run_env, list(credentials), list(providers))
    s.play(f"executor@{RUN}")
    return said


# --- put and remove (CRED-01..CRED-05) -----------------------------------------------------------------

def test_put_replaces_and_remove_removes_in_the_runs_directory(svc):
    said = opened(svc)
    directory = Path(said["credentials"])
    assert directory == svc.service.dir / "runs" / RUN / "credentials" and list(directory.iterdir()) == []  # there, whoever puts something in it or not (CRED-01)
    p = svc.as_(f"plugin:p@{RUN}")
    p.put("a", "1")
    p.put("a", "2")
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert (directory / "a").read_text() == "2" and stat.S_IMODE((directory / "a").stat().st_mode) == 0o600
    p.remove("a")
    p.remove("never")
    assert list(directory.iterdir()) == []
    svc.driver.close_run(RUN)
    assert not directory.exists()


@pytest.mark.parametrize("name, data, which", [("", "x", "name"), (".x", "x", "name"), ("a/b", "x", "name"),
                                               ("ü", "x", "name"), ("a" * 65, "x", "name"), ("ok", "x" * 65537, "data")])
def test_a_bad_name_or_data_is_a_bad_request(svc, name, data, which):
    opened(svc)
    with pytest.raises(Error) as e:
        svc.as_(f"plugin:p@{RUN}").put(name, data)
    assert e.value.kind == "bad_request" and which in e.value.message


def test_anothers_credential_is_a_conflict_naming_its_owner(svc):
    opened(svc, credentials=[{"owner": "plugin:first", "name": "timed", "interval": 60, "timeout": 5}])
    svc.as_(f"plugin:first@{RUN}").put("mine", "1")
    other = svc.as_(f"agent:claude@{RUN}")
    for call in (lambda: other.put("mine", "2"), lambda: other.remove("mine"), lambda: other.put("timed", "x")):
        with pytest.raises(Error, match="Plugin 'first'") as e:
            call()
        assert e.value.kind == "conflict"
    svc.as_(f"plugin:first@{RUN}").remove("mine")
    other.put("mine", "now the agent's")  # removed: no one's any more


@pytest.mark.parametrize("left", ["an unreadable record", "no record"])
def test_forget_run_leaves_no_credential_of_a_run_the_daemon_could_not_take_back(svc, left):
    """SVC-36: its files go though the run is not open here: nothing else would ever look for them."""
    opened(svc)
    svc.as_(f"agent:mine@{RUN}").put("key", "hunter2")
    svc.service.stop()
    at = {"collection": "runs", "key": [RUN]}
    svc.service.store.ask("record.put", {**at, "value": ["damaged"]}) if left == "an unreadable record" else svc.service.store.ask("record.remove", at)
    folder = svc.service.run_dir(RUN)
    (folder / ".put-key-1").write_text("hunter2")  # as a daemon killed on the way leaves it
    again = credentials_daemon.Credentials()
    again.start(svc.env)
    again.stop()
    assert again.runs == {} and (folder / "credentials/key").read_text() == "hunter2"
    again._forget_run(None, RUN)
    assert not folder.exists()


def test_what_forget_run_cannot_remove_is_said(svc):
    opened(svc)
    svc.driver.close_run(RUN)
    folder = svc.service.run_dir(RUN) / "credentials"
    folder.mkdir(parents=True)
    (folder / "left").write_text("x")
    folder.chmod(0o500)
    try:
        with pytest.raises(Error, match=f"the secret credentials/{RUN}: Permission denied") as e:
            svc.driver.forget_run(RUN)
    finally:
        folder.chmod(0o700)
    assert e.value.kind == "failed"


def test_two_owners_declaring_one_name_are_a_conflict(svc):
    with pytest.raises(Error, match=r"Plugin 'a' and Agent 'b' both declare the timed credential 'x'") as e:
        opened(svc, credentials=[{"owner": "plugin:a", "name": "x", "interval": 60, "timeout": 5},
                                 {"owner": "agent:b", "name": "x", "interval": 60, "timeout": 5}])
    assert e.value.kind == "conflict"


# --- timed credentials (CRED-06, CRED-09, TOK-09..TOK-19) -------------------------------------------------

DECLARED = [{"owner": "plugin:p", "name": "tok", "interval": 120, "timeout": 10},
            {"owner": "agent:a", "name": "none", "interval": 60, "timeout": 10}]


def test_the_first_mint_runs_each_as_a_job_of_its_owner_with_the_runs_environment(svc):
    svc.answers({"mint plugin p tok": {"warn": "heads up", "value": "t-1"}, "mint agent a none": None})
    said = opened(svc, credentials=DECLARED)
    done = svc.driver.mint(RUN)
    assert done["credentials"] == ["tok"] and done["said"] == "heads up\n" and "log" not in done  # no refresh log (TOK-17)
    assert (Path(said["credentials"]) / "tok").read_text() == "t-1" and not (Path(said["credentials"]) / "none").exists()
    jobs_ = {tuple(e["argv"]): e for e in svc.log()}
    for argv, who in ((("mint", "plugin", "p", "tok"), f"plugin:p@{RUN}"), (("mint", "agent", "a", "none"), f"agent:a@{RUN}")):
        assert jobs_[argv]["tokens"] == {who: token(svc.home, who)} and jobs_[argv]["timeout"] == 10
    assert all(e["env"] == svc.run_env for e in jobs_.values())


def test_a_first_mint_that_fails_fails_naming_its_owner_and_credential(svc):
    svc.answers({"mint plugin p tok": {"fail": "the vault is sealed"}, "mint agent a none": None})
    opened(svc, credentials=DECLARED)
    with pytest.raises(Error, match=r"Plugin 'p': Could not mint credential 'tok': the vault is sealed"):
        svc.driver.mint(RUN)


def test_a_first_mint_that_fails_stops_with_all_its_minter_wrote_to_its_stderr(svc):
    """TOK-11: the failure holds everything the mint job wrote to its standard error, its first line
    (the job's answer, SVC-46) first."""
    svc.answers({"mint plugin p tok": {"fail": "the vault is sealed\nunseal it with vault operator unseal"},
                 "mint agent a none": None})
    opened(svc, credentials=DECLARED)
    with pytest.raises(Error) as e:
        svc.driver.mint(RUN)
    assert e.value.message == ("Plugin 'p': Could not mint credential 'tok':\n"
                               "the vault is sealed\nunseal it with vault operator unseal")
    assert e.value.kind == "failed"


def test_a_refresh_mints_those_due_and_keeps_a_failed_ones_file(svc, capsys):
    svc.answers({"mint plugin p tok": "t-1", "mint agent a none": None})
    said = opened(svc, credentials=DECLARED)
    svc.driver.mint(RUN)
    run = svc.service.runs[RUN]
    first_due = run.state["due"]["tok"]
    svc.answers({"mint plugin p tok": "t-2", "mint agent a none": None})
    svc.service.refresh_due(run, first_due - 1)
    assert (Path(said["credentials"]) / "tok").read_text() == "t-1"
    svc.service.refresh_due(run, first_due)
    assert (Path(said["credentials"]) / "tok").read_text() == "t-2" and run.state["due"]["tok"] == first_due + 120
    svc.answers({"mint plugin p tok": {"fail": "no"}, "mint agent a none": None})
    svc.service.refresh_due(run, first_due + 120)
    assert (Path(said["credentials"]) / "tok").read_text() == "t-2" and run.state["due"]["tok"] == first_due + 120
    assert not list(Path(said["credentials"]).parent.glob("*.log"))  # no refresh log (TOK-17)


def logged(capsys, level: str) -> list[str]:
    """The service's diagnostic lines at `level` since the last look (LOG-10: no journal here)."""
    return [line.split(" credentials: ", 1)[1] for line in capsys.readouterr().err.splitlines()
            if f" {level} credentials: " in line]


def test_a_mint_and_a_refresh_are_each_one_info_line_naming_the_run_the_credential_and_its_next_refresh(svc, capsys):
    """LOG-22, TOK-74: when it is minted again, never as an expiry (the service does not know it);
    SEC-86: no token's value in them."""
    svc.answers({"mint plugin p tok": "t-SECRET-1", "mint agent a none": None})
    opened(svc, credentials=DECLARED)
    capsys.readouterr()
    svc.driver.mint(RUN)
    run = svc.service.runs[RUN]
    [minted] = [line for line in logged(capsys, "INFO") if "tok" in line]
    assert RUN in minted and "next refresh at" in minted and "expire" not in minted and "SECRET" not in minted
    svc.answers({"mint plugin p tok": "t-SECRET-2", "mint agent a none": None})
    svc.service.refresh_due(run, run.state["due"]["tok"])
    [refreshed] = [line for line in logged(capsys, "INFO") if "tok" in line]
    assert RUN in refreshed and "refreshed" in refreshed and "next refresh at" in refreshed and "expire" not in refreshed
    assert "SECRET" not in refreshed


def test_a_failing_refresh_warns_once_a_reason_retries_at_debug_and_says_its_recovery(svc, capsys, monkeypatch):
    """TOK-74, LOG-34..LOG-37: a warning naming the run and that it retries in a minute; the same
    failure again at debug alone; another reason warned again; its recovery one info line in seconds."""
    monkeypatch.setenv("CLAUDE_SANDBOX_LOG", "debug")
    svc.answers({"mint plugin p tok": "t-1", "mint agent a none": None})
    opened(svc, credentials=DECLARED)
    svc.driver.mint(RUN)
    run = svc.service.runs[RUN]
    due = run.state["due"]["tok"]
    capsys.readouterr()
    svc.answers({"mint plugin p tok": {"fail": "the vault is sealed"}, "mint agent a none": None})
    svc.service.refresh_due(run, due)
    [warned] = logged(capsys, "WARNING")
    assert RUN in warned and "tok" in warned and "the vault is sealed" in warned and "retries in a minute" in warned
    svc.service.refresh_due(run, due + 60)
    assert logged(capsys, "WARNING") == []
    svc.service.refresh_due(run, due + 120)
    err = capsys.readouterr().err
    assert " WARNING " not in err and " DEBUG credentials: " in err and "the vault is sealed" in err
    svc.answers({"mint plugin p tok": {"fail": "the vault is gone"}, "mint agent a none": None})
    svc.service.refresh_due(run, due + 180)
    [again] = logged(capsys, "WARNING")
    assert "the vault is gone" in again
    svc.answers({"mint plugin p tok": "t-2", "mint agent a none": None})
    svc.service.refresh_due(run, due + 240)
    [back] = [line for line in logged(capsys, "INFO") if "tok" in line]
    assert RUN in back and "failing for" in back and " s" in back


def test_a_run_closing_and_a_refresher_take_turns_with_the_failure_records(svc):
    """A run's close drops its refreshes' failure records while another run's refresher may add one
    (a dict changing size under the close's look raised RuntimeError): both wait for one lock."""
    svc.answers({"mint plugin p tok": "t-1", "mint agent a none": None})
    opened(svc, credentials=DECLARED)
    svc.driver.mint(RUN)
    run = svc.service.runs[RUN]
    svc.service.failing[(RUN, "tok")] = object()
    with svc.service.failing_lock:
        closing = threading.Thread(target=svc.service.closing, args=(run,))
        refreshing = threading.Thread(target=svc.service.refresh_due, args=(run, run.state["due"]["tok"]))
        closing.start()
        refreshing.start()
        closing.join(0.3)
        refreshing.join(0.3)
        assert closing.is_alive() and refreshing.is_alive(), "neither waits for the failure records' lock"
        assert (RUN, "tok") in svc.service.failing
    closing.join(5)
    refreshing.join(5)
    assert not closing.is_alive() and not refreshing.is_alive()


# --- tokens (CRED-11, CRED-12, CRED-15) -------------------------------------------------------------------

PROVIDERS = [{"plugin": "a", "type": "x", "answers": ["repo"], "gives": True},
             {"plugin": "b", "type": "x", "answers": ["repo", "all"], "gives": False}]


def test_a_runs_token_is_the_first_provider_that_answers_each_a_job(svc):
    svc.answers({"provide a x repo": None, "provide b x repo": {"warn": "careful", "value": {"token": "b-1"}},
                 "provide b x all": {"token": "b-all", "reuse": 600}, "gives a x": False})
    opened(svc, providers=PROVIDERS)
    p = svc.as_(f"plugin:c@{RUN}")
    assert p.answer("x") == {"token": "b-1", "why": None, "said": "careful\n"}
    assert p.token("x", "all") == "b-all" and p.token("x", "all") == "b-all"
    assert p.answer("y") == {"token": None, "why": "no plugin enabled for the run provides y tokens", "said": ""}
    assert p.has_token("x") and not p.has_token("y")
    asked = [e["argv"] for e in svc.log()]
    assert asked.count(["provide", "b", "x", "all"]) == 1  # CRED-12: reused
    assert [e["tokens"] for e in svc.log() if e["argv"][:2] == ["provide", "b"]][0] == {f"plugin:b@{RUN}": token(svc.home, f"plugin:b@{RUN}")}


def test_a_failing_providers_token_error_holds_all_it_wrote_to_its_stderr(svc):
    """TOK-11, PLG-36: a provider that fails: its reason the first line, its message all of it, so a
    mint that asked for the token can stop the run with all of it."""
    svc.answers({"provide a x repo": {"fail": "mint-gh-token: HTTP 401\ncheck the App ID"}})
    opened(svc, providers=PROVIDERS)
    with pytest.raises(TokenError) as e:
        svc.as_(f"plugin:c@{RUN}").token("x")
    assert e.value.reason == "mint-gh-token: HTTP 401"
    assert str(e.value) == "mint-gh-token: HTTP 401\ncheck the App ID"


def test_a_polling_jobs_token_is_its_projects_from_its_catalog_reused_apart_from_a_runs(svc):
    svc.answers({"catalog proj": {"ok": {"providers": PROVIDERS}}, "view-provide proj a x repo": {"token": "v-1", "reuse": 2400},
                 "provide a x repo": {"token": "r-1", "reuse": 2400}})
    opened(svc, providers=PROVIDERS)
    view = svc.as_("plugin:c")
    assert view.token("x", project="proj") == "v-1"
    assert svc.as_(f"plugin:c@{RUN}").token("x") == "r-1"  # CRED-15: never the view's
    assert view.token("x", project="proj") == "v-1"
    assert [e["argv"][0] for e in svc.log()] == ["catalog", "view-provide", "provide", "catalog"]  # reused: its catalog alone
    catalog, provide = svc.log()[:2]
    assert catalog["tokens"] == {} and provide["tokens"] == {"plugin:a": token(svc.home, "plugin:a")}
    assert "env" not in catalog and "env" not in provide  # SVC-44: the user's executor's own
    with pytest.raises(Error, match="names its project") as e:
        view.token("x")
    assert e.value.kind == "bad_request"


def test_a_projects_reused_token_is_not_its_configuration_once_that_has_changed(svc):
    """CRED-12, CRED-15, USR-05: the project's configuration changed (a file it was read from, or its providers):
    the token reused for the one before is not this one's. One told to be another while its mint ran is no longer the one that was read."""
    def configured(version, token, providers=PROVIDERS):
        svc.answers({"catalog proj": {"ok": {"providers": providers, "files": {"/p.json": version}}},
                     "view-provide proj a x repo": {"token": token, "reuse": 2400}})
    view = svc.as_("plugin:c")
    svc.executor.executor.files.versions["/p.json"] = [1]
    configured([1], "v-1")
    assert view.token("x", project="proj") == "v-1"
    configured([1], "v-2")
    assert view.token("x", project="proj") == "v-1"
    configured([1], "v-2", providers=[])
    assert view.token("x", project="proj") is None
    configured([2], "v-2")
    svc.executor.executor.files.changed("/p.json", [2])
    until(lambda: not svc.service.files.fresh(["/p.json"], 0))
    assert view.token("x", project="proj") == "v-2"
    configured([2], "v-3")
    assert view.token("x", project="proj") == "v-2"


def test_USR_09_with_no_users_executor_a_projects_token_is_reused_on(svc, monkeypatch):
    """Its configuration cannot be asked for then: it is what it was, as far as the service was told."""
    monkeypatch.setattr(jobs, "CONNECT", 0.5)
    files = svc.executor.executor.files
    files.versions["/p.json"] = [1]
    svc.answers({"catalog proj": {"ok": {"providers": PROVIDERS, "files": {"/p.json": [1]}}}, "view-provide proj a x repo": {"token": "v-1", "reuse": 2400}})
    view = svc.as_("plugin:c")
    assert view.token("x", project="proj") == "v-1"
    svc.executor.close()
    until(lambda: "executor" not in svc.service.jobs.executors)
    assert view.token("x", project="proj") == "v-1"
    with pytest.raises(TokenError, match="is not connected"):  # a project it knows nothing of
        view.token("x", project="another")


def test_USR_09_a_users_executor_that_goes_as_it_is_asked_is_none(svc, monkeypatch):
    """Regression: one connected as the service looked, and gone by its job, failed the request, though the token there was could be reused."""
    monkeypatch.setattr(jobs, "CONNECT", 0.5)
    svc.executor.executor.files.versions["/p.json"] = [1]
    svc.answers({"catalog proj": {"ok": {"providers": PROVIDERS, "files": {"/p.json": [1]}}}, "view-provide proj a x repo": {"token": "v-1", "reuse": 2400}})
    view, run = svc.as_("plugin:c"), svc.service.jobs.run
    assert view.token("x", project="proj") == "v-1"

    def goes(*args, **more):
        svc.executor.close()
        until(lambda: "executor" not in svc.service.jobs.executors)
        return run(*args, **more)
    monkeypatch.setattr(svc.service.jobs, "run", goes)
    assert view.token("x", project="proj") == "v-1"


def test_a_reused_token_is_kept_in_memory_alone(svc):
    svc.answers({"catalog proj": {"ok": {"providers": PROVIDERS}}, "view-provide proj a x repo": {"token": "secret-v", "reuse": 2400}})
    svc.as_("plugin:c").token("x", project="proj")
    assert not [p for p in svc.home.rglob("*") if p.is_file() and b"secret-v" in p.read_bytes()]


# --- the declarations' bounds (CRED-07) --------------------------------------------------------------------

@pytest.mark.parametrize("name, interval, timeout, wrong", [
    ("ok", 60, 30, None), ("ok", 86400, 120, None), ("ok", 60.0, 1, None),
    ("ok", 59, 30, "interval"), ("ok", 86401, 30, "interval"), ("ok", 60.5, 30, "interval"), ("ok", "60", 30, "interval"),
    ("ok", True, 30, "interval"), ("ok", 60, 0, "timeout"), ("ok", 60, 121, "timeout"), (".x", 60, 30, "name"),
    ("a/b", 60, 30, "name")])
def test_a_timed_credentials_declaration_is_held_to_its_bounds(name, interval, timeout, wrong):
    said = wrong_declaration(name, interval, timeout)
    assert (said is None) if wrong is None else (wrong in said)
