"""What an image holds, read from its files as Docker exports them, on the machine that asks: nothing of the image runs, and it needs no program for it (CI-43). For images.py beside it.

    contents(image, programs) -> {"programs": {name: path} of `programs`, those that are on the image's PATH,
                                  "npm": [each package under a node_modules], "python": {package: its licence, "" for none},
                                  "debian": [[package, section]], "vendors": [the packages of dpkg that are not Debian's own], "alpine": {package: its licence},
                                  "others": [each program that no package has brought], "pages": whether built web pages lie beside the sandbox's code,
                                  "versions": {"<deb | apk | python> <package>": its version, or versions}}

The standard library alone."""
import email.parser
import json
import os
import re
import subprocess
import tarfile

OWN = ("opt/venv", "opt/claude-sandbox", "var/lib/dpkg", "proc", "sys", "dev")  # the sandbox's own code and environment, and what is no file of the image's
DOCKERS = (".dockerenv", "etc/hostname", "etc/hosts", "etc/resolv.conf")  # Docker's own, empty in what it exports: a container's, not the image's
APK = ("lib/apk/db/installed", "usr/lib/apk/db/installed")
READ = re.compile(r"(?:usr/lib/os-release|etc/os-release|var/lib/dpkg/status(?:\.d/[^/]+)?|var/lib/dpkg/info/[^/]+\.list|(?:usr/)?lib/apk/db/installed|.*\.dist-info/METADATA)")


def within(path: str, top: str) -> bool:
    return path == top or path.startswith(top + "/")


class Files:
    """The files of a tar: `.modes` {path: mode} of the regular ones, `.binaries` those that are programs of the machine's, `.links` {path: where it leads}, `.folders`, `.texts` of those that say what there is."""

    def __init__(self, tar):
        self.modes, self.binaries, self.links, self.folders, self.texts = {}, set(), {}, set(), {}
        for m in tar:
            path = os.path.normpath(m.name).lstrip("/")
            if m.isdir():
                self.folders.add(path)
            elif m.issym():
                self.links[path] = m.linkname
            elif m.islnk():
                there = os.path.normpath(m.linkname).lstrip("/")
                self.modes[path] = self.modes.get(there, m.mode)
                if there in self.binaries:
                    self.binaries.add(path)
            elif m.isfile():
                self.modes[path] = m.mode
                with tar.extractfile(m) as f:
                    if READ.fullmatch(path):
                        self.texts[path] = f.read().decode(errors="replace")
                    elif f.read(4) == b"\x7fELF":
                        self.binaries.add(path)

    def real(self, path: str) -> str:
        """The path with each link on the way to it followed, the last part's own not: /bin/x is /usr/bin/x where /bin is a link."""
        done, left = [], [p for p in path.split("/") if p]
        for _ in range(1000):
            if len(left) <= 1:
                break
            part = left.pop(0)
            if part == "..":
                done = done[:-1]
            elif part != ".":
                leads = self.links.get("/".join([*done, part]))
                if leads is None:
                    done.append(part)
                else:
                    done, left = [] if leads.startswith("/") else done, [*(p for p in leads.split("/") if p), *left]
        return "/".join([*done, *left])


def stanzas(text: str) -> list[dict]:
    """The packages of dpkg's list, {field: its first line}."""
    return [dict(re.findall(r"(?m)^([\w-]+): ?(.*)$", block)) for block in text.split("\n\n") if block.strip()]


def licence(metadata: str) -> str:
    """The licence a Python package says it is under, a name and not a text; "" for none."""
    d = email.parser.HeaderParser().parsestr(metadata)
    said = [d.get("License-Expression"), (d.get("License") or "").strip()] + [c.rpartition(" :: ")[2] for c in d.get_all("Classifier") or [] if c.startswith("License ::")]
    return next((s for s in said if s and len(s) < 80 and "\n" not in s), "")


def found(files: Files, path_of: str, programs) -> dict:
    said = {"programs": {}, "npm": set(), "python": {}, "debian": [], "vendors": [], "alpine": {}, "others": [], "versions": {}, "pages": any(within(p, "opt/claude-sandbox/web/dist") for p in [*files.modes, *files.folders])}
    everything = {*files.modes, *files.links}
    for name in programs:
        said["programs"].update({name: "/" + p for folder in reversed(path_of.split(":")) if (p := files.real(f"{folder}/{name}")) in everything})
    for path in {*files.folders, *files.links}:
        above, _, name = path.rpartition("/")
        if above.rpartition("/")[2] == "node_modules" and not name.startswith((".", "@")):
            said["npm"].add(name)
        elif above.rpartition("/")[2].startswith("@") and above.rpartition("/")[0].rpartition("/")[2] == "node_modules":
            said["npm"].add(f"{above.rpartition('/')[2]}/{name}")
    said["npm"] = sorted(said["npm"])
    # What the packages have brought, by their own lists.
    codename = re.search(r"(?m)^VERSION_CODENAME=\W?(\w+)", files.texts.get("usr/lib/os-release") or files.texts.get("etc/os-release", ""))
    listed = set()
    for path, text in files.texts.items():
        if path.startswith("var/lib/dpkg/status"):
            for its in stanzas(text):
                if "Package" in its and " installed" in its.get("Status", " installed"):
                    said["debian"].append([its["Package"], its.get("Section", "")])
                    said["versions"][f"deb {its['Package']}:{its.get('Architecture', '')}"] = its.get("Version", "")
                    if codename and re.search(rf"~{codename[1]}\b", its.get("Version", "")):  # a repository of its maker's own, which builds for each release of Debian: Debian's own are not so named
                        said["vendors"].append(its["Package"])
        elif path.startswith("var/lib/dpkg/info/"):
            listed.update(files.real(line) for line in text.splitlines())
        elif path in APK:
            folder = ""
            for key, value in re.findall(r"(?m)^([A-Za-z]):(.*)$", text):
                if key == "P":
                    name, said["alpine"][value] = value, ""
                elif key == "L":
                    said["alpine"][name] = value
                elif key == "V":
                    said["versions"][f"apk {name}"] = value
                elif key == "F":
                    folder = value
                elif key == "R":
                    listed.add(files.real(f"{folder}/{value}"))
    for path, text in files.texts.items():
        if path.endswith(".dist-info/METADATA") and files.real(path) not in listed:
            of = email.parser.HeaderParser().parsestr(text)
            said["python"][of.get("Name", path)] = licence(text)
            said["versions"][f"python {of.get('Name', path)}"] = of.get("Version", "")
    said["others"] = sorted("/" + p for p, mode in files.modes.items() if (mode & 0o111 or p in files.binaries) and p not in listed and p not in DOCKERS and not any(within(p, top) for top in OWN))
    return said


def contents(image: str, programs=(), docker=lambda *command: subprocess.run(["docker", *command], check=True, capture_output=True, text=True).stdout) -> dict:
    env = dict(e.partition("=")[::2] for e in json.loads(docker("image", "inspect", "--format", "{{json .Config.Env}}", image)) or [])
    cid = docker("create", "--network", "none", "--entrypoint", "none", image).strip()  # never started
    try:
        with subprocess.Popen(["docker", "export", cid], stdout=subprocess.PIPE) as export:
            with tarfile.open(fileobj=export.stdout, mode="r|") as tar:
                files = Files(tar)
            while export.stdout.read(1 << 20):  # what pads the tar's end
                pass
        if export.returncode:
            raise subprocess.CalledProcessError(export.returncode, "docker export", stderr="the image's files could not be read")
    finally:
        docker("rm", "--force", cid)
    return found(files, env.get("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"), programs)
