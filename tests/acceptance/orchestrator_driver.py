"""The orchestrator driver (drivers/orchestrator/main.py, ORC-76) with a test's stand-ins, run as a
process of its own by acceptance/delegation_service.py's OrchestratorDriver:

    orchestrator_driver.py STAND_INS     a JSON file: {"command": the argv of a session's run (what
                                         tests/stubs stand in for run.sh with), read again at each start
                                         of a session; null: run.sh's own; "set": {name: value} of the
                                         driver's module (how often it looks), where it has that name}

Everything else is the driver as its unit starts it: its main(), without arguments."""
import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def main(stand_ins: Path) -> int:
    sys.path[0] = str(REPO / "src")  # in place of this folder, whose services.py is no package `services`
    from interfaces.driver.host import runs
    own = runs.command

    def command():
        return json.loads(stand_ins.read_text()).get("command") or own()
    runs.command = command
    path = REPO / "drivers/orchestrator/main.py"
    spec = importlib.util.spec_from_file_location("orchestrator_main", path)
    driver = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = driver
    sys.path.insert(0, str(path.parent))
    spec.loader.exec_module(driver)
    for name, value in (json.loads(stand_ins.read_text()).get("set") or {}).items():
        if hasattr(driver, name):
            setattr(driver, name, value)
    return driver.main([])


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
