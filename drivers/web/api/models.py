"""The API's shapes: what each route (api/*.py) takes and answers.

FastAPI checks a request against them and an answer too, and publishes them as OpenAPI
(/api/openapi.json). The page's TypeScript types are generated from that: web/src/api/schema.ts
(`npm run api-types` in web; drivers/web/tests/unit/test_api_types.py fails while it is stale).

An answer carries only the fields a shape names, and of those only the ones the server set (every
route answers with exclude_unset), so a field that is optional here is absent rather than null.
What a chat's events' WebSocket sends is not in here: WebSockets are not OpenAPI's (see
web/src/api/events.ts).
"""
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, RootModel


class Shape(BaseModel):
    model_config = ConfigDict(extra="ignore")


SessionKind = Literal["run", "resume"]
SessionStatus = Literal["starting", "working", "idle", "question"]
ItemStatus = Literal["ok", "fail", "pending", "done"]


# ---- what the routes take ------------------------------------------------------------------------

class NewProject(Shape):
    name: str
    group: str = Field(description="The project group it is part of, one of the sandbox's settings")
    repo: Optional[str] = None


class NewGroup(Shape):
    name: str


class Group(Shape):
    """A project group with its projects; "" holds the projects in none there is."""
    name: str
    agent: Optional[str] = Field(None, description='The agent its runs take ("" holds none)')
    projects: List[str]


class AgentModel(Shape):
    """A model an agent's API lists."""
    id: str
    name: str


class GroupModels(Shape):
    """The models a project group's agent's API lists, or why there are none."""
    agent: str
    models: Optional[List[AgentModel]] = None
    error: Optional[str] = Field(None, description="Why they could not be listed: no credential, no answer, an error")


class Groups(Shape):
    groups: List[Group]


class Picture(Shape):
    """A picture pasted into a message: its media type and its bytes in base64."""
    type: str
    data: str
    name: Optional[str] = None


class Upload(Shape):
    """A file attached to a message that is not a picture: saved in the sandbox for the agent to read."""
    name: str
    data: str


class NewSession(Shape):
    """A session to start: a project's, or a project group's (an orchestrator), on one of the group's projects or none."""
    project: Optional[str] = Field(None, description="The project it runs on; with group, the project the group's run is started on")
    group: Optional[str] = Field(None, description="The project group it runs for instead: an orchestrator, which starts sessions on the group's projects")
    kind: SessionKind
    run_id: Optional[str] = None
    task: Optional[str] = None
    images: Optional[List[Picture]] = None
    role: Optional[str] = Field(None, description="The role it runs as, any; the first without")
    branch: Optional[str] = Field(None, description="An existing branch its run works on (a pull request's) instead of one of its own")
    base: Optional[str] = Field(None, description="The branch its run's own new branch is cut from (run.sh --base)")
    ui: Literal["chat"] = Field("chat", description='Every session is a chat')


class Message(Shape):
    text: str
    images: Optional[List[Picture]] = None
    files: Optional[List[Upload]] = None
    nonce: Optional[str] = Field(None, description="The page's name for it: sent again, it is taken once")


class Answer(Shape):
    """{answers}, the pick for each question, or {cancel: true}."""
    answers: Optional[Dict[str, Any]] = None
    cancel: Optional[bool] = None


class ModelPick(Shape):
    """A model picked in the composer: one the session's agent lists."""
    id: str


class EffortPick(Shape):
    """A reasoning effort picked in the composer: one the session's agent lists for its model."""
    level: str


class Text(Shape):
    text: str


class Code(Shape):
    code: str


class Tidy(Shape):
    tidy: List[str] = Field([], description="The urls of the run's items to tidy up too (cleanup-offers)")


# ---- what they answer ----------------------------------------------------------------------------

class Ok(Shape):
    """Done: nothing more to say."""


class Created(Shape):
    name: str


class SideId(Shape):
    id: str


class Failed(Shape):
    failed: List[str] = Field(description='The urls whose tidying up failed')


class SignInStep(Shape):
    """A line of a sign-in's start: what the build of the agent's image prints, where it is built first (WEB-339); last the page to sign in at, or why there is none;
    where the sign-in shows the code to type in there itself (WEB-344), that with it, and last what failed of the agent's follow-up, once it is through."""
    building: str | None = None
    url: str | None = None
    code: str | None = None
    warning: str | None = None
    error: str | None = None


class SignedIn(Shape):
    """Signed in; what failed of the agent's follow-up to it ("" where nothing did: WEB-277)."""
    warning: str


class SignInOf(Shape):
    """An agent that has a sign-in."""
    name: str
    code: Literal["asked", "shown"] = Field(description="Whether its page ends on a code, asked for here, or the sign-in shows one to type in there")
    used: bool = Field(description="Whether a project group runs it with no `auth` in its profile")


class SignIns(Shape):
    agents: List[SignInOf]


class SignInStatus(Shape):
    signedIn: bool


class Suggestions(RootModel[Dict[str, Union[List[str], str]]]):
    """What an agent suggests for its settings, by the key an item's `suggest` names: the names, or
    why there are none."""


class SuggestionsAsked(Shape):
    """What a plugin's control asks its plugin's `suggest` about."""
    group: str = Field(description="The project group the settings are made for")
    value: Any = Field(None, json_schema_extra={"tsType": "Json"}, description="What the control holds, saved or not")


class PluginSuggestions(RootModel[Dict[str, Any]]):
    """What a plugin's `suggest` printed: a JSON object of its own, for its own control."""


class ServerInfo(Shape):
    commit: str = Field(description='The commit the server runs; "unknown" where nothing says')
    update: List[str] = Field(description="The commands that update it, in this order, each under a line that says what it is for where there is more than one way")


class PluginResult(Shape):
    result: Any = Field(None, description="What the plugin's command printed; null where it has none")


class Start(Shape):
    label: str
    task: str
    role: Optional[str] = Field(None, description="The role it runs as; none: the page asks for one")


class Item(Shape):
    """Something a plugin lists for a project or a run: a pull request, an issue, a server it runs."""
    url: str
    title: str
    ref: Optional[str] = None
    port: Optional[int] = Field(None, description="The port a running session serves it on: a live server (the run's demo, say)")
    up: Optional[bool] = Field(None, description='It answers yet: a demo is listed before its server listens')
    unavailable: Optional[str] = Field(None, description='Why it cannot be opened, in place of its url (WEB-331)')
    demo: Optional[bool] = Field(None, description="It is the run's demo: the dashboard shows it on its branch's heading (WEB-229)")
    icon: Optional[str] = Field(None, description='An icon of the page\'s drawn before its ref ("vm"); one it lacks, none')
    note: Optional[str] = None
    status: Optional[ItemStatus] = None
    status_text: Optional[str] = None
    run_id: Optional[str] = Field(None, description="The run a plugin's session item or live item is of (its demo); a pull request names none: its branch says whose it is (PLG-67)")
    section: Optional[str] = None
    branch: Optional[str] = Field(None, description="The branch it is on: a pull request's, which a new session can be started on")
    start: Optional[Start] = Field(None, description='A button that starts a session on `task`')


class ItemList(Shape):
    title: str
    items: List[Item]


class Branch(Shape):
    """A branch of a project's remote, for the start box."""
    branch: str
    date: Optional[str] = Field(None, description="When its last commit was made (ISO 8601)")
    default: Optional[bool] = Field(None, description="Whether it is the repo's default branch, which no session works on")


class SourceCall(Shape):
    """How the last call of one of a project's sources went, as its view says it (POLL-39)."""
    plugin: str
    source: str
    last_call: Literal["succeeded", "failed", "not yet"]
    error: Optional[str] = Field(None, description="Why it failed")


class ProjectInfo(Shape):
    """What a project's plugins say about it (its view, as the polling service composed it), as far as the page is concerned."""
    lists: List[ItemList]
    notes: List[str]
    agent: Optional[str] = None
    plugins: Optional[List[str]] = None
    run_items: Optional[List[Item]] = None
    session_items: Optional[List[Item]] = None
    branches: Optional[List[Branch]] = Field(None, description="Its remote's branches, as a plugin listed them; none listed: null")
    branches_error: Optional[str] = Field(None, description="Why its branches could not be listed")
    sources: Optional[List[SourceCall]] = None
    repo: Optional[str] = Field(None, description="Its repo (the core's REPO_URL): a git URL, or none")


class Context(Shape):
    used: int
    max: int


class PlanItem(Shape):
    text: str
    status: Literal["pending", "active", "done"]


class Session(Shape):
    id: str
    project: str = Field(description='Its project; "" for a project group\'s')
    group: str = Field("", description='The project group whose run it is (an orchestrator, no project); "" for a project\'s')
    parent: str = Field("", description='The run id of the orchestrator that started it; "" for one started otherwise')
    kind: SessionKind
    run_id: Optional[str]
    role: str = Field(description='The role it runs as; "" for none')
    branch: str = Field("", description='The branch its run works on, as its record keeps it (SET-82), else the one it was started on; "" while not known')
    resumable: bool = Field(False, description="Whether its run's record keeps its own branch name, which a resume needs (SET-81, WEB-127, WEB-168)")
    started: float
    exit: Optional[int] = Field(description='Its exit code once it has ended')
    status: Optional[SessionStatus] = Field(description='Null once it has ended')
    workspace: Optional[str] = Field(description="The mirror of its run's checkout, if it has one")
    plugins: List[str] = Field(description="Its project's enabled plugins")
    run_plugins: List[str] = Field(description="The plugins its run started with, its role's included, whose web parts get it; its project's where its run's are not known")
    items: List[Item]
    title: str
    activity: str
    said: str
    agent: Optional[str]
    model: Optional[str]
    cost: Optional[float]
    context: Optional[Context]
    waiting: int = Field(description='Messages kept until its agent is ready')
    todos: Optional[List[PlanItem]]


class RoleInfo(Shape):
    """A role a session may be started as: what the page shows of it."""
    name: str
    label: Optional[str] = None
    description: Optional[str] = None
    orchestrates: List[str] = Field([], description="The project groups it is an orchestrator for: Resolve starts the group's run as it")


class RunRecord(Shape):
    """A run whose record this machine keeps, as the dashboard reads it."""
    run_id: str
    project: str = Field(description='Its project (a project group\'s run\'s, the one it was started on); "" for none')
    group: str = Field(description='The project group whose run it is; "" for a project\'s run')
    branch: str = Field(description="The branch it works on (SET-82, SET-86)")
    own: bool = Field(description="Whether its record keeps its own branch name, which a resume needs (SET-81)")
    role: str
    parent: str = Field(description='The run that started it (SET-83); "" for none')
    started: float = Field(description="When it was last started or resumed, epoch seconds (SET-87); 0 for not known")
    deleted: bool = Field(description="Kept after its last session was deleted (SVC-54)")


class AppState(Shape):
    projects: List[str]
    groups: List[str] = Field(description="The project groups, which an orchestrator session may be started for")
    project_groups: Dict[str, str] = Field(description='The project group of each project; "" for none')
    roles: List[RoleInfo] = Field(description="The roles, in their order: every project's sessions take one")
    default_role: Optional[str] = Field(None, description="The role a project's + preselects: defaultRole where it names a role, else none (the first)")
    sessions: List[Session]
    runs: List[RunRecord] = Field(default_factory=list, description="The runs whose records this machine keeps (SET-82, SET-83, SET-87): where a pull request's Resume goes (WEB-44, WEB-312)")


class Projects(Shape):
    projects: List[str]


class Sessions(Shape):
    sessions: List[Session]


class Offer(Shape):
    """What deleting a session offers to tidy up with it: with `option`, a further option of the delete
    dialog of that label (WEB-294); without one, a yes/no notice asking `ask` (WEB-297)."""
    url: str
    ask: str
    option: Optional[str] = None
    ref: Optional[str] = None
    title: Optional[str] = None


class Offers(Shape):
    offers: List[Offer]


SettingType = Literal["string", "path", "boolean", "enum", "integer", "text", "json", "list", "map", "object", "file", "role"]


class SettingSpec(BaseModel):
    """One setting, as a manifest declares it: its type picks its control. A manifest may say more
    than the page reads: that goes along too."""
    # A field a manifest leaves out is absent, never null: `X = None` here, not Optional[X].
    model_config = ConfigDict(extra="allow")
    type: SettingType = None
    key: str = None
    env: str = None
    label: str = None
    description: str = None
    default: Any = Field(None, json_schema_extra={"tsType": "Json"})
    placeholder: str = None
    required: bool = None
    monospace: bool = None
    pattern: str = None
    min: float = None
    max: float = None
    choices: List[Union[str, float]] = None
    items: "SettingSpec" = None
    fields: List["SettingSpec"] = None
    title: str = None
    scope: Literal["system", "group", "role", "project", "profile"] = Field(None, description="The file it is made in: this machine's settings, a project group's, a role's for each project group, or the project's; or an agent's profile (in this machine's settings, under its profiles)")
    section: str = Field(None, description="Where the form shows it: a section the sandbox defines (its key), else one of its owner's own, titled so; its owner's section by default")
    groupBy: str = Field(None, description="A list of objects shown in groups by this field's value")
    when: Dict[str, List[Any]] = Field(None, json_schema_extra={"tsType": "Record<string, Json[]>"}, description='Shown only while these settings hold one of these values')
    suggest: str = Field(None, description="An agent's: the key of its suggestions (GET suggestFrom) its entries may be picked from")
    suggestFrom: str = Field(None, description="Where the page gets the suggestions (the server sets it)")
    control: str = Field(None, description="A plugin's: the control its page code draws for it (its web/index.tsx's `controls`), instead of its type's")
    choicesOf: str = Field(None, description="The setting beside it whose value picks its choices from choicesBy (a group's agent, its profile's)")
    choicesBy: Dict[str, List[str]] = Field(None, description="Its choices for each value of choicesOf (the server sets it)")
    drawnBy: str = Field(None, description="Inside an object: the sibling field whose control draws this one too; the form draws it on its own nowhere")
    agentTakes: bool = Field(None, description="The sandbox's own: set only for an agent whose `takes` names it (a role's model, effort)")


class SettingsPart(Shape):
    name: str
    title: str = Field(None, description="Its readable name, which the form shows; its name without one")
    description: str = None
    section: str = Field(None, description="Where the form shows its settings and its switch: a section the sandbox defines (its key), else its own, titled so; its name by default")
    settings: List[SettingSpec]
    takes: List[str] = Field(None, description="An agent's: which of the sandbox's own agentTakes settings it takes (model, effort)")


class PluginManifest(SettingsPart):
    scope: Literal["system", "group", "role", "project"] = Field("project", description="The file it is switched on or off in")
    enabledBy: Literal["switch", "settings"] = Field("switch", description='What runs it: its switch ("enabled"), or any of its settings being set (it has no switch)')
    requiredAgent: Optional[str] = None  # sent as null when a plugin names none
    requiredEnv: List[str] = None
    suggest: bool = Field(None, description="Whether it has a `suggest` command, which POST /api/plugins/<name>/suggestions runs for its controls")
    events: Dict[str, List[str]] = Field(None, description="The event names it declares (PLG-68), by source: what a role's triggers are offered")


class Section(Shape):
    """A section of the settings form the sandbox defines, which agents and plugins may put settings in."""
    key: str
    title: str
    description: str = None


class Kernel(Shape):
    description: str = None
    sections: List[Section]
    settings: List[SettingSpec]


class ProjectConfig(Shape):
    """Settings, a project's, the roles' or this machine's, with what the sandbox declares."""
    exists: bool
    config: Dict[str, Any] = Field(json_schema_extra={"tsType": "JsonObject"}, description="What is entered")
    kernel: Kernel
    agents: List[SettingsPart]
    plugins: List[PluginManifest]


class AuthFileInfo(Shape):
    """What a file of an authentication is, told without a byte of it."""
    kind: str = Field(description='"RSA private key", "OpenSSH private key", "3 hosts", "Not a PEM key"…')
    size: int
    modified: int = Field(description='When it was put there, in seconds')


class AuthFileState(Shape):
    exists: bool
    file: Optional[AuthFileInfo]


class GoogleProvider(Shape):
    provider: str = Field(description="The provider's name, as Google calls it")


class GoogleEntry(Shape):
    entry: str = Field(description="An authentication of the type gcp-service-account")


class GoogleState(Shape):
    """The sandbox as its own identity at Google: what is to be registered there, public halves alone."""
    issuer: str
    provider: str | None
    key_sets: List[Dict[str, Any]] = Field(json_schema_extra={"tsType": "JsonObject[]"}, description="One JSON Web Key Set; while there is a second key that with both, then that with the new one alone")
    subjects: Dict[str, str | None] = Field(description="Of each authentication on the sandbox's own identity its subject, null where its name can be none")


class GoogleChecked(Shape):
    """What Google said to the credential that a run naming the entry would have."""
    ok: bool
    step: Literal["exchange", "credential", "service account"] | None = None
    status: int | None = None
    said: str | None = None


class AuthType(Shape):
    required: List[str]
    optional: List[str]


class AuthConfig(Shape):
    """Your authentications, every secret masked, and what each type of entry holds."""
    config: Dict[str, Any] = Field(json_schema_extra={"tsType": "JsonObject"}, description="The entries, every secret masked")
    files: Dict[str, Dict[str, AuthFileInfo]] = Field(description='Entry name → field → what is there')
    types: Dict[str, AuthType]
