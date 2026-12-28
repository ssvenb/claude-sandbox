"""Acceptance tests of whose a container is, asked of the Docker broker itself (SECURITY.md: SEC-119; ARCHITECTURE.md › Whose a container is), for step 1 of part 4.3b2 of stage 4: as whoever took over the sandbox service, or a program of the
user's, would ask, on the broker's socket and past every check of the sandbox service's (SBX-51, SBX-53), over a real Docker. What makes a container the services' in the eyes of the sandbox service, of Docker Compose and of root's stack.py is
a label or a name: the broker makes none with either, whether the request or the image brings it. The stack's own containers, on a host that has one: tests/real/acceptance/stack/test_stack_whose.py.

Two hold before the step already and are to go on holding: Compose's label named in a request (the broker takes no label but the sandbox's), and what only looks like the services'.

No container is started here, and none has the number of a service's own: a stack that runs on this machine goes on undisturbed."""
import secrets

import pytest

from support.harness import load

from acceptance import real_docker

between = load("src/broker/tests/acceptance/between.py")
docker = real_docker.docker
SERVICES = ["sandbox", "agent", "credentials", "plugin-data", "credproxy", "delegation", "poll"]  # SVC-71
# Each label by which the sandbox service or Docker Compose knows the services' containers (ARCHITECTURE.md's list).
RESERVED = {"the service's": ("claude-sandbox.service", "agent"), "the service's, empty": ("claude-sandbox.service", ""), "the kind": ("claude-sandbox.kind", "service"),
            "Compose's project": ("com.docker.compose.project", "claude-sandbox")}
HARMLESS = {"another project of Compose's": "com.docker.compose.project=widget", "one that only begins like the stack's": "com.docker.compose.project=claude-sandbox-widget", "an agent's image's kind": "claude-sandbox.kind=project",
            "a service of Compose's without a project": "com.docker.compose.service=agent"}


@pytest.fixture
def images():
    """`images(what, *lines, base="scratch")`: an image of that recipe, tagged claude-sandbox-<this test's>-<what>, whoever made it: its name. All of them gone at the end."""
    real_docker.needed()
    mark, made = secrets.token_hex(4), []

    def go(what: str, *lines: str, base: str = "scratch") -> str:
        name = f"claude-sandbox-bw{mark}-{what}"
        made.append(name)
        docker("build", "--quiet", "--tag", name, "-", input="\n".join([f"FROM {base}", f"LABEL of-test={mark}-{what}", *lines]) + "\n")
        return name
    yield go
    for name in reversed(made):
        docker("rmi", "--force", name, check=False)


def image_id(name: str) -> str:
    return docker("image", "inspect", "--format", "{{.Id}}", name).strip()


def refused(broker, image: str, name: str | None = None, **more) -> dict:
    """The broker's answer to a request for a container, which has to be a refusal, with no container there after it."""
    name = name or broker.name("x")
    said = broker.ask("sandbox.create", name=name, image=image, entrypoint="/none", **{"labels": broker.labels, **more})
    there = docker("ps", "--all", "--quiet", "--filter", f"label=claude-sandbox.contract={broker.mark}").split()
    assert said.get("refused") is True, f"SEC-119: {more or name} of {image}: {said}"
    assert there == [], f"SEC-119: refused, and a container is there: {there}"
    return said


@pytest.mark.parametrize("which", RESERVED)
def test_SEC_119_an_image_that_would_make_a_container_the_services_gets_none(broker, images, which):
    """SEC-119: the label in the image's own recipe, inherited from the image it is built on, from that one's base again, by an ONBUILD of its base, and from a build argument: a container of it is refused, named by its tag, its ID and
    the ID's first 12 characters; none is there, and the image stays, somebody else's as it may be."""
    label, value = RESERVED[which]
    given = f'LABEL {label}="{value}"'
    first = images("base", given)
    second = images("second", base=first)
    wrong = {"its own": images("own", given), "inherited": second, "inherited twice": images("third", "LABEL more=1", base=second),
             "by ONBUILD": images("built", base=images("on", f"ONBUILD {given}")), "from an argument": images("arg", f"ARG WHICH={label}", f'LABEL $WHICH="{value}"')}
    for how, image in wrong.items():
        cid = image_id(image)
        assert label in docker("image", "inspect", "--format", "{{json .Config.Labels}}", image), f"the check itself: {how}"
        for named in (image, cid, cid.removeprefix("sha256:")[:12]):
            refused(broker, named)
        assert image_id(image) == cid, f"SEC-119: {how}: the image is another"


@pytest.mark.parametrize("which", RESERVED)
def test_SEC_119_a_request_that_names_such_a_label_is_refused(broker, images, which):
    """SEC-119, SEC-105: the label in the request itself, alone and beside the caller's own."""
    label, value = RESERVED[which]
    image = images("plain")
    for more in ({}, {"claude-sandbox.probe": "x"}):
        refused(broker, image, labels={**broker.labels, **more, label: value})


def test_SEC_119_the_name_of_a_services_container_is_refused_whether_or_not_there_is_one(broker, images):
    """SEC-119: `claude-sandbox-<service>-<n>`, of each service there is, the sandbox service among them, of any number; while a container of one of these names is there the answer is the same, word for word, and it is as it was."""
    image = images("plain")
    for service in SERVICES:
        refused(broker, image, name=f"claude-sandbox-{service}-4711")
    taken = "claude-sandbox-poll-471147"
    first = refused(broker, image, name=taken)
    cid = docker("create", "--name", taken, "--label", "of-test=claude-sandbox", "--entrypoint", "/none", image).strip()
    try:
        assert refused(broker, image, name=taken) == first, "SEC-119: the refusal says whether there is such a container"
        assert real_docker.container(taken)["Id"] == cid, "SEC-119: it is another"
    finally:
        docker("rm", "--force", cid, check=False)


def test_SEC_119_what_only_looks_like_the_services_is_the_callers_to_have(broker, images):
    """SEC-119's other side: an image of another Compose project (one built elsewhere with Compose stays usable), an agent's image, whose kind is `project`, and names that are only like a service's container's: made."""
    for how, label in HARMLESS.items():
        broker.ok("sandbox.create", name=broker.name(how.split()[-1].replace("'", "")), image=images(f"i{len(label)}", f"LABEL {label}"), entrypoint="/none", labels=broker.labels)
    plain = images("plain")
    for name in (f"claude-sandbox-agent-{broker.mark}x", f"claude-sandbox-agents-{int(broker.mark, 16)}", f"claude-sandbox-agent-1-{broker.mark}"):
        broker.ok("sandbox.create", name=name, image=plain, entrypoint="/none", labels=broker.labels)


@pytest.mark.parametrize("when", ["as the container is asked for", "once the image has been looked at"])
def test_SEC_119_a_name_moved_to_another_image_after_the_look_starts_nothing_of_that_one(brokers, images, when):
    """SEC-119 (ARCHITECTURE.md: it makes the container of the image it looked at, by its ID): the image's name leads to a harmless one as the broker looks, and right after that to one with Compose's label, as whoever can build images can have it. Moved
    at the last moment there is, as the engine is asked for the container, and at the first one after a look: whatever is made has none of the services' labels and is of the image that was looked at, or nothing is made."""
    good, bad = images("good", "CMD [\"/none\"]"), images("bad", "LABEL com.docker.compose.project=claude-sandbox com.docker.compose.service=agent com.docker.compose.config-hash=x", "CMD [\"/none\"]")
    name, wanted, moved, looked = images("moving", base=good), None, [], []
    wanted = image_id(name)

    def before(method, path):
        if method == "POST" and path == "/containers/create" or when != "as the container is asked for" and looked and not moved:
            moved.append(path)
            docker("tag", bad, name)
        if method == "GET" and path.startswith("/images/") and path.endswith("/json"):
            looked.append(path)
    with between.Between(before=before) as engine:
        broker = brokers(engine)
        said = broker.ask("sandbox.create", name=broker.name("x"), image=name, entrypoint="/none", labels=broker.labels)
        made = real_docker.container(broker.name("x"))
        assert looked, f"SEC-119: the image was not looked at: the engine was asked {engine.asked}"
        assert moved or made is None, f"the check itself: the name was not moved: {engine.asked}"
        if made is not None:
            labels = made["Config"]["Labels"] or {}
            assert "com.docker.compose.project" not in labels, f"SEC-119: the container has the label the other image brought: {labels}"
            assert made["Image"] == wanted, f"SEC-119: the container is of the image the name led to later, not of the one looked at: {said}"
        else:
            assert "error" in said, said
