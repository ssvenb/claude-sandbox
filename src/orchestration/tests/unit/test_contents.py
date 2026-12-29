"""src/orchestration/host/contents.py: what an image holds of a checkout's code, worked out from the code, in small checkouts of the tests' own. What it makes of this one: tests/unit/test_images.py."""
import json

import pytest

from orchestration.host import contents


@pytest.fixture
def holds(tmp_path, monkeypatch):
    """`holds(files, **its)`: what an image described so has of a checkout of these files, {path: its text}."""
    def of(files, **its):
        for file, text in {".dockerignore": "**/tests/\n**/.env*\n", **files}.items():
            (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / file).write_text(text)
        monkeypatch.setattr(contents, "described", lambda: {"i": {"starts": ["src/a/host/main.py"], **its}})
        return set(contents.files(tmp_path, "i"))
    return of


def test_STK_38_what_a_program_imports_is_there_from_there_on_wherever_a_file_says_so_and_nothing_else_is(holds):
    assert holds({"src/a/__init__.py": "", "src/a/host/__init__.py": "", "src/a/host/main.py": "import os\nfrom a.host import one\ndef f():\n    from b.host.two import x\n", "src/a/host/one.py": "from . import three\nfrom ..host.four import y\n",
                  "src/a/host/three.py": "", "src/a/host/four.py": "", "src/a/host/five.py": "", "src/b/host/two.py": "", "src/b/__init__.py": "", "src/a/tests/one.py": ""}) \
        == {"src/a/__init__.py", "src/a/host/__init__.py", "src/b/__init__.py", *(f"src/a/host/{n}.py" for n in ("main", "one", "three", "four")), "src/b/host/two.py"}


def test_STK_38_what_a_file_does_as_a_program_alone_counts_for_a_program_alone(holds):
    files = {"src/a/host/main.py": "import a.host.lib\nif __name__ == '__main__':\n    import a.host.of_main\n", "src/a/host/lib.py": "if __name__ == '__main__' and True:\n    import a.host.of_lib\n", "src/a/host/of_main.py": "", "src/a/host/of_lib.py": ""}
    assert holds(files) == {f"src/a/host/{n}.py" for n in ("main", "lib", "of_main")}
    assert "src/a/host/of_lib.py" in holds(files, starts=["src/a/host/*.py"])


def test_STK_38_data_goes_with_the_code_that_has_its_name_and_not_with_a_docstring_nor_from_a_container_side(holds):
    said = holds({"src/a/host/main.py": '"""no.json"""\nX = "kernel.json"\nY = "s/more.txt"\nZ = "main.sh"\n', "src/a/host/kernel.json": "", "src/a/host/no.json": "", "src/b/s/more.txt": "", "src/b/container/main.sh": "", "drivers/d/kernel.json": ""})
    assert said == {"src/a/host/main.py", "src/a/host/kernel.json", "src/b/s/more.txt"}


def test_STK_38_a_drivers_programs_are_those_of_its_containers_without_an_image_of_its_own(holds):
    manifest = json.dumps({"containers": {"d": {"command": ["main.py", "--x"]}, "server": {"image": "its-own", "command": ["other.py"]}}})
    said = holds({"src/a/host/main.py": "", "drivers/d/driver.json": manifest, "drivers/d/main.py": "import api.app\n", "drivers/d/api/app.py": "from domain import x\n", "drivers/d/domain/x.py": "", "drivers/d/other.py": "",
                  "drivers/e/driver.json": "{}", "drivers/e/main.py": ""}, drivers=True)
    assert said == {"src/a/host/main.py", *(f"drivers/d/{n}.py" for n in ("main", "api/app", "domain/x"))}


def test_STK_38_what_is_held_whole_brings_what_its_code_imports_unless_it_is_data(holds):
    files = {"src/a/host/main.py": "", "src/b/host/x.py": "", "plugins/p/plugin.py": "import b.host.x\n", "plugins/p/plugin.json": "{}", "plugins/p/.env": "SECRET", "Dockerfile": "FROM x\nCOPY plugins /p\nCOPY src/c/container \\\n  /c\n", "src/c/container/c.sh": "", "src/c/host/c.py": ""}
    assert holds(files, holds=["plugins/**"]) == {"src/a/host/main.py", "src/b/host/x.py", "plugins/p/plugin.py", "plugins/p/plugin.json"}
    assert holds(files, holds=["plugins/*/plugin.json"]) == {"src/a/host/main.py", "plugins/p/plugin.json"}
    assert holds(files, builds="Dockerfile") == {"src/a/host/main.py", "Dockerfile", ".dockerignore", "plugins/p/plugin.py", "plugins/p/plugin.json", "src/c/container/c.sh"}


def test_STK_38_a_manifest_that_is_held_brings_the_files_its_settings_take_keys_from(holds):
    manifest = json.dumps({"settings": [{"key": "t", "items": {"fields": [{"key": "p", "keysFrom": ["app/names.json", "names"]}]}}, {"key": "u", "keysFrom": ["gone.json", "names"]}, {"key": "v", "keysFrom": ["../q/of-another.json", "names"]}]})
    files = {"src/a/host/main.py": "", "plugins/p/plugin.json": manifest, "plugins/p/app/names.json": "{}", "plugins/p/app/other.json": "{}", "plugins/q/of-another.json": "{}"}
    assert holds(files, holds=["plugins/*/plugin.json"]) == {"src/a/host/main.py", "plugins/p/plugin.json", "plugins/p/app/names.json"}


def test_a_module_by_its_bare_name_is_found_in_the_folder_that_is_declared(holds):
    files = {"src/a/host/main.py": "import flat\n", "src/x/flat.py": ""}
    assert holds(files) == {"src/a/host/main.py"} and holds(files, paths=["src/x"]) == {"src/a/host/main.py", "src/x/flat.py"}
