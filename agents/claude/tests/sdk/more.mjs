// The stand-in with a little more it can be made to say: canUseTool asked about ExitPlanMode for a script entry {"plan": text}, as the stand-in does for {"ask": …}.
import { query as base } from 'SDK/@anthropic-ai/claude-agent-sdk/sdk.mjs';
export { getSessionMessages, deleteSession } from 'SDK/@anthropic-ai/claude-agent-sdk/sdk.mjs';
export function query(args) {
  const q = base(args);
  async function* run() {
    for await (const m of q) {
      if (m.plan === undefined) { yield m; continue; }
      const decided = await args.options.canUseTool('ExitPlanMode', { plan: m.plan }, { signal: new AbortController().signal });
      yield { type: 'user', parent_tool_use_id: null,
               message: { content: [{ type: 'tool_result', tool_use_id: 'plan', content: JSON.stringify(decided) }] } };
    }
  }
  return Object.assign(run(), q);
}
