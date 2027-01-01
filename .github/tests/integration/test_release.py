"""What .github/release.py finds in a repository's history (.github/spec/REQUIREMENTS.md, "Tests in CI": CI-62): the host's part of two commits, with real git and each commit's own archive.py, in a small repository."""
import os
import subprocess
import sys

import pytest

from support.harness import REPO

ASK = """if True:
    import sys
    sys.path.insert(0, ".github")
    import release
    print(*sorted(line.partition("\\t")[2] for line in release.hosts_part(sys.argv[1]) ^ release.hosts_part("HEAD")))
"""


@pytest.fixture
def repository(tmp_path):
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GITHUB_REPOSITORY": "o/r", "GITHUB_REPOSITORY_OWNER": "o", "GITHUB_SHA": "0" * 40, "GITHUB_REF_NAME": "main"}

    class Repository:
        root = tmp_path / "r"

        def run(self, *command):
            return subprocess.run(command, cwd=self.root, env=env, check=True, capture_output=True, text=True).stdout.strip()

        def commit(self, **files):
            """These files with this content, None: deleted; `/` is `__` in a name."""
            for name, text in files.items():
                file = self.root / name.replace("__", "/").replace("_sh", ".sh").replace("_json", ".json").replace("_md", ".md")
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(text) if text is not None else file.unlink()
            self.run("git", "add", "-A")
            self.run("git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x")

        def differs(self, since):
            return self.run(sys.executable, "-I", "-c", ASK, since).split()
    its = Repository()
    its.root.mkdir()
    its.run("git", "init", "-q", "-b", "main")
    for folder in (".github", "src"):  # release.py, images.py and the core that they import
        subprocess.run(["cp", "-r", REPO / folder, its.root], check=True)
    its.commit(**{"install-host_sh": "#!/bin/sh\n", "plugins__a__plugin_json": "{}", "drivers__a__driver_json": "{}"})
    its.run("git", "tag", "1.0.0")
    return its


def test_a_host_part_differs_by_a_files_content_its_mode_and_its_being_there(repository):
    """CI-62: a manifest that was deleted is in no list of today's files, so both commits' lists count; a file of no archive counts for nothing; nothing is left in the repository of the look."""
    assert repository.differs("1.0.0") == []
    repository.commit(README_md="x", web__a="x")
    assert repository.differs("1.0.0") == []
    repository.commit(plugins__a__plugin_json=None)
    assert repository.differs("1.0.0") == ["plugins/a/plugin.json"]
    (repository.root / "install-host.sh").chmod(0o755)
    repository.commit(drivers__a__driver_json='{"a": 1}')
    assert sorted(set(repository.differs("1.0.0"))) == ["drivers/a/driver.json", "install-host.sh", "plugins/a/plugin.json"]
    assert len(repository.run("git", "worktree", "list").splitlines()) == 1 and not repository.run("git", "status", "--porcelain")
