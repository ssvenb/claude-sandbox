"""Acceptance tests of REQUIREMENTS.md's Web UI › Installation and launch, a plugin web part's own
dependencies (WEB-289, WEB-290, WEB-291, and WEB-10's build with them): the build of the web pages,
`npm ci && npm run build` in web, run in a copy of the checkout's web/, plugins/ and agents/, with a
plugin of the test's own (plugins/zz-deps) whose web part has a package.json (and, but where a test
leaves it out, a package-lock.json) beside its index.tsx.

Its package, zz-marker, is served by a stand-in npm registry on 127.0.0.1 (the lock file pins its
tarball there, with the tarball's sha512), so nothing of it comes from the network; the core's own
packages come from npm's registry as web/package-lock.json pins them. Needs Node 20.19+ and npm:
skipped without npm."""
import base64
import hashlib
import http.server
import io
import json
import re
import shutil
import subprocess
import tarfile
import threading
import uuid

import pytest
from support.harness import REPO

PLUGIN = "zz-deps"
PACKAGE = "zz-marker"
BARE_IMPORT = re.compile(r"""(?:from\s+|import\s*\(\s*|import\s+)['"]([^'"./][^'"]*)['"]""")


def tarball(mark: str) -> bytes:
    """zz-marker 1.0.0 as npm packs it (package/…), an ES module exporting MARK = `mark`."""
    files = {"package/package.json": json.dumps({"name": PACKAGE, "version": "1.0.0", "type": "module",
                                                 "main": "index.js", "types": "index.d.ts"}),
             "package/index.js": f"export const MARK = {json.dumps(mark)};\n",
             "package/index.d.ts": "export declare const MARK: string;\n"}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), 0o644, 0
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def integrity(data: bytes) -> str:
    return "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()


@pytest.fixture
def registry():
    """A stand-in npm registry for zz-marker 1.0.0: .tgz (the tarball its packument names, with its
    integrity), .served (what a request for the tarball gets: None for a 404), .url."""
    reg = type("Registry", (), {})()
    reg.mark = f"zz-mark-{uuid.uuid4().hex}"
    reg.tgz = tarball(reg.mark)
    reg.served = reg.tgz

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path.endswith(".tgz"):
                body = reg.served
            elif self.path.strip("/") == PACKAGE:
                body = json.dumps({"name": PACKAGE, "dist-tags": {"latest": "1.0.0"}, "versions": {"1.0.0": {
                    "name": PACKAGE, "version": "1.0.0", "dist": {
                        "tarball": f"{reg.url}/{PACKAGE}/-/{PACKAGE}-1.0.0.tgz", "integrity": integrity(reg.tgz),
                        "shasum": hashlib.sha1(reg.tgz).hexdigest()}}}}).encode()
            else:
                body = None
            if body is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    reg.url = f"http://127.0.0.1:{server.server_port}"
    yield reg
    server.shutdown()


@pytest.fixture
def pages(tmp_path):
    """A copy of the checkout's web/ (its sources, no node_modules or dist), plugins/ and agents/;
    .web, .plugin (plugins/zz-deps/web, made, empty), .build() (`npm ci && npm run build` in web:
    the finished process)."""
    if not shutil.which("npm"):
        pytest.skip("no npm: the web pages cannot be built here")
    root = tmp_path / "checkout"
    shutil.copytree(REPO / "web", root / "web", ignore=shutil.ignore_patterns("node_modules", "dist", "*.tsbuildinfo"))
    for part in ("plugins", "agents"):
        shutil.copytree(REPO / part, root / part, ignore=shutil.ignore_patterns("node_modules", "tests", "__pycache__"))
    plugin = root / "plugins" / PLUGIN / "web"
    plugin.mkdir(parents=True)
    (plugin.parent / "plugin.json").write_text(json.dumps({"name": PLUGIN, "title": "zz", "description": "a test's", "scope": "project"}))

    def build():
        return subprocess.run(["sh", "-c", "npm ci --no-audit --no-fund && npm run build"], cwd=root / "web",
                              capture_output=True, text=True, timeout=900)
    return type("Pages", (), {"root": root, "web": root / "web", "plugin": plugin, "build": staticmethod(build)})


def locked(plugin, registry, dependencies):
    """The plugin's package.json listing `dependencies`, and its package-lock.json as npm makes it from
    the stand-in registry (zz-marker pinned to its tarball there, with its integrity)."""
    (plugin / "package.json").write_text(json.dumps({"name": f"{PLUGIN}-web", "private": True, "dependencies": dependencies}))
    done = subprocess.run(["npm", "install", "--package-lock-only", "--ignore-scripts", "--no-audit", "--no-fund",
                           "--registry", registry.url], cwd=plugin, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, f"the test's lock file could not be made:\n{done.stdout}{done.stderr}"
    pinned = json.loads((plugin / "package-lock.json").read_text())["packages"].get(f"node_modules/{PACKAGE}", {})
    assert pinned.get("integrity") == integrity(registry.tgz), pinned
    for leftover in ("node_modules",):
        shutil.rmtree(plugin / leftover, ignore_errors=True)


def built_assets(web) -> str:
    return "\n".join(p.read_text(errors="replace") for p in (web / "dist").rglob("*.js"))


def stopped(done, pages, *named):
    """WEB-291: the build stopped with exit status 1, its message naming each of `named`, no pages made."""
    said = done.stdout + done.stderr
    assert done.returncode == 1, f"exit {done.returncode}, not 1:\n{said[-3000:]}"
    for name in named:
        assert name in said, f"the build's error does not name {name!r}:\n{said[-3000:]}"
    assert not (pages.web / "dist/index.html").exists(), "web pages were produced all the same"


# --- WEB-289, WEB-10 -------------------------------------------------------------------------------

def test_WEB_289_WEB_10_a_plugin_web_parts_own_package_is_installed_as_its_lock_pins_it_and_bundled(pages, registry):
    """WEB-289, WEB-10: plugins/zz-deps/web has a package.json listing zz-marker and a package-lock.json
    pinning it; its index.tsx imports it by name. `npm ci && npm run build` in web succeeds and the
    built pages hold zz-marker's code as that lock file pins it (its MARK, a value of this test's)."""
    locked(pages.plugin, registry, {PACKAGE: "1.0.0"})
    (pages.plugin / "index.tsx").write_text(
        f"import {{ MARK }} from '{PACKAGE}';\n"
        "(globalThis as unknown as Record<string, string>).zzMark = MARK;\n"
        "export default {};\n")
    done = pages.build()
    assert done.returncode == 0, f"the build failed:\n{(done.stdout + done.stderr)[-4000:]}"
    assert (pages.web / "dist/index.html").exists()
    assert registry.mark in built_assets(pages.web), "the plugin's package is not bundled into the web pages"


# --- WEB-291 ---------------------------------------------------------------------------------------

def test_WEB_291_a_package_json_without_a_lock_file_stops_the_build_naming_plugin_and_package(pages):
    """WEB-291: plugins/zz-deps/web has a package.json listing a package (diff) but no
    package-lock.json: the build stops with an error naming the plugin and the package, makes no
    pages, and exits 1. (The web part does not import it, so nothing but the missing lock file can
    stop the build.)"""
    (pages.plugin / "package.json").write_text(json.dumps({"name": f"{PLUGIN}-web", "private": True,
                                                           "dependencies": {"diff": "^9.0.0"}}))
    (pages.plugin / "index.tsx").write_text("export default {};\n")
    stopped(pages.build(), pages, PLUGIN, "diff")


@pytest.mark.parametrize("served", ["another tarball", "none"])
def test_WEB_291_a_package_not_to_be_had_as_the_lock_pins_it_stops_the_build_naming_plugin_and_package(pages, registry, served):
    """WEB-291: zz-marker is pinned by the plugin's lock file, and the registry serves a tarball that
    does not match the lock file's checksum ("another tarball") or none at all ("none"): the build
    stops with an error naming the plugin and the package, makes no pages, and exits 1. (The web
    part does not import it, so nothing but its installation can stop the build.)"""
    locked(pages.plugin, registry, {PACKAGE: "1.0.0"})
    (pages.plugin / "index.tsx").write_text("export default {};\n")
    registry.served = tarball("tampered") if served == "another tarball" else None
    stopped(pages.build(), pages, PLUGIN, PACKAGE)


# --- WEB-290 ---------------------------------------------------------------------------------------

def bare_imports(files) -> set:
    """The packages these files import by name (its first one or two path parts: a scope's two)."""
    found = set()
    for f in files:
        for spec in BARE_IMPORT.findall(f.read_text(errors="replace")):
            if spec.startswith("@ui/") or spec.startswith("node:"):
                continue
            parts = spec.split("/")
            found.add("/".join(parts[:2]) if spec.startswith("@") else parts[0])
    return found


def sources(root):
    return [p for p in root.rglob("*") if p.suffix in (".ts", ".tsx", ".js", ".jsx", ".mjs")
            and "node_modules" not in p.parts and "tests" not in p.parts and p.is_file()]


def test_WEB_290_the_cores_package_files_name_no_package_only_plugins_web_parts_import():
    """WEB-290: every package a plugin's web part (plugins/*/web) imports by name that the core's pages
    (web/src, web's own config) do not: neither web/package.json nor web/package-lock.json names it."""
    plugins = bare_imports(f for d in sorted((REPO / "plugins").glob("*/web")) for f in sources(d))
    core = bare_imports(sources(REPO / "web/src") + [p for p in (REPO / "web").glob("*.ts")])
    only_plugins = plugins - core
    manifest = json.loads((REPO / "web/package.json").read_text())
    named = {**manifest.get("dependencies", {}), **manifest.get("devDependencies", {})}
    locked_names = {k.rsplit("node_modules/", 1)[-1] for k in json.loads((REPO / "web/package-lock.json").read_text())
                    .get("packages", {}) if k}
    wrong = sorted(p for p in only_plugins if p in named or p in locked_names)
    assert not wrong, f"the core's web/package.json or package-lock.json names packages only plugins import: {wrong}"
