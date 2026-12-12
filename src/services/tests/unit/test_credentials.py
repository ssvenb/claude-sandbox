"""src/services/credentials/host/credentials.sh: short-lived credentials, registered by a plugin's
or an agent's host stage, minted once every host stage is done, refreshed for the life of the run
and mounted read-only at /run/credentials."""
import builtins
import os
import subprocess
import time

import pytest

# Sourced as the plugin and agent interfaces source it (a second sourcing changes nothing).
CREDS = ". src/services/credentials/host/credentials.sh\n"


@pytest.mark.parametrize("args, message", [
    ("Bad_Name 60 mint", "must be lowercase letters"),
    (".hidden 60 mint", "must be lowercase letters"),
    ("tok 59 mint", "at least 60 seconds"),
    ("tok soon mint", "at least 60 seconds"),
    ("tok 60 not_a_function", "is not a shell function"),
])
def test_register_credential_validates(sb, args, message):
    sb.bash(CREDS + f"mint() {{ echo t; }}\nspec_owner demo \"Plugin 'demo'\"\nregister_credential {args}").dies("demo: credential")
    sb.bash(CREDS + f"mint() {{ echo t; }}\nregister_credential {args}").dies(message)


def test_minting_replaces_the_file_and_a_failure_keeps_the_old_one(sb):
    d = sb.tmp / "creds"
    d.mkdir()
    run = sb.bash(CREDS + f'CREDENTIALS_DIR="{d}"\n'
                  'good() { echo fresh; }\nbad() { echo partial; return 1; }\nempty() { :; }\n'
                  'credential_mint tok good\n'
                  'credential_mint tok bad && echo "bad succeeded"\n'
                  'credential_mint tok empty && echo "empty succeeded"\n'
                  'cat "$CREDENTIALS_DIR/tok"; ls -A "$CREDENTIALS_DIR"').ok()
    assert run.out == "fresh\ntok\n"


def test_no_credentials_means_no_mount(sb):
    assert sb.bash(CREDS + "credentials_start").ok().spec == []


def test_credentials_are_minted_and_mounted_read_only(sb):
    run = sb.bash(CREDS + 'mint() { echo "token-1"; }\nregister_credential tok 3600 mint\ncredentials_start\n'
                  'stat -c "%a" "$CREDENTIALS_ROOT" "$CREDENTIALS_DIR" "$CREDENTIALS_DIR/tok"\n'
                  'echo "root=$CREDENTIALS_ROOT"').ok()
    root = run.out.split("root=")[1].strip()
    [mount] = run.mounts
    assert mount == f"{root}/credentials:/run/credentials:ro"
    assert "700\n755\n644\n" in run.out
    assert "🔑 Credentials: tok" in run.out
    assert not os.path.exists(root), "the credentials dir outlived run.sh"


def test_a_credential_that_cannot_be_minted_fails_the_run(sb):
    sb.bash(CREDS + 'mint() { echo "no key here" >&2; return 1; }\nregister_credential tok 60 mint\n'
            'credentials_start').dies("Could not mint credential 'tok':\nno key here")


def test_what_a_successful_mint_says_is_shown_at_startup(sb):
    """#166: mint.py's warning that the App lacks permissions must reach the user, not only the log."""
    run = sb.bash(CREDS + 'mint() { echo "lacks checks: read" >&2; echo t; }\nquiet() { echo t; }\n'
                  'register_credential tok 60 mint\nregister_credential other 60 quiet\ncredentials_start').ok()
    assert run.err.count("⚠️  lacks checks: read") == 1


def test_refresher_follows_the_wall_clock(sb):
    """sleep is stubbed to return at once and the clock to jump 61s per reading — a run that keeps
    getting suspended — so each round of the refresher finds the credential due."""
    clock = sb.tmp / "clock"
    clock.write_text(str(int(time.time())))
    sb.stub("sleep", "/bin/sleep 0.05\n")
    sb.stub("date", f'if [ "$1" = +%s ]; then n=$(( $(cat {clock}) + 61 )); echo $n >{clock}; echo $n; '
                    'else exec /bin/date "$@"; fi\n')
    counter = sb.tmp / "count"
    counter.write_text("0")
    run = sb.bash(CREDS + f'mint() {{ n=$(( $(cat {counter}) + 1 )); echo $n >{counter}; '
                  '[ "$n" -ne 3 ] || return 1; [ "$n" -le 5 ] || n=5; echo "token-$n"; }\n'
                  'register_credential tok 60 mint\ncredentials_start\n'
                  'for _ in $(seq 100); do [ "$(cat "$CREDENTIALS_DIR/tok")" = token-5 ] && break; /bin/sleep 0.05; done\n'
                  'cat "$CREDENTIALS_DIR/tok"; cat "$CREDENTIALS_LOG"').ok()
    lines = run.out.splitlines()
    assert "token-5" in lines
    log = "\n".join(lines)
    assert "refreshed tok" in log
    assert "could not refresh tok; retrying in a minute" in log



def _gone(pid):
    """Whether a process is gone, or a zombie no one reaped. Reaped before the open: no such file;
    after it, before the read: ESRCH (#338)."""
    try:
        with open(f"/proc/{pid}/status") as f:
            return "\nState:\tZ" in f.read()
    except (FileNotFoundError, ProcessLookupError):
        return True


def test_a_process_reaped_between_gone_opening_its_status_and_reading_it_is_gone(monkeypatch):
    """#338: /proc/PID/status opened while the process lives and read once it is reaped fails with
    ESRCH (ProcessLookupError), not FileNotFoundError: that, too, is a process gone."""
    child = subprocess.Popen(["/bin/sleep", "60"])
    try:
        assert not _gone(child.pid)

        def opened_then_reaped(path, *args, **kwargs):
            f = builtins.open(path, *args, **kwargs)
            child.kill()
            child.wait()
            return f
        monkeypatch.setitem(globals(), "open", opened_then_reaped)
        assert _gone(child.pid)
    finally:
        child.kill()
        child.wait()


def test_the_refresher_stops_with_the_stages_shell_even_if_it_was_killed(sb):
    """kill -9 leaves no exit hook to run: the refresher notices its shell is gone."""
    sb.stub("sleep", "/bin/sleep 0.05\n")
    pid = sb.tmp / "pid"
    sb.bash(CREDS + f'mint() {{ echo t; }}\nregister_credential tok 60 mint\ncredentials_start\n'
            f'echo "$CREDENTIALS_PID" >{pid}\nkill -9 $$')
    refresher = int(pid.read_text().strip())
    for _ in range(100):
        if _gone(refresher):
            break
        time.sleep(0.05)
    else:
        raise AssertionError("the refresher outlived its shell")


def test_the_first_registration_has_them_minted_after_the_host_stages(sb):
    """No plugin starts the minting itself: registering is all there is to it."""
    run = sb.bash(CREDS + 'mint() { echo "t-${LATER:-early}"; }\necho "before: ${#STAGE_AFTER_HOST[@]}"\n'
                  'register_credential one 60 mint\nregister_credential two 60 mint\n'
                  'echo "after: ${STAGE_AFTER_HOST[*]}"\nLATER=late\nstage_run_after_host\ncat "$CREDENTIALS_DIR/one"').ok()
    assert run.out.splitlines()[:2] == ["before: 0", "after: credentials_start"]
    assert run.out.splitlines()[-1] == "t-late" and len(run.mounts) == 1
