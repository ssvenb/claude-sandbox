// token-auth's page code: the control of a role's github-app token's permissions.
import type { PluginUI } from '@ui/plugins';
import { PermissionsControl } from './Permissions';

export default { controls: { 'github-permissions': PermissionsControl } } satisfies PluginUI;
