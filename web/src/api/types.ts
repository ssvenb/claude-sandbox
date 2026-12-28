// What drivers/web/api says and takes, named for the page: generated from its own description
// (schema.ts, from drivers/web/api/models.py), so a change to a route's shape is a type error here.
import type * as Api from './schema';

export type { Json, JsonObject } from './schema';

export type Session = Api.Session;
export type SessionStatus = NonNullable<Session['status']>;
export type AppState = Api.AppState;
/** A run whose record this machine keeps (SET-82, SET-83, SET-87). */
export type RunRecord = Api.RunRecord;
export type RoleInfo = Api.RoleInfo;
export type NewSession = Api.NewSession;

export type Item = Api.Item;
export type ItemStatus = NonNullable<Item['status']>;
export type ItemList = Api.ItemList;
/** What a project's plugins say about it: its view, as the polling service composed it. */
export type ProjectInfo = Api.ProjectInfo;
/** What deleting a session offers to tidy up with it, a yes/no each. */
export type Offer = Api.Offer;
/** The commit the server runs, and the commands that update it (WEB-335). */
export type ServerInfo = Api.ServerInfo;

/** A picture pasted into a message: its media type and its bytes in base64. Held in the tray, it may
 *  be any file attached by hand, then with its name: what is not a picture goes as a file. */
export type Picture = Api.Picture;
export type Upload = Api.Upload;

// ---- settings -------------------------------------------------------------------------------

export type SettingSpec = Api.SettingSpec;
/** What an agent suggests for its settings' entries, by key: the names, or why there are none. */
export type Suggestions = Api.Suggestions;
export type SignInStep = Api.SignInStep;
export type SignInOf = Api.SignInOf;
export type GoogleState = Api.GoogleState;
export type GoogleChecked = Api.GoogleChecked;
export type SettingType = NonNullable<SettingSpec['type']>;
export type SettingsPart = Api.SettingsPart;
export type PluginManifest = Api.PluginManifest;
export type ProjectConfig = Api.ProjectConfig;

export type AuthFileInfo = Api.AuthFileInfo;
export type AuthConfig = Api.AuthConfig;
/** A project group with its projects ("": those in none). */
export type Group = Api.Group;
export type Start = NonNullable<Item['start']>;
/** The models a project group's agent's API lists, or why there are none. */
export type GroupModels = Api.GroupModels;
