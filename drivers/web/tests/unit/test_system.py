"""drivers/web/domain/system.py: the commit the server runs (WEB-335)."""
import subprocess

from domain import system


def test_WEB_335_the_commit_is_the_one_beside_the_code_as_the_host_image_has_it(tmp_path):
    (tmp_path / "code.commit").write_text("0123456789abcdef0123456789abcdef01234567\n")
    assert system.commit(tmp_path / "code") == "0123456789ab"


def test_WEB_335_the_commit_of_a_checkout_is_its_head(tmp_path):
    root = tmp_path / "code"
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "one"], check=True)
    head = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout
    assert system.commit(root) == head[:12]


def test_WEB_335_where_nothing_says_the_commit_it_is_unknown(tmp_path, monkeypatch):
    assert system.commit(tmp_path / "none") == "unknown"
    monkeypatch.setenv("PATH", str(tmp_path))  # no git
    assert system.commit(tmp_path / "none") == "unknown"
