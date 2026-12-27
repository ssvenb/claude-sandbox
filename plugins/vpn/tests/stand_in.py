"""What the unit tests of the vpn plugin share: its run and the user's authentications, stood in for."""
import json


def auth_file(sb, entries: dict, mode: int = 0o600) -> str:
    path = sb.tmp / "auth.json"
    path.write_text(json.dumps(entries))
    path.chmod(mode)
    sb.env["SANDBOX_SETTINGS_DIR"] = str(sb.tmp)
    return str(path)


class Died(Exception):
    pass


class Run:
    """A stand-in for the run's context, start()'s: what it is handed (spec), the credentials it puts
    with the credentials service (credentials: {name: data}), the exit hooks it registers (exits),
    its refusal (Died)."""
    tun = True  # whether the runtime's host has a tun device

    def __init__(self, env, config):
        self.env, self._config, self.spec, self.exits, self.credentials = env, config, [], [], {}

    def config(self, filter=".", default=None):
        value = self._config.get(filter.lstrip("."))
        return default if value is None else value

    def die(self, message):
        raise Died(message)

    def runtime(self, op):
        assert op == "runtime.info"
        return {"tun": self.tun}

    def pass_feature(self, name):
        self.spec.append(f"feature:{name}")

    def pass_value(self, name, value):
        self.spec.append(f"env:{name}={value}")

    def on_exit(self, fn):
        self.exits.append(fn)

    def put_credential(self, name, data):
        self.spec.append(f"credential:{name}")
        self.credentials[name] = data
