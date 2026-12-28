// The server's API, call by call: its resources, as drivers/web/api's routes name them.
import { api, del, lines, post, put } from './client';
import type { Answers } from './events';
import type { AppState, AuthConfig, AuthFileInfo, GoogleChecked, GoogleState, Group, GroupModels, Json, JsonObject, NewSession, Offer, Picture, ProjectConfig, Upload, ProjectInfo, ServerInfo, Session, SignInOf, SignInStep, Suggestions } from './types';

const session = (id: string) => `/api/sessions/${encodeURIComponent(id)}`;
const project = (name: string) => `/api/projects/${encodeURIComponent(name)}`;
const part = encodeURIComponent;

export const getState = () => api<AppState>('/api/state');
export const getProject = (name: string) => api<ProjectInfo>(project(name));

export const startSession = (what: NewSession) => post<Session>('/api/sessions', what);
export const stopSession = (id: string) => post(session(id) + '/stop');
export const getOffers = (id: string) => api<{ offers: Offer[] }>(session(id) + '/cleanup-offers');
export const deleteSession = (id: string, tidy: string[]) => del<{ failed?: string[] }>(session(id), { tidy });

// A chat.
export const eventsUrl = (id: string) => session(id) + '/events';
/** `nonce` names the message: the server's event for it carries it, and it is taken once however often it is sent. */
export const sendPrompt = (id: string, text: string, images?: Picture[], files?: Upload[], nonce?: string) =>
  post(session(id) + '/messages', { text, images, files, nonce });
export const sendAnswer = (id: string, ask: string, reply: { answers: Answers } | { cancel: true }) =>
  post(`${session(id)}/questions/${part(ask)}/answer`, reply);
/** Stops the agent's turn: the conversation's, or with `side` that side chat's. */
export const interruptSession = (id: string, side?: string) =>
  post(side ? `${session(id)}/sides/${part(side)}/interrupt` : session(id) + '/interrupt');
/** Asks in a side chat (a new one without `side`); answers with the chat's id. */
export const askSide = (id: string, side: string | null, text: string) =>
  post<{ id: string }>(side ? `${session(id)}/sides/${part(side)}/messages` : session(id) + '/sides', { text }).then(r => r.id);
export const closeSide = (id: string, side: string) => del(`${session(id)}/sides/${part(side)}`);
/** The model or the effort the session's agent runs on from its next turn: that session's alone (WEB-216, WEB-217). */
export const chooseModel = (id: string, model: string) => put(session(id) + '/model', { id: model });
export const chooseEffort = (id: string, level: string) => put(session(id) + '/effort', { level });
export const stopTask = (id: string, task: string) => del(`${session(id)}/tasks/${part(task)}`);
/** Sends the task a tool call waits on to the background: the call returns, the task runs on. */
export const backgroundTask = (id: string, call: string) => post(`${session(id)}/calls/${part(call)}/background`);
/** What a plugin's command (api.command) says about the session's run: null where it has none. */
export const askPlugin = <T>(id: string, plugin: string, name: string, arg?: string) =>
  api<{ result: T | null }>(`${session(id)}/plugins/${part(plugin)}/commands/${part(name)}`
    + (arg === undefined ? '' : `?arg=${encodeURIComponent(arg)}`)).then(r => r.result);

/** What a plugin's `suggest` offers its control (its own shape), for settings made for a project group. */
export const pluginSuggestions = <T>(plugin: string, group: string, value: Json) =>
  post<T>(`/api/plugins/${part(plugin)}/suggestions`, { group, value });

// A project's settings.
export const getConfig = (name: string) => api<ProjectConfig>(project(name) + '/config');
export const saveConfig = (name: string, config: JsonObject) => put<ProjectConfig>(project(name) + '/config', config);

// The roles, {name: its settings}: its briefing and its
// authentication methods per project group; a session of any project runs as one.
export const getRoles = () => api<ProjectConfig>('/api/roles');
export const saveRole = (name: string, role: JsonObject) => put<ProjectConfig>(`/api/roles/${part(name)}`, role);
export const deleteRole = (name: string) => del<ProjectConfig>(`/api/roles/${part(name)}`);

// This machine's settings: the project groups, the agents' profiles, what its plugins take of it…
export const getMachine = () => api<ProjectConfig>('/api/settings');
export const saveMachine = (config: JsonObject) => put<ProjectConfig>('/api/settings', config);

// The sandbox's own settings: your authentications, its own identity at Google, and the projects.
export const getAuth = () => api<AuthConfig>('/api/auth');
export const saveAuth = (config: JsonObject) => put<AuthConfig>('/api/auth', config);
/** Stores a file of an authentication at its place (`file` null: deletes it). */
export const putAuthFile = (name: string, field: string, file: Blob | null) =>
  api<{ exists: boolean; file: AuthFileInfo | null }>(
    `/api/auth/${part(name)}/files/${part(field)}`, { method: file ? 'PUT' : 'DELETE', body: file ?? undefined });
/** The sandbox as its own identity at Google (AUTH-37 to AUTH-46): what is to be registered there, and the provider that was. */
export const getGoogle = () => api<GoogleState>('/api/google');
export const registerWithGoogle = (provider: string) => put<GoogleState>('/api/google', { provider });
export const newSigningKey = () => post<GoogleState>('/api/google/keys');
/** What Google says to the credential that a run naming the entry would have. */
export const checkAtGoogle = (entry: string) => post<GoogleChecked>('/api/google/checks', { entry });
/** The same with the second signing key, which takes over where Google gives a token. */
export const goOverToNewKey = (entry: string) => post<GoogleChecked>('/api/google/change', { entry });
export const addProject = (name: string, repo: string, group: string) => post('/api/projects', { name, repo, group });
export const deleteProject = (name: string) => del(project(name));
// The project groups (this machine's settings' "groups"), each with its projects.
export const getGroups = () => api<{ groups: Group[] }>('/api/groups');
export const addGroup = (name: string) => post<{ groups: Group[] }>('/api/groups', { name });
export const deleteGroup = (name: string) => del<{ groups: Group[] }>(`/api/groups/${part(name)}`);
// A project group's own settings: what every project of it shares.
export const getGroup = (name: string) => api<ProjectConfig>(`/api/groups/${part(name)}`);
/** The models a project group's agent's API lists, asked by the server with the group's credential; or why not. */
export const getGroupModels = (name: string) => api<GroupModels>(`/api/groups/${part(name)}/models`);
export const saveGroup = (name: string, config: JsonObject) => put<ProjectConfig>(`/api/groups/${part(name)}`, config);

// The server itself, and the agents' sign-ins on it.
export const getServer = () => api<ServerInfo>('/api/server');
const signIn = (agent: string) => `/api/agents/${part(agent)}/sign-in`;
/** What is heard of a sign-in as it goes on. */
export interface SignInHeard {
  /** What the build of the agent's image prints, as it prints it, where that is built first. */
  building: (text: string) => void;
  /** The page to sign in at, and the code to type in there where the sign-in shows one (WEB-344). */
  link: (url: string, code?: string) => void;
}
/** Starts the agent's sign-in (dropping one under way): done once its link was heard; of a sign-in that shows a code once it is through, with
 *  what failed of the agent's follow-up ("" for nothing). A POST, never a link to follow, so no other site can start one (and cancel yours). */
export async function startSignIn(agent: string, heard: SignInHeard, signal: AbortSignal): Promise<string> {
  let linked = false, waits = false, warning: string | undefined;
  await lines<SignInStep>(`${signIn(agent)}/start`, { method: 'POST', signal }, step => {
    if (step.error) throw new Error(step.error);
    if (step.building != null) heard.building(step.building);
    if (step.url) {
      linked = true;
      waits = !!step.code;
      heard.link(step.url, step.code ?? undefined);
    }
    if (step.warning != null) warning = step.warning;
  });
  if (!linked) throw new Error('The server went before the sign-in gave its link: start it again.');
  if (waits && warning === undefined) throw new Error('The server went before the sign-in was through: start it again.');
  return warning ?? '';
}
/** The agents that have a sign-in, and which of them a project group runs on its login. */
export const getSignIns = () => api<{ agents: SignInOf[] }>('/api/sign-ins').then(r => r.agents);
/** Signs in with the code: `warning`, what failed of the agent's follow-up to it ("" for nothing). */
export const sendSignInCode = (agent: string, code: string) => post<{ warning: string }>(signIn(agent), { code });
export const getSignInStatus = (agent: string) => api<{ signedIn: boolean }>(`/api/agents/${part(agent)}/sign-in-status`);

const suggested = new Map<string, Promise<Suggestions>>();
/** What an agent suggests for its settings, from a spec's `suggestFrom`: fetched once for the lists
 *  of a form drawn together, again after a while (a connector added meanwhile) or a failure. */
export function getSuggestions(url: string): Promise<Suggestions> {
  let got = suggested.get(url);
  if (!got) {
    got = api<Suggestions>(url);
    suggested.set(url, got);
    const forget = () => suggested.delete(url);
    got.then(() => setTimeout(forget, 30_000), forget);
  }
  return got;
}
