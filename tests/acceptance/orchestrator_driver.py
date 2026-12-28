"""The driver that does what the delegation service is asked (ORC-76) with a test's stand-ins, run as a
process of its own by acceptance/delegation_service.py's OrchestratorDriver:

    orchestrator_driver.py PROGRAM STAND_INS     the driver's main.py; a JSON file: {"set": {name: value} of the driver's module (how often
                                         it looks), where it has that name}

Everything else is the driver as its unit starts it: its main(), without arguments. What a session's run is
stood in for with is none of the driver's: planning.py's runs_as."""
import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def main(path: Path, stand_ins: Path) -> int:
    sys.path[0] = str(REPO / "src")  # in place of this folder, whose services.py is no package `services`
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
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
