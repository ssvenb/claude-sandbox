"""The plugin in the real image, booted (tests/support/image.py): tests/e2e/test_plugins.py runs these with the image's own."""
from support.image import ROLE_BRIEFING, boot

TOOLS = ["/usr/bin/gh"]  # on the agent's PATH, or there


def test_github_logs_gh_in_with_the_runs_token(image):
    """GH-04, GH-06, GH-07, GH-09: what the host minted (the token interface's, here the fixture's)."""
    probe = ("cat /tmp/gh.log; git config --global --get-all credential.https://github.com.helper; "
             "git config --global --get-all credential.https://github.com/e2e/repo.git.helper")
    b = boot(image, "github", probe, REPO_URL="https://github.com/e2e/repo", ROLE_BRIEFING=ROLE_BRIEFING)
    assert b.out.splitlines() == ["auth login --hostname github.com --with-token | ghs_e2e",
                                  "auth setup-git --hostname github.com",
                                  "", "!GH_TOKEN=$(cat /run/credentials/github-token-all) /usr/bin/gh auth git-credential",
                                  "", "!/usr/bin/gh auth git-credential"]
    assert b.briefing.startswith(ROLE_BRIEFING)  # the plugins' briefings follow the role's
    assert "which it may use with these permissions and no others: " in b.briefing and "github-token-all" in b.briefing


def test_github_without_a_token_logs_nothing_in(image):
    """GH-11."""
    b = boot(image, "github", "cat /tmp/gh.log 2>/dev/null; echo done", before="rm /run/credentials/github-token",
             REPO_URL="https://github.com/e2e/repo", ROLE_BRIEFING=ROLE_BRIEFING)
    assert b.out.splitlines() == ["done"] and "## GitHub" not in b.briefing
