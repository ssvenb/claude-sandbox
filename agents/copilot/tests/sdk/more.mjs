// The stand-in with a little more it can be made to say: onExitPlanModeRequest asked for a script entry {"ask": {"plan": request}}, its answer reported as an ask's;
// a slash command answers what $FAKE_COMMANDS says for its name.
import { CopilotClient as Base } from 'SDK/@github/copilot-sdk/index.mjs';
export { approveAll, RuntimeConnection } from 'SDK/@github/copilot-sdk/index.mjs';
export class CopilotClient extends Base {
  async createSession(config) {
    const onUserInputRequest = r => r.plan ? config.onExitPlanModeRequest(r.plan) : config.onUserInputRequest(r);
    const session = await super.createSession({ ...config, onUserInputRequest });
    const invoke = session.rpc.commands.invoke;
    session.rpc.commands.invoke = async r => JSON.parse(process.env.FAKE_COMMANDS || '{}')[r.name] ?? invoke(r);
    return session;
  }
}
