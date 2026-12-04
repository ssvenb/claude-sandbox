// The model a run of Claude Code starts on: the project's (CLAUDE_MODEL), else Opus. Not Claude
// Code's own default: behind the credential proxy it cannot see your plan, and would start on Sonnet.
// launch.sh says the same in shell.
export const startModel = env => env.CLAUDE_MODEL || 'opus';
