#!/usr/bin/python3 -I
"""The product in the form that is decided (research/compose-update/decisions.md), made in a copy of a commit's tree, never in the repository:

    decided.py TREE REGISTRY     REGISTRY: where the images of a release's archive are, `ghcr.io/ssvenb` in the product

What it changes, and by it what the product needs (each `old` has to be there once, so that nothing is passed over in silence):

    src/broker/compose.yml     root's files where they lie in /var/lib/claude-sandbox/<uid>, the volume's directories by subpath, no `never` for the images
    src/broker/stack.py        render: the images' names with registry and X.Y where a version is given (pull_policy always), bare ones for a clone (never); the web server last.
                               `write`, for install-host.sh: options.yml and .env by the options that are kept. up(): these two and Docker Compose. No staging, no digests, no loop
    src/broker/broker.py       the runs' image is that of the `jobs` container; no loop for a late address
    src/broker/sandbox_api.py  the home copies at state/homes (ASM-65)
    install-host.sh            /etc/claude-sandbox/{stack.yml,compose.yml}, no unit, `docker compose up -d` at its end; refuses where the stack's unit is still there
    install.sh's two programs  no digests handed over; a clone is told by the missing file `release`
    .github/archive.py         `release`, one line with the version, in place of images.json

/etc/claude-sandbox then has: stack.yml (install-host.sh's, by version), options.yml and .env (by install.sh's options), and compose.yml, which includes the two and is what the command names."""
import difflib
import re
import sys
from pathlib import Path

root, registry = Path(sys.argv[1]), sys.argv[2]
lines = {}


def change(file, *pairs):
    path = root / file
    text = path.read_text()
    was = text.splitlines()
    for old, new in pairs:
        assert text.count(old) == 1, (file, text.count(old), old[:120])
        text = text.replace(old, new)
    path.write_text(text)
    d = [x for x in difflib.unified_diff(was, text.splitlines(), n=0) if not x.startswith(("---", "+++", "@@"))]
    lines[file] = (sum(x[0] == "-" for x in d), sum(x[0] == "+" for x in d))


def cut(text, start, end):
    """`text` from `start` up to `end`, both once in it from there on."""
    a = text.index(start)
    return text[a:text.index(end, a)]


# --- the template ---
PLACES = {"sessions": "state/sessions", "runs": "state/runs", "volumes": "state/volumes", "homes": "state/homes", "mirrors": "workspaces", "data": "data",
          **{n: f"state/{n}" for n in ("agent", "credentials", "plugin-data", "credproxy", "delegation")}}
file = root / "src/broker/compose.yml"
text = file.read_text()


def place(m):
    its = f'{{type: volume, source: stack, target: "{m[2]}", volume: {{subpath: {PLACES[m[1]]}, nocopy: true}}}}'
    return its + (f'\n      - {{type: volume, source: stack, target: "{m[2]}/homes", volume: {{subpath: state/homes, nocopy: true}}}}' if m[1] == "agent" else "")


text, n = re.subn(r'\{type: bind, source: /run/claude-sandbox-stack/([a-z-]+), target: "([^"]+)", bind: \{create_host_path: false\}\}', place, text)
assert n == 11, n
text = re.sub(r"source: /run/claude-sandbox-stack/([a-z.]+)", r'source: "/var/lib/claude-sandbox/@UID@/\1"', text)
assert "/run/claude-sandbox-stack" not in text
text = text.replace("  pull_policy: never\n", "  pull_policy: @PULL@\n").replace("x-claude-sandbox-registry: ghcr.io/ssvenb", f"x-claude-sandbox-registry: {registry}")
text = re.sub(r"^x-claude-sandbox-version: \d+$", "x-claude-sandbox-version: 12", text, flags=re.M)
assert text.count("\nname: claude-sandbox\n") == 1
text = text.replace("\nname: claude-sandbox\n", '\nname: claude-sandbox\nvolumes:\n  stack: {name: "claude-sandbox-@UID@", external: true}\n')  # external: `down --volumes` leaves it. Not at the end, where render puts the drivers' networks
file.write_text(text)

# --- root's program ---
stack = (root / "src/broker/stack.py").read_text()
MOUNT = '''    def mount(self, config, user, services):
        """The directories of the stack's volume that these containers have, made where they are missing; and Compose's variables: the log level, and of each container a digest of the files of root's that it
        has mounted, which Compose does not notice (STK-06)."""
        gid, said, volume = int(config["services"][EXECUTOR]["user"].partition(":")[2]), {LOG: self.log_level(user)}, self.volume(user)
        os.close(make(volume, "state/agent/homes", user, gid))  # where the agent service's container has state/homes
        for service in services:
            are = {}
            for m in config["services"][service].get("volumes") or []:
                if m["type"] == "volume":
                    os.close(make(volume, m["volume"]["subpath"], user, gid))
                elif m["source"] != self.broker:
                    name = os.path.relpath(m["source"], os.path.join(self.kept, str(user)))
                    fd = self.kept_file(name, user)
                    are[name] = digest(fd) if stat.S_ISREG(os.fstat(fd).st_mode) else tree(self.kept_path(name, user))
                    os.close(fd)
            said[variable(service)] = hashlib.sha256(json.dumps(sorted(are.items())).encode()).hexdigest()
        return said

'''
UP = '''    def up(self, /, certificates=None, environment=None, without=None, flags=None, authorities=None, **of_drivers):
        """STK-06, STK-08: with options, by these from now on: kept, written beside the file, and Docker Compose. It fetches what is missing alone: a changed option is no update."""
        given = {"certificates": certificates, "environment": environment, "without": without, "flags": flags, "authorities": authorities, **of_drivers}
        with self.alone():
            _, config, user = self.read()
            if any(v is not None for v in given.values()):
                self.keep(config, user, self.checked(given, config, user))
            self.written(config, user)
            self.start()

    def written(self, config, user):
        """options.yml and .env beside the file: all that Docker Compose needs besides, whoever calls it."""
        options = self.its_options(user)
        self.keys(user)
        self.with_options(config, options, user)
        said = self.mount(config, user, [n for n in config["services"]])
        self.beside(".env", "".join(f"{k}={v}\\n" for k, v in said.items()))

    def write_out(self):
        """install-host.sh's: after a new file, by the options there are; whether there are any."""
        with self.alone():
            _, config, user = self.read()
            if self.options(user) is None:
                return False
            self.written(config, user)
            return True

    def beside(self, name, text):
        folder = os.open(os.path.dirname(self.file), os.O_RDONLY | os.O_DIRECTORY)
        try:
            self.write(folder, name, text.encode("utf-8", "surrogateescape"))
        finally:
            os.close(folder)

'''
START = '''    def start(self, *argv):
        try:
            self.run(["compose", "--file", os.path.join(os.path.dirname(self.file), "compose.yml"), "up", "--detach", "--no-build", "--pull", "missing", "--remove-orphans", *argv])
        except DockerFailed as e:
            raise self.without_image(e) from None

'''
RESTART = '''    def restart(self, container):
        """STK-08: that container made anew, and no other touched."""
        with self.alone():
            _, config, _ = self.read()
            if container not in config["services"]:
                raise Refused(f"the stack has no container {container!r} (it has: {', '.join(sorted(config['services']))})")
            self.start("--no-deps", "--force-recreate", container)

'''
gone = [cut(stack, "    def fetched(", "    def has_image("), cut(stack, "    def put(self, name, fd):", "    # what it does\n"), cut(stack, "    def missing(self, config", "    def restart(")]
change("src/broker/stack.py",
       (cut(stack, "    def mount(self", "    def kept_path("), MOUNT),
       (gone[0], ""), (cut(stack, "    def has_image(", "    @staticmethod\n    def without_image"), ""), (gone[1], ""), (gone[2], ""),
       (cut(stack, "    def up(self, /", "    def missing("), UP),
       (cut(stack, "    def restart(", "    def start("), RESTART),
       (cut(stack, "    def start(", "    def status("), START),
       ('FILE = "/etc/claude-sandbox/compose.yml"\nSTAGE = "/run/claude-sandbox-stack"', 'FILE = "/etc/claude-sandbox/stack.yml"\nSTAGE = "/etc/claude-sandbox"'),
       ("            os.fchmod(fd, 0o700)  # the service key is among what is mounted there\n", ""),
       ("os.makedirs(self.stage_dir, mode=0o700, exist_ok=True)", "os.makedirs(self.stage_dir, mode=0o755, exist_ok=True)"),
       ('''        file = os.path.join(self.stage_dir, "options.yml")
        with open(file, "w", encoding="utf-8") as f:  # JSON is YAML; Compose takes a `$` for a variable's, `!reset` has a container of the file before it be none, `!override` a list of it
            f.write("{''', '''        if True:  # JSON is YAML; Compose takes a `$` for a variable's, `!reset` has a container of the file before it be none, `!override` a list of it
            self.beside("options.yml", "{'''),
       ('for name, own in more.items()) + "}}")\n        return file\n', 'for name, own in more.items()) + "}}")\n'),
       ('if v.get("source") != f"{STAGE}/{TRUSTED}"]', 'if v.get("source") != f"{self.kept}/{user}/{TRUSTED}"]'),
       ('["--from-archive"] if options["images"] else []', '["--from-archive"] if "/" in services[EXECUTOR]["image"] else []'),
       ('or not {"images", "authorities"} <= set(options)', 'or "authorities" not in options'),
       ('ALWAYS = ("certificates", "environment", "without", "images", "authorities", "flags")', 'ALWAYS = ("certificates", "environment", "without", "authorities", "flags")'),
       (cut(stack, '        for image, digest in (given["images"] or {}).items():', '        if (bundle := given["authorities"])'), ""),
       ('f"{STAGE}/{HANDED}{what}"', 'f"{KEPT}/@UID@/{SIGN_IN}/{what}"'),
       # the images' names, by the version; the sign-in's, by its digest, is never to be asked for again
       ("def render(template, uid, gid, within, drivers=None):", "def render(template, uid, gid, within, drivers=None, version=\"\"):"),
       ('''    text, its = with_drivers("".join(lines), manifests(drivers))
''', '''    text, its = with_drivers("".join(lines), manifests(drivers))
    if version:  # X.Y.Z: the file names the tag X.Y, which CI moves to the newest bugfix
        text = re.sub(rf'image: "?({PROJECT}-[a-z-]+)"?$', lambda m: f"image: {REGISTRY.search(text)[1]}/{m[1]}:{version.rpartition('.')[0]}", text, flags=re.M)
'''),
       ('values = {**dict(zip(OURS, (str(int(uid)), str(int(gid)), ",".join(beside)))),', 'values = {**dict(zip(OURS, (str(int(uid)), str(int(gid)), ",".join(beside)))), "PULL": "always" if version else "never",'),
       ('            is_ = {"image": image, **({"environment"', '            is_ = {"image": image, **({"pull_policy": "missing"} if "@" in image else {}), **({"environment"'),
       # the web server last: once each other that this installation has is started. Here and not in the file, since Compose refuses a list with one that --skip leaves out (lab/051)
       ('            more[front] = {"networks": {at["network"] if "sign_in" in its else shown["network"]: {}}}\n',
        '            more[front] = {"networks": {at["network"] if "sign_in" in its else shown["network"]: {}},\n'
        '                           "depends_on": {n: {"condition": "service_started"} for n in services if n not in (front, at["container"], *more)} | {asks: {"condition": "service_started"}}}\n'),
       ("            self.systemctl(\"stop\")  # or it would bring them up again as Docker comes back\n", ""),
       ('''        if why := self.systemctl("start"):
            raise DockerFailed(why)
''', "        self.start()\n"),
       ('''        if argv == ["up"]:
            Stack().up()
''', '''        if argv == ["write"]:
            sys.exit(0 if Stack().write_out() else 3)
'''),
       ('''argv[:1] == ["render"] and len(argv) == 5:''', '''argv[:1] == ["render"] and len(argv) == 6:'''),
       ("render(f.read(), *argv[2:], drivers=", "render(f.read(), *argv[2:5], version=argv[5], drivers="),
       ("usage: stack.py up | render TEMPLATE UID GID RANGE |", "usage: stack.py write | render TEMPLATE UID GID RANGE VERSION |"),
       )
# --- the broker ---
change("src/broker/broker.py", ("        threading.Thread(target=broker.follow_stack, daemon=True).start()\n", ""),
       ("            return json.loads(self.run([*api.INSPECT_IMAGES, api.RUNS_IMAGE]))[0][\"Id\"]\n", "            return json.loads(self.run([\"inspect\", \"--type\", \"container\", f\"{api.PROJECT}-jobs-1\"]))[0][\"Image\"]\n"),
       ("            found = json.loads(self.run([*api.INSPECT_IMAGES, image]))[0]\n", "            found = json.loads(self.run([*api.INSPECT_IMAGES, (self.runs_image() or image) if image == api.RUNS_IMAGE else image]))[0]\n"))
change("src/broker/sandbox_api.py", ('KEPT = {".local/state/claude-sandbox": "state",', 'KEPT = {".local/state/claude-sandbox/agent/homes": "state/homes", ".local/state/claude-sandbox": "state",'),
       ('"images": (_option("images", dict), None), "authorities"', '"authorities"'))
# --- install.sh's part ---
host = (root / "src/orchestration/host/stack.py").read_text()
change("src/orchestration/host/stack.py", (cut(host, "def listed(root", "def options(root"), ""), (', "images": listed(root), ', ", "), ('LISTED = "images.json"  # in what the archive was unpacked to: {image: its digest} (STK-05)\n', ""))
change("src/interfaces/driver/host/installer.py", ('if not options["images"]:', 'if not (self.root / "release").exists():'))
archive = (root / ".github/archive.py").read_text()
change(".github/archive.py", ('add(IMAGES, (json.dumps(digests, indent=2) + "\\n").encode())', 'add("release", (digests["version"] + "\\n").encode())'), ('f"claude-sandbox-{commit}/{name}"', "f\"claude-sandbox-{digests['version']}/{name}\""))
# --- root's installer ---
script = (root / "install-host.sh").read_text()
change("install-host.sh",
       ('step "Packages"\n', '''# Its unit goes last but for this script: with it there the home copies may not have moved, and this script starts the stack.
[ ! -e "${SYSTEMD_UNIT_DIR:-/etc/systemd/system}/claude-sandbox-stack.service" ] ||
  die "an earlier version is installed, which is to be moved over first: run the migration script, then this again."

step "Packages"
'''),
       (cut(script, "  write_if_changed \"$unit_dir/claude-sandbox-stack.service\"", '  rm -f "$unfinished"\n'), ""),
       ('"$(id -g "$USER_NAME")" "$range") ||', '"$(id -g "$USER_NAME")" "$range" "$(cat "$here/release" 2>/dev/null)") ||'),
       ('  write_if_changed "$compose_dir/compose.yml" <<<"$compose"\n', '''  write_if_changed "$compose_dir/stack.yml" <<<"$compose"
  write_if_changed "$compose_dir/compose.yml" <<<$'name: claude-sandbox\\ninclude:\\n  - path: [./stack.yml, ./options.yml]'
'''),
       ("  COMPOSE_CHANGED=$CHANGED CHANGED=$AGAIN\n", ""),
       (cut(script, '  if [ "$CHANGED$COMPOSE_CHANGED" = 00 ]', "  if ! in_docker_group; then ok"), '''  ok "The services' stack for $USER_NAME ($compose_dir/compose.yml)"
  # Brought up here, but at a first installation, which has no options yet: ./install.sh hands them over (STK-27).
  written=0
  python3 -I -B "$broker_dir/stack.py" write || written=$?
  case $written in
    0) docker compose -f "$compose_dir/compose.yml" up -d --remove-orphans </dev/null || warn "not every container of the sandbox's is up (see above). Again: sudo docker compose -f $compose_dir/compose.yml up -d" ;;
    3) ok "not brought up yet: ./install.sh does it" ;;
    *) die "the stack's options could not be written beside its file (see above)." ;;
  esac

'''),
       ('q}\' "$compose_dir/compose.yml"', 'q}\' "$compose_dir/stack.yml"'))
if "--count" in sys.argv:
    for f, (minus, plus) in lines.items():
        print(f"{f}: -{minus} +{plus}", file=sys.stderr)
