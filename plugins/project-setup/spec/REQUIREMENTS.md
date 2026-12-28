# Requirements of `plugins/project-setup`

What `plugins/project-setup` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Installation and running

### Image build

- **INST-38** Where the image is built without a `BUILD_TOOLS` build arg or with an empty one, the image build shall install none of project-setup's recipe tools.
- **INST-47** Where the `BUILD_TOOLS` build arg names project-setup's recipes (`--build-arg "BUILD_TOOLS=python-pip terraform ruff chromium playwright"`), the image build shall install the recipe tools it names and no other recipe's.
- **INST-131** If the `BUILD_TOOLS` build arg names a tool that is none of project-setup's recipes, then the image build shall fail, naming the tool.

## Plugins

### project-setup

- **PS-01** The project-setup plugin shall be available for any agent and run when one of its switches or lists is set.
- **PS-02** The project-setup plugin shall build the project's tools into the image at `docker build`, so that a change to them rebuilds the image.
- **PS-03** Where `.node` is set to a major (`"22"`) or an exact release (`"22.13.0"`), the project-setup plugin shall install that Node.js from nodejs.org into `/opt/node`, on the agent's PATH.
- **PS-04** Where `.node` is unset, the project-setup plugin shall put no `node`, `npm` or `npx` on the agent's PATH (the sandbox's own Node in `/opt/sandbox-node` stays off it, PS-09; one that an `.apt` or `.pip` package brings is that package's).
- **PS-05** If `.npm` lists packages while `.node` is unset, then the project-setup plugin shall stop the run with an error message saying that npm packages need `.node`.
- **PS-10** If `.node` is not a major or an exact release (PS-03), `.tools` is not a list of PS-06's recipes, one of `.apt`, `.npm` and `.pip` is not a list of package names (each only of letters, digits and `@._+:/~^=<>*-`), or `.setup` is not a list of strings, then the project-setup plugin shall stop the run with an error message naming the setting.
- **PS-06** The project-setup plugin shall install the recipes listed in `.tools` (`python-pip`, `terraform`, `ruff`, `chromium` — the Debian browser Claude's Playwright MCP drives — and `playwright`, its own Chromium in `/ms-playwright`): all of them when `.tools` is unset, none for `[]`.
- **PS-07** The project-setup plugin shall install the packages listed in `.apt`, `.npm` (global) and `.pip`.
- **PS-08** When the sandbox boots, the project-setup plugin shall run the `.setup` shell commands (installing dependencies, building) as the agent user in the provisioned `/workspace`, in order, at every boot.
- **PS-11** If a `.setup` command fails, then the project-setup plugin shall go on with the next one and with the boot, and brief the agent on each command that failed, with its exit status, and each that succeeded.
- **PS-12** When every `.setup` command has succeeded, the project-setup plugin shall brief the agent that they ran at boot and are not to be repeated unless something is missing.
- **PS-13** Where `.node` is unset and a `.setup` command calls `node`, `npm`, `npx`, `pnpm`, `yarn` or `corepack`, the project-setup plugin shall warn at the run's start, naming `.node`, and go on.
- **PS-14** If the Node.js release `.node` names has no build for the image's architecture, or its archive does not match the release's `SHASUMS256.txt`, then the image build shall fail with an error message saying which.
- **PS-09** The core image shall have only what a fresh Debian (trixie) has, plus `jq`, and a Node.js of the sandbox's own in `/opt/sandbox-node`, off the agent's PATH, which the agent's CLI, its chat bridge and its MCP servers run on.
