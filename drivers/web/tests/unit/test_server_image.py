"""The recipe of the web server's image (drivers/web/server/Dockerfile), which the manifest names (CMP-14): what of its context gets into a layer, and that the pages find in it all they
import. How it is built: src/orchestration/host/stack.py."""
from pathlib import Path

from orchestration.host import stack
from support.harness import REPO

RECIPE = (REPO / "drivers/web/server/Dockerfile").read_text()


def test_STK_16_the_hosts_certificates_are_mounted_for_the_page_build_alone_and_in_no_layer():
    steps = [step for step in RECIPE.replace("\\\n", " ").splitlines() if "certificates" in step and not step.startswith("#")]
    assert len(steps) == 1 and steps[0].startswith("RUN ") and "--mount=type=bind,source=certificates," in steps[0] and "npm ci" in steps[0]
    assert not [step for step in RECIPE.splitlines() if step.split()[:1] in (["COPY"], ["ADD"]) and step.split()[-2] in (".", "./", "*")], "a step that copies the whole context"


def test_STK_34_the_pages_of_this_checkout_import_nothing_that_is_not_laid_out(tmp_path):
    stack.lay_out_pages(REPO, tmp_path, "claude-sandbox-web-server")
    assert {"Dockerfile", "nginx.conf", "page-policy.txt"} <= {f.name for f in tmp_path.iterdir()} and (tmp_path / "checkout/web/package.json").is_file()
    for part in (tmp_path / "checkout").glob("*/*/web/**/*.ts*"):
        for file in stack.IMPORTED.findall(part.read_text()):
            assert list((part.parent / file).parent.glob(f"{Path(file).name}*")), f"{part}: {file}"
