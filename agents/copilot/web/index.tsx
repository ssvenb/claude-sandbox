// Copilot's part of the web UI: signing it in on the server (`signIn` in ../agent.json is what the server runs), from its row in the Agents settings, or as the
// dashboard asks for it.
import { SignIn, SignInRow } from '@ui/components/common/SignInButton';
import type { AgentUI } from '@ui/plugins';

export default {
  Always: () => <SignIn agent="copilot" label="Sign in to GitHub Copilot" />,
  Rows: [() => <SignInRow agent="copilot" label="Sign in to GitHub Copilot" />],
} satisfies AgentUI;
