"""Acceptance tests of the host's certificates in a run's plan (REQUIREMENTS.md: USR-03; STK-37): what ./install.sh handed over, which the stack's executor alone has (entered.py says where), is in the plan of a run one of whose
enabled plugins asks for it by its manifest's `hostCertificates`, and in no other's."""
import json

PLUGIN = '''
import json, os

def register(api):
    api.on_start(start)

def start(run):
    folder = run.env.get("SANDBOX_HOST_CERTIFICATES")
    held = {os.path.relpath(os.path.join(at, f), folder): open(os.path.join(at, f), "rb").read().hex() for at, _, files in os.walk(folder) for f in files} if folder else None
    with open(run.env["LOG"], "a") as f:
        f.write(json.dumps({"folder": folder, "held": held}) + "\\n")
'''
FILES = {"ours.crt": b"-----BEGIN CERTIFICATE-----\nMIIours\n-----END CERTIFICATE-----\n", "deeper/der.crt": b"\x30\x82\x01\x00\xff\xfe"}


def handed_over(cred, tmp_path):
    folder = tmp_path / "certificates"
    for name, data in FILES.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
    cred.service.restart(CLAUDE_SANDBOX_CERTIFICATES=str(folder))
    cred.sb.env["CLAUDE_SANDBOX_CERTIFICATES"] = str(folder)  # `cred` starts the run as a process of its own, which works its plan out itself
    for name, asks in (("asks", True), ("does-not", False)):
        cred.copy.plugin(name, {"priority": 50, "scope": "project", **({"hostCertificates": True} if asks else {})}, PLUGIN)
    return folder


def test_USR_03_STK_37_a_run_whose_plugin_asks_for_the_hosts_certificates_has_them_in_its_plan(cred, tmp_path):
    """USR-03, STK-37: each file that was handed over, a DER one byte for byte, at its path below the host's directory, in a directory of the plan's that SANDBOX_HOST_CERTIFICATES names: not the executor's own."""
    folder = handed_over(cred, tmp_path)
    [seen] = cred.ok(cred("asks")).log
    assert seen["held"] == {name: data.hex() for name, data in FILES.items()}, f"USR-03: the run's plugin finds {seen}"
    assert seen["folder"] != str(folder), "USR-03: the run is handed the stack's executor's own directory"


def test_USR_03_a_run_whose_plugins_do_not_ask_has_none_of_the_hosts_certificates(cred, tmp_path):
    """USR-03: no plugin that is enabled asks for them (another of the checkout's does): nothing names them in the run's environment."""
    handed_over(cred, tmp_path)
    [seen] = cred.ok(cred("does-not")).log
    assert seen == {"folder": None, "held": None}, f"USR-03: {json.dumps(seen)[:500]}"
