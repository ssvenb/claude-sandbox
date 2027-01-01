"""DATA-09 for gcp-vm (REQUIREMENTS.md › Services › The plugin data service): the run's VM chip (VM-72)
is kept as the run's entry `items` of gcp-vm in the plugin data service (scope run; JSON text, the
list of the run's items, each with its run_id), and its source `vms` reads it back from there: no
items.json of gcp-vm's own. Through the run's host stage (conftest.py's `gcp`), `gcp up` and `gcp down`
in the sandbox, the project's view (support.plugins' `viewed`) and gcp-vm's entries as its polling
job reaches them (DATA-05)."""
import json

from acceptance.services import data_daemon, data_folder, manifest, run_entries


def items(sb) -> list:
    """gcp-vm's entries `items` of every run, the items they list."""
    return [i for (_, key), text in run_entries(sb.home, "gcp-vm").items() if key == "items" for i in json.loads(text)]


def test_DATA_09_the_vms_chip_is_the_runs_entry_items_in_the_plugin_data_service_not_an_items_json(gcp, sb, viewed):
    """DATA-09: while the broker has the run's VM, its chip is in the run's entry `items` and the
    source shows it; once `gcp down` deleted the VM, both are without it; no items.json anywhere."""
    daemon = data_daemon(sb.home, sb._env({})) if manifest(data_folder()) is not None else None
    try:
        gcp.start()
        sb.config({"plugins": {"gcp-vm": {"enabled": True}}})
        done = gcp.vm("up")
        assert done.returncode == 0, done.stderr
        [chip] = viewed(**gcp.settings())["live"]
        assert chip["run_id"] == "abc123", chip
        own = sorted(str(p) for p in sb.home.rglob("items.json*"))
        assert own == [], f"DATA-09: gcp-vm writes an items file of its own: {own}"
        assert items(sb) == [chip], "DATA-09: the run's entry `items` is not what the source shows"
        assert [run for (run, key) in run_entries(sb.home, "gcp-vm") if key == "items"][0].startswith("abc123-")
        assert gcp.vm("down").returncode == 0
        assert viewed(**gcp.settings())["live"] == []
        assert items(sb) == [], "DATA-09: the chip is still kept once the VM is gone"
        assert not list(sb.home.rglob("items.json*")), "DATA-09: gcp-vm wrote an items file of its own"
    finally:
        if daemon is not None:
            daemon.stop()
