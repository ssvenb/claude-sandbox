"""Layer 3, the sandbox service, host side: what a run's plugins and its agent may not ask of the runtime port (ARCHITECTURE.md,
What a plugin may ask): the names and labels by which the sandbox finds its own containers and images, and a path of the host.

    taken(name)                a container's name that is the sandbox's own to give (SBX-46)
    kept(labels)               the first of these labels ({name: value}) that the sandbox keeps for itself, or None (SBX-51)
    refused(op, args)          why an operation on images is not theirs, "<field>: <why>", or None (SBX-51): what can be told before the
                               backend is asked. How a recipe is read is Docker's to say, and may change: what no image may have in
                               the end the daemon looks at once it is built (`given`), however the recipe came to it
    given(labels, …)           the first label of an image there is that the sandbox keeps for itself, or None
    Sockets(state, run).has(path)    whether a path of the host leads to one of the run's directories of sockets (SBX-50):
                               True or False, None where by its words alone it is a place elsewhere

All goes by what was asked alone, but `has`, which looks at what is there and tells who asks nothing of it.
"""
from __future__ import annotations

import contextlib
import os
import re
import stat
from pathlib import Path

from services.interface import wire

NAMES = re.compile(rf"sandbox-[0-9a-f]{{6}}|claude-sandbox-(?:run|executor|plugin)-.*|claude-sandbox-(?:{'|'.join(wire.SERVICES)})-[0-9]+")
KEPT = r"claude-sandbox\.(?:owner|kind|service|session|run|home|container|tied|log|mounted|inputs|agent|name|file|host-image|arg\.)"
LABEL = re.compile(rf"{KEPT}(?:(?<=arg\.).*)?", re.DOTALL)
COMPOSE = ("com.docker.compose.project", "claude-sandbox")  # by which Docker Compose finds the services' containers; another project's is anybody's
IMAGES = ("claude-sandbox-host", "claude-agent")
THEIRS = re.compile(r"claude-sandbox-[a-z0-9]+(?:[._-]+[a-z0-9]+)*(?::[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?")  # what a plugin may call an image: a name Docker takes for no other
OWNER, INPUTS = "claude-sandbox.owner", "claude-sandbox.inputs"  # whose an image is, which its backend says; that the sandbox's run built it
# What reads a recipe: Docker's own; another could give the image any label, whatever the recipe says.
READER = re.compile(r"(?:#|//)\s*syntax\s*=(.*)", re.IGNORECASE | re.DOTALL)
DOCKERS = re.compile(r"(?:docker\.io/)?docker/dockerfile(?:-upstream)?(?:[:@][\w.:-]+)?")
# A recipe is read here as Docker's reader does (BuildKit's frontend/dockerfile/parser, whose names are in brackets), whose spaces are Go's.
SPACE = "\t\n\v\f\r \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000"
SPACES = SPACE.replace("\u2000-\u200a", "".join(map(chr, range(0x2000, 0x200b))))
MARK = "\ufeff"  # a file's byte order mark
GIVES = re.compile(r"(?:ONBUILD\s+)?LABEL\s+", re.IGNORECASE)
FLAGS = re.compile(r"(?:ONBUILD\s+)?(?:ONBUILD|LABEL)\s+--", re.IGNORECASE)  # neither has any: the reader drops what looks like one, `--` too
QUOTES = re.compile(r"[\"'\\`]")
GOES_ON = {e: re.compile(rf"(?:^|(?<=[^{re.escape(e)}])){re.escape(e)}[ \t]*$") for e in "\\`"}  # [lineContinuationRegex]
WORDS = {e: re.compile(rf"""(?:'[^']*+(?:'|\Z)|"(?:{re.escape(e)}.|[^"{re.escape(e)}])*+(?:"|{re.escape(e)}?\Z)|{re.escape(e)}(?:.|\Z)|[^'"{re.escape(e)}{SPACE}])++""", re.DOTALL)
         for e in "\\`"}  # [parseWords]


def taken(name: str) -> bool:
    return NAMES.fullmatch(name) is not None


def kept(labels: dict | None) -> str | None:
    return next((label for label, value in (labels or {}).items() if LABEL.fullmatch(label) or (label, value) == COMPOSE), None)


def image(name: str) -> bool:
    """Whether Docker may take that name for one of IMAGES, whatever its registry, its tag or its digest."""
    return re.split("[:@]", name.strip().rsplit("/", 1)[-1], maxsplit=1)[0].lower() in IMAGES


def given(labels: dict, owner: str, but: tuple = ()) -> str | None:
    """Of an image's labels; the owner's is there on each, `owner`, and those in `but` are no matter."""
    return kept({label: value for label, value in labels.items() if label not in but and (label, value) != (OWNER, owner)})


def joined(recipe: str, escape: str):
    """The recipe's lines, those that go on in the next joined with it: each such text, and where each of its lines begins in it. An instruction
    begins with one of them. Which it is may be in doubt (a here-document, another escape character), so none is left out."""
    text, begins = [], []
    size = 0
    for line in recipe.split("\n"):
        line = line.rstrip("\r")
        bare = line.strip(SPACES)
        if text and (not bare or bare.startswith("#")):
            continue  # within an instruction these are nothing
        begins.append(size + len(line) - len(line.lstrip(SPACES + MARK)))
        text.append(GOES_ON[escape].sub("", line))
        size += len(text[-1])
        if text[-1] == line:
            yield "".join(text), begins
            text, begins, size = [], [], 0
    if text:
        yield "".join(text), begins


def labelled(recipe: str) -> str | None:
    """The first label the recipe gives that is not a plugin's to give, or may be none: one whose name is put together from a variable. Compose's
    counts where its value is written out; one that a variable gives shows on the image."""
    for escape in WORDS:
        for text, begins in joined(recipe, escape):
            if any(FLAGS.match(text, at) for at in begins):
                return "--"
            found = [m.end() for m in (GIVES.match(text, at) for at in begins) if m]
            if len(found) > 1:  # one within another, or within something else: whatever looks like one counts
                rest = QUOTES.sub("", text[found[0]:])
                if m := re.search(rf"{KEPT}|\$|{re.escape(COMPOSE[0])}(?=[={SPACE}]+{COMPOSE[1]}(?:[{SPACE}]|\Z))", rest):
                    return m[0]
            elif found:
                rest = text[found[0]:]
                pairs = [word.partition("=")[::2] for word in WORDS[escape].findall(rest) if "=" in word]
                older = [*re.split(r"[\t\v\f\r ]", rest, maxsplit=1), ""][:2]  # `LABEL name value`
                for name, value in (older, *pairs):
                    name, value = QUOTES.sub("", name), QUOTES.sub("", value).strip()
                    if "$" in name or kept({name: value}):
                        return name
    return None


def another_reader(recipe: str) -> bool:
    """Whether the recipe names what is to read it, and that is not Docker's own [DetectSyntax]."""
    text = recipe.removeprefix(MARK)
    if text.startswith("#!"):
        text = text.partition("\n")[2]
    return text.lstrip().startswith("{") or any((m := READER.fullmatch(line.strip())) and not DOCKERS.fullmatch(m[1].strip()) for line in text.split("\n"))


def refused(op: str, args: dict) -> str | None:
    if op == "image.remove":
        return "ids: images are the sandbox service's alone to remove"
    if op != "image.build":
        return None
    if image(args["name"]):
        return f"name: '{args['name']}' is a name of the sandbox's own images"
    if not THEIRS.fullmatch(args["name"]):
        return f"name: '{args['name']}' is no name for an image of a plugin's: claude-sandbox-<name>, and a tag where it is to have one"
    if "context" in args:
        return "context: an image is built from a recipe, never from a directory"
    if label := kept(args.get("labels")):
        return f"labels: '{label}' is a label the sandbox keeps for itself"
    if "BUILDKIT_SYNTAX" in (args.get("args") or {}):
        return "args: BUILDKIT_SYNTAX: a recipe is read by Docker's own reader"
    recipe = args["recipe"]
    if another_reader(recipe):
        return "recipe: it is read by Docker's own reader, and names no other (syntax=)"
    if label := labelled(recipe.removeprefix(MARK)):
        return f"recipe: it gives an image the label '{label}', which {'may be one' if '$' in label or label == '--' else 'is one'} the sandbox keeps for itself"
    return None


class Sockets:
    """The directories that hold the sockets made for the run `run` (a Run, services/interface): those of pass_socket and of its page servers,
    this service's, and those the credential proxy and the delegation service make under the state directory `state`: these go by the path as it is
    written, since this service's container has them not, and what the broker finds there it opens as it does every source."""

    def __init__(self, state: Path, run):
        own = run.dir.relative_to(state).parts
        # Where each lies: from which directory on no link is followed, the folders on the way, those after them that a path is to name, and whether
        # it is looked at.
        self.places = [
            (state, (*own, "sockets"), (None,), True),
            (state, (*own, "pages"), (None, ("socket",)), True),
            (state, (wire.DIRECTORIES["credproxy"], "runs", run.id), (None, ("sandbox", "siblings")), False),
            (state, (wire.DIRECTORIES["delegation"], f"run-{run.id}"), (), False)]

    def has(self, path: str) -> bool | None:
        if os.path.normpath(path) != path or "\0" in path:  # up by .., a doubled or a last slash
            return None
        for base, way, named, looked in self.places:
            if path != (at := os.path.join(base, *way)) and not path.startswith(at + "/"):
                continue
            rest = path[len(at) + 1:].split("/") if path != at else []
            if len(rest) < len(named) or any(want is not None and part not in want for part, want in zip(rest, named)):
                return None
            return not looked or leads(base, [*way, *rest])
        return None


@contextlib.contextmanager
def entered(base: Path, parts):
    """A descriptor of the directory `parts` under `base`, each on the way opened without following a link (SEC-120): OSError where one is no
    directory."""
    at = os.open(base, os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for part in parts:
            inner = os.open(part, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=at)
            os.close(at)
            at = inner
        yield at
    finally:
        os.close(at)


def leads(base: Path, parts: list, kinds=(stat.S_ISDIR, stat.S_ISSOCK)) -> bool:
    """Whether `parts` under `base` is a directory or a socket (of `kinds`), reached through directories alone and no link."""
    try:
        with entered(base, parts[:-1]) as at:
            mode = os.stat(parts[-1], dir_fd=at, follow_symlinks=False).st_mode
            return any(kind(mode) for kind in kinds)
    except OSError:
        return False
