**Feasibility:** no assumptions

# Sources

All accessed **2027-01-01**, those of pages 11 and 12 on 2027-01-02. Each claim on the pages has its link beside it; this is the same list, by page, each address once. All answered that day. Licences, releases, commits since 2026-12-01, open issues and advisories are GitHub's API on that day (`repos/O/N`, `/releases/latest`, `/commits`, `/security-advisories`); the advisories counted over all its pages.

**How they were read.** Five helpers read the pages, one for each tier and two for the first, and noted each price and refusal word for word. The prices and the quotes that the recommendation and the cost table rest on were then read a second time: Anthropic's, OpenAI's, GitHub's, Docker's, Amp's, Paradev's, Tembo's, Capy's, Devin's plan, exe.dev's, smolvm's,
SlicerVM's, Scion's, agentgateway's, iron-proxy's, and the rates of E2B, Northflank, Modal, Fly, Vercel, Daytona, Cloudflare and microsandbox. The rest was read once.

**Pages 06 and 07** were read by one agent, without helpers. All 238 pages that `llms.txt` of code.claude.com names, and those on Managed Agents and MCP of platform.claude.com, were fetched that day in their `.md` form and searched for each extension point and for what does not apply in cloud sessions or a project's threads.
Read in full or nearly so: cloud sessions, Projects, cloud environments, scheduled tasks, Remote Control, messages between sessions, the overview of self-hosted environments and their session identity. Of the rest the parts linked. Where a page says "not found", that search found nothing.

<a id="weak"></a>
## Weak ones

| Claim | Rests on |
|---|---|
| Cursor became Grok Build after SpaceX bought its maker | [an article](https://theinference.org/article/cursor-s-cloud-agents-exposed-secrets-in-plaintext-across-20-processes-and-spacex-renamed-it-grok-build); that its pages lead to grok.com was seen |
| Augment's products are Harness's, Kilo is Anaconda's | the first by a search excerpt, the second by one reading of the vendor's page |
| Terragon is a local app now, Kiro's and Antigravity's columns, all of "read less closely" | one reading each, mostly the price page |
| Paradev's cloud runs Docker | inferred from "The disk holds [...] Docker data" |
| Docker Sandboxes keeps Claude's login outside | its documentation's wording in the section on Claude in Chrome, and in general on "managed OAuth"; not said outright for `/login` (ASM-113) |

**Not reached:** grok.com/pricing and codesandbox.io (403), portkey.ai/pricing and iron.sh/pricing (404), Conductor's price page (leads to the home page), and two reports of a theft of GitHub tokens from Codex's cloud (403, 429), which is therefore not claimed anywhere here.

**Page 10** has no web sources: it rests on [lab/agentgateway](../../lab/agentgateway/README.md), lab/077 to 086 with their results, and the reviews of pull request #618. That agentgateway opens chosen hosts and passes the rest on, until then inferred from its examples, was seen in [lab/077](../../lab/077-gateway-egress/README.md).

**Page 14** has none either: it rests on [the same stand](../../lab/agentgateway/README.md#087-to-095), lab/087 to 095 with their scripts and results, and the reviews of pull request #621.

**Page 11** was read on **2027-01-02**, by one agent, without helpers. The NIST papers, Istio's, Docker's and OWASP's pages were searched for the points in question and the passages around them read, each quote checked against the text. agentgateway: cloned at v1.9.0 (`c6589dd8`); its rules, the merging of policies, the reload and the log read in code; all 18 advisories read; the release notes searched for breaking changes and removals; issues searched by title. Commits counted with git.

## By page

### [Tier 1, managed](findings/01-managed.md)

- **ampcode.com**: <https://ampcode.com/docs/markdown/orbs> · <https://ampcode.com/docs/markdown/model-selector> · <https://ampcode.com/docs/markdown/orbs/agent-to-agent> · <https://ampcode.com/docs/markdown/orbs/handling-secrets> · <https://ampcode.com/docs/markdown/orbs/customizing> · <https://ampcode.com/docs/markdown/orbs/self-hosted> · <https://ampcode.com/pricing>
- **antigravity.google**: <https://antigravity.google/docs/remote-agents/> · <https://antigravity.google/pricing>
- **augmentcode.com**: <https://www.augmentcode.com/pricing>
- **blocks.team**: <https://www.blocks.team/pricing>
- **boxes.dev**: <https://boxes.dev>
- **builder.io**: <https://www.builder.io/pricing>
- **capy.ai**: <https://capy.ai/llms.txt> · <https://capy.ai/resources/use-claude-subscription-for-cloud-coding-agents> · <https://capy.ai/pricing> · <https://capy.ai/security> · <https://capy.ai/blog/capy-docks>
- **charlielabs.ai**: <https://charlielabs.ai/blog/>
- **claude.com**: <https://claude.com/pricing>
- **cloudcli.ai**: <https://cloudcli.ai/pricing>
- **cloudroom.dev**: <https://www.cloudroom.dev/docs/cloud-threads.md> · <https://www.cloudroom.dev/docs/faq.md> · <https://www.cloudroom.dev/pricing>
- **code.claude.com**: <https://code.claude.com/docs/en/claude-code-on-the-web.md> · <https://code.claude.com/docs/en/claude-projects.md> · <https://code.claude.com/docs/en/cloud-environments.md> · <https://code.claude.com/docs/en/self-hosted-environments.md> · <https://code.claude.com/docs/en/remote-control.md> · <https://code.claude.com/docs/en/data-usage.md> · <https://code.claude.com/docs/en/legal-and-compliance.md>
- **conductor.build**: <https://www.conductor.build/docs/cloud/faq> · <https://www.conductor.build/changelog/0.93.0-conductor-is-joining-meta> · <https://www.conductor.build/changelog/0.94.2-conductor-is-back>
- **developers.openai.com**: <https://developers.openai.com/api/docs/guides/agents-api/overview.md> · <https://developers.openai.com/api/docs/pricing.md> · <https://developers.openai.com/siwc/token-sharing-open-source.md>
- **devin.ai**: <https://devin.ai/pricing>
- **docs.devin.ai**: <https://docs.devin.ai/work-with-devin/advanced-capabilities.md> · <https://docs.devin.ai/onboard-devin/vpn.md> · <https://docs.devin.ai/cloud/outposts/overview.md> · <https://docs.devin.ai/admin/security.md>
- **docs.factory.com**: <https://docs.factory.com/llms-full.txt>
- **docs.github.com**: <https://docs.github.com/en/copilot/concepts/agents/cloud-agent/about-cloud-agent> · <https://docs.github.com/en/copilot/concepts/agent-capabilities/about-agents/about-third-party-coding-agents> · <https://docs.github.com/en/copilot/concepts/security-governance-and-network-settings/risks-and-mitigations> · <https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/connect-to-a-private-network> · <https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/customize-cloud-agent/create-a-custom-environment> · <https://docs.github.com/en/copilot/get-started/plans> · <https://docs.github.com/en/billing/concepts/product-billing/cloud-and-local-sandboxes> · <https://docs.github.com/en/copilot/how-tos/manage-your-account/manage-policies>
- **docs.grok.com**: <https://docs.grok.com/build/agents-window/cloud-agent.md> · <https://docs.grok.com/build/agents-window/cloud-agent/security.md> · <https://docs.grok.com/build/agents-window/cloud-agent/vpn.md> · <https://docs.grok.com/build/agents-window/cloud-agent/setup.md> · <https://docs.grok.com/build/agents-window/cloud-agent/self-hosted.md> · <https://docs.grok.com/x-subscription/pricing.md>
- **docs.paradev.com**: <https://docs.paradev.com/cloud-workspaces.md> · <https://docs.paradev.com/supported-agents.md> · <https://docs.paradev.com/orchestration.md> · <https://docs.paradev.com/bring-your-own-cloud.md>
- **docs.tembo.io**: <https://docs.tembo.io/features/sandbox/overview> · <https://docs.tembo.io/integrations/openconnect>
- **envhaven.com**: <https://envhaven.com/pricing>
- **factory.com**: <https://factory.com/pricing>
- **help.openai.com**: <https://help.openai.com/en/articles/5722486-how-your-data-is-used-to-improve-model-performance>
- **jetbrains.com**: <https://www.jetbrains.com/air/>
- **jules.google**: <https://jules.google/docs/changelog/>
- **kilo.ai**: <https://kilo.ai/pricing>
- **kiro.dev**: <https://kiro.dev/docs/cloud-sessions.md> · <https://kiro.dev/pricing/>
- **learn.chatgpt.com**: <https://learn.chatgpt.com/docs/environments/cloud-environments.md> · <https://learn.chatgpt.com/docs/pricing.md>
- **mistral.ai**: <https://mistral.ai/pricing>
- **niteshift.dev**: <https://niteshift.dev/pricing>
- **noriagentic.com**: <https://noriagentic.com/#pricing>
- **ona.com**: <https://ona.com/stories/ona-joins-openai>
- **paradev.com**: <https://paradev.com/pricing>
- **platform.claude.com**: <https://platform.claude.com/docs/en/managed-agents/overview.md> · <https://platform.claude.com/docs/en/managed-agents/vaults.md> · <https://platform.claude.com/docs/en/managed-agents/cloud-sandboxes-reference.md> · <https://platform.claude.com/docs/en/about-claude/pricing.md>
- **replicas.dev**: <https://replicas.dev/pricing>
- **replit.com**: <https://replit.com/pricing>
- **superconductor.com**: <https://www.superconductor.com/pricing>
- **support.claude.com**: <https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan>
- **talyn.dev**: <https://www.talyn.dev/pricing> · <https://www.talyn.dev/docs/security>
- **tembo.io**: <https://www.tembo.io/pricing>
- **warp.dev**: <https://www.warp.dev/pricing>
- **zuse.sh**: <https://www.zuse.sh/pricing>

### [Tier 2, self-hosted, orchestrators and UIs](findings/02-self-hosted.md)

- **coder.com**: <https://coder.com/pricing>
- **docs.openhands.dev**: <https://docs.openhands.dev/openhands/usage/agent-canvas/acp-agents.md> · <https://docs.openhands.dev/openhands/usage/agent-canvas/backend-setup/docker.md>
- **googlecloudplatform.github.io**: <https://googlecloudplatform.github.io/scion/supported-harnesses/> · <https://googlecloudplatform.github.io/scion/local/templates/> · <https://googlecloudplatform.github.io/scion/reference/security/> · <https://googlecloudplatform.github.io/scion/hosted/single-node/github-app/> · <https://googlecloudplatform.github.io/scion/local/agent-credentials/> · <https://googlecloudplatform.github.io/scion/local/docker-sandbox/>
- **multica.ai**: <https://multica.ai/docs/security-model>
- **openhands.dev**: <https://www.openhands.dev/pricing>
- **vibekanban.com**: <https://vibekanban.com/blog/shutdown>
- **github.com**: <https://github.com/GoogleCloudPlatform/scion> · <https://github.com/OpenHands/OpenHands> · <https://github.com/OpenHands/software-agent-sdk/security/advisories> · <https://github.com/coder/coder> · <https://github.com/coder/agentapi> · <https://github.com/adziendziolD/cocoon> · <https://github.com/open-inspect/background-agents> · <https://github.com/gitseed-dev/gitseed> · <https://github.com/omnigent-ai/omnigent> · <https://github.com/BerriAI/moyai> · <https://github.com/angristan/netclode> · <https://github.com/Abilityai/trinity> · <https://github.com/omnara-ai/omnara> · <https://github.com/coipond/coi> · <https://github.com/newsnowlabs/dockside> · <https://github.com/kelos-dev/kelos> · <https://github.com/Mng-dev-ai/agentrove> · <https://github.com/davidondrej/cloudroom> · <https://github.com/ParadevAI/Paradev> · <https://github.com/yourbuddyconner/valet> · <https://github.com/lambdaclass/tekton> · <https://github.com/getpaseo/paseo> · <https://github.com/pingdotgg/t3code> · <https://github.com/siteboon/claudecodeui> · <https://github.com/stablyai/orca> · <https://github.com/anomalyco/opencode> · <https://github.com/slopus/happy> · <https://github.com/multica-ai/multica> · <https://github.com/paperclipai/paperclip> · <https://github.com/generalaction/emdash> · <https://github.com/nimbalyst/nimbalyst> · <https://github.com/imbue-ai/sculptor> · <https://github.com/smtg-ai/claude-squad> · <https://github.com/mattpocock/sandcastle> · <https://github.com/rivet-dev/agents> · <https://github.com/kagent-dev/kagent> · <https://github.com/Agent-Field/agentfield> · <https://github.com/gastownhall/gastown> · <https://github.com/BloopAI/vibe-kanban> · <https://github.com/dagger/container-use> · <https://github.com/cline/kanban>

### [Tier 3, foundations](findings/03-foundations.md)

- **beam.cloud**: <https://www.beam.cloud/pricing>
- **cloud.morph.so**: <https://cloud.morph.so/web/pricing>
- **daytona.com**: <https://www.daytona.com/blog/updates/daytona-is-going-closed-source>
- **daytona.io**: <https://www.daytona.io/docs/en/secrets.md> · <https://www.daytona.io/docs/en/vpn-connections.md> · <https://www.daytona.io/docs/en/limits.md>
- **developers.cloudflare.com**: <https://developers.cloudflare.com/containers/guides/outbound-traffic/>
- **docker.com**: <https://www.docker.com/legal/docker-subscription-service-agreement/>
- **docs.aws.amazon.com**: <https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/bedrock-agentcore-limits.html> · <https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html>
- **docs.blaxel.ai**: <https://docs.blaxel.ai/Sandboxes/Overview.md>
- **docs.docker.com**: <https://docs.docker.com/sandboxes/> · <https://docs.docker.com/sandboxes-cli/configuration/credentials/secret-sources/> · <https://docs.docker.com/sandboxes/faq/> · <https://docs.docker.com/sandboxes/get-started/> · <https://docs.docker.com/sandboxes-cli/agents/claude-code/#remote-control> · <https://docs.docker.com/sandboxes/local-and-cloud/>
- **docs.e2b.dev**: <https://docs.e2b.dev/secrets/inject.md>
- **docs.fly.io**: <https://docs.fly.io/sprites/concepts/connectors.md> · <https://docs.fly.io/sprites/concepts/claude-linked-billing.md>
- **docs.microsandbox.dev**: <https://docs.microsandbox.dev/sandboxes/secrets.md> · <https://docs.microsandbox.dev/how-to/docker/docker-in-sandbox.md>
- **docs.primeintellect.ai**: <https://docs.primeintellect.ai/sandboxes/overview>
- **docs.runloop.ai**: <https://docs.runloop.ai/docs/transitions/overview>
- **docs.slicervm.com**: <https://docs.slicervm.com/proxy/secret-injection/> · <https://docs.slicervm.com/proxy/overview/>
- **e2b.dev**: <https://e2b.dev/resources/introducing-e2b-embed>
- **exe.dev**: <https://exe.dev/docs.md> · <https://exe.dev/docs/integrations-github.md> · <https://exe.dev/docs/integrations-http-proxy.md> · <https://exe.dev/docs/integrations-llm.md> · <https://exe.dev/docs/integrations-external-connections.md>
- **freestyle.sh**: <https://www.freestyle.sh/pricing>
- **microsandbox.dev**: <https://microsandbox.dev/pricing>
- **modal.com**: <https://modal.com/docs/guide/sandbox-networking>
- **northflank.com**: <https://northflank.com/product/sandboxes>
- **railway.com**: <https://railway.com/pricing>
- **sandboxes.azure.com**: <https://sandboxes.azure.com/docs/sandboxes/>
- **slicervm.com**: <https://slicervm.com/pricing/> · <https://slicervm.com/eula/>
- **superserve.ai**: <https://www.superserve.ai/pricing>
- **together.ai**: <https://www.together.ai/pricing>
- **upstash.com**: <https://upstash.com/pricing/box>
- **vercel.com**: <https://vercel.com/docs/sandbox/concepts/firewall>
- **github.com**: <https://github.com/smol-machines/smolvm> · <https://github.com/smol-machines/smolvm/blob/main/docs/credential-substitution.md> · <https://github.com/smol-machines/smolvm/blob/main/docs/docker-in-machine/README.md> · <https://github.com/superradcompany/microsandbox> · <https://github.com/opensandbox-group/OpenSandbox> · <https://github.com/opensandbox-group/OpenSandbox/blob/main/docs/guides/credential-vault.md> · <https://github.com/opensandbox-group/OpenSandbox/pull/2712> · <https://github.com/e2b-dev/runtime/blob/main/embed/README.md> · <https://github.com/boxlite-ai/boxlite> · <https://github.com/TencentCloud/CubeSandbox> · <https://github.com/trailofbits/coop> · <https://github.com/docker/docs/blob/5103ce13ce3cd0bf242f0bc278d2fe2f50e21e60/content/manuals/sandboxes-cli/agents/claude-code.md> · <https://github.com/docker/docs/blob/5103ce13ce3cd0bf242f0bc278d2fe2f50e21e60/content/manuals/sandboxes-cli/configuration/settings.md> · <https://github.com/docker/docs/blob/5103ce13ce3cd0bf242f0bc278d2fe2f50e21e60/content/manuals/sandboxes-cli/troubleshooting.md> · <https://github.com/ai-openshell/openshell/releases/tag/v0.1.15> · <https://github.com/ai-openshell/openshell/security/advisories> · <https://github.com/nolabs-ai/nono/security/advisories>

### [Tier 4, parts](findings/04-parts.md)

- **aembit.io**: <https://aembit.io/pricing/>
- **code.claude.com**: <https://code.claude.com/docs/en/self-hosted-agent-proxy>
- **deno.com**: <https://deno.com/blog/clawpatrol>
- **docs.getbifrost.ai**: <https://docs.getbifrost.ai/cli-agents/claude-code>
- **docs.litellm.ai**: <https://docs.litellm.ai/docs/tutorials/claude_code_max_subscription>
- **docs.mitmproxy.org**: <https://docs.mitmproxy.org/stable/concepts/options/>
- **infisical.com**: <https://infisical.com/docs/documentation/platform/agent-vault/overview> · <https://infisical.com/docs/self-hosting/ee> · <https://infisical.com/pricing>
- **onecli.sh**: <https://onecli.sh/pricing>
- **tailscale.com**: <https://tailscale.com/docs/aperture/how-to/use-claude-code>
- **twingate.com**: <https://www.twingate.com/pricing>
- **github.com**: <https://github.com/agentgateway/agentgateway> · <https://github.com/agentgateway/agentgateway/blob/main/schema/config.md> · <https://github.com/agentgateway/agentgateway/tree/main/examples/traffic-egress-proxy> · <https://github.com/agentgateway/agentgateway/security/advisories> · <https://github.com/denoland/clawpatrol> · <https://github.com/denoland/clawpatrol/issues/873> · <https://github.com/onecli/onecli> · <https://github.com/paradigmxyz/iron-proxy> · <https://github.com/paradigmxyz/iron-proxy/pull/296> · <https://github.com/cdalar/sandbox-proxy> · <https://github.com/stripe/smokescreen> · <https://github.com/coder/httpjail> · <https://github.com/pipelab-org/pipelock> · <https://github.com/wardgate/wardgate> · <https://github.com/imbue-ai/latchkey> · <https://github.com/earendil-works/gondolin> · <https://github.com/theagentrouter/agent-router> · <https://github.com/gravitational/teleport> · <https://github.com/octelium/octelium> · <https://github.com/octo-sts/app> · <https://github.com/martinbaillie/vault-plugin-secrets-github> · <https://github.com/rknightion/openbao-plugin-secrets-github> · <https://github.com/openabdev/octobroker> · <https://github.com/suzuki-shunsuke/ghtkn> · <https://github.com/wazum/openconnect-proxy> · <https://github.com/passteque/gluetun> · <https://github.com/windtf/wireproxy> · <https://github.com/openziti/ziti> · <https://github.com/fosrl/pangolin> · <https://github.com/docker/mcp-gateway> · <https://github.com/IBM/mcp-context-forge> · <https://github.com/CodesWhat/sockguard> · <https://github.com/wollomatic/socket-proxy>

### [Costs](findings/05-costs.md)

- **developers.openai.com**, container sizes: <https://developers.openai.com/api/docs/guides/agents-api/environments/openai-hosted.md>
- **api-docs.deepseek.com**: <https://api-docs.deepseek.com/quick_start/pricing>
- **aws.amazon.com**: <https://aws.amazon.com/bedrock/agentcore/pricing/>
- **code.claude.com**: <https://code.claude.com/docs/en/costs.md> · <https://code.claude.com/docs/en/claude-code-on-the-web.md> · <https://code.claude.com/docs/en/claude-projects.md>
- **daytona.com**: <https://www.daytona.com/pricing>
- **developers.cloudflare.com**: <https://developers.cloudflare.com/containers/platform/pricing/>
- **docker.com**: <https://www.docker.com/c/sbx-promo/>
- **e2b.dev**: <https://e2b.dev/pricing>
- **exe.dev**: <https://exe.dev/docs/billing/personal.md>
- **fly.io**: <https://fly.io/pricing/>
- **api.frankfurter.app**: <https://api.frankfurter.app/latest?from=EUR&to=USD>, the European Central Bank's rate of 2026-12-31
- **modal.com**: <https://modal.com/pricing>
- **northflank.com**: <https://northflank.com/pricing>
- **platform.claude.com**: <https://platform.claude.com/docs/en/about-claude/api-credits-for-subscribers.md>
- **vercel.com**: <https://vercel.com/docs/sandbox/pricing>

### [Claude Code's cloud](findings/06-claude-cloud.md)

- **anthropic.com**: <https://www.anthropic.com/legal/consumer-terms> · <https://www.anthropic.com/legal/aup>
- **claude.com**: <https://claude.com/docs/claude-tag/admins/add-connections.md> · <https://claude.com/docs/connectors/custom/add-unlisted.md>
- **code.claude.com**: <https://code.claude.com/docs/llms.txt> · <https://code.claude.com/docs/en/claude-code-on-the-web.md> · <https://code.claude.com/docs/en/claude-projects.md> · <https://code.claude.com/docs/en/routines.md> · <https://code.claude.com/docs/en/cloud-environments.md> · <https://code.claude.com/docs/en/artifacts.md> · <https://code.claude.com/docs/en/data-usage.md> · <https://code.claude.com/docs/en/security.md> · <https://code.claude.com/docs/en/github-actions.md> · <https://code.claude.com/docs/en/sub-agents.md> · <https://code.claude.com/docs/en/mcp.md> · <https://code.claude.com/docs/en/permission-modes.md> · <https://code.claude.com/docs/en/hooks.md> · <https://code.claude.com/docs/en/plugins/install.md> · <https://code.claude.com/docs/en/cross-session-messaging.md> · <https://code.claude.com/docs/en/channels.md> · <https://code.claude.com/docs/en/remote-control.md> · <https://code.claude.com/docs/en/self-hosted-environments.md> · <https://code.claude.com/docs/en/agent-sdk/overview.md> · <https://code.claude.com/docs/en/self-hosted-environments-identity.md> · <https://code.claude.com/docs/en/self-hosted-environments-testing.md> · <https://code.claude.com/docs/en/legal-and-compliance.md> · <https://code.claude.com/docs/en/web-quickstart.md> · <https://code.claude.com/docs/en/errors.md>
- **docs.github.com**: <https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/approving-a-pull-request-with-required-reviews>
- **platform.claude.com**: <https://platform.claude.com/docs/en/api/claude-code/routines-fire.md> · <https://platform.claude.com/docs/en/api/ip-addresses.md> · <https://platform.claude.com/docs/en/agents-and-tools/mcp-tunnels/claude-enterprise/overview.md>

### [Roles there](findings/07-claude-cloud-roles.md)

- **code.claude.com**: <https://code.claude.com/docs/en/claude-projects.md> · <https://code.claude.com/docs/en/sub-agents.md> · <https://code.claude.com/docs/en/claude-code-on-the-web.md> · <https://code.claude.com/docs/en/routines.md> · <https://code.claude.com/docs/en/self-hosted-environments-testing.md> · <https://code.claude.com/docs/en/mcp.md> · <https://code.claude.com/docs/en/self-hosted-environments-identity.md> · <https://code.claude.com/docs/en/self-hosted-environments.md> · <https://code.claude.com/docs/en/self-hosted-environments-deploy.md> · <https://code.claude.com/docs/en/remote-control.md> · <https://code.claude.com/docs/en/legal-and-compliance.md>
- **platform.claude.com**: <https://platform.claude.com/docs/en/api/claude-code/routines-fire.md> · <https://platform.claude.com/docs/en/managed-agents/overview.md> · <https://platform.claude.com/docs/en/managed-agents/permission-policies.md> · <https://platform.claude.com/docs/en/managed-agents/github.md> · <https://platform.claude.com/docs/en/managed-agents/webhooks.md> · <https://platform.claude.com/docs/en/managed-agents/self-hosted-sandboxes.md>

### [Scion in depth](findings/09-scion.md)

Read by one agent, without helpers: the repository cloned on 2027-01-01 at commit `ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948` (15:30 -0600), the documentation as its source in `docs-site/` at that commit, the links leading to the published pages. It is some 6 MB, so it was searched, and read in full or nearly so for: concepts, GitHub App, GitHub triggers, agent delegation, Docker Sandboxes, templates, the workstation server. Code read for the token, network mode, limits, message delivery and who may start agents.
Issues searched in both repositories for Docker inside, Sysbox, gVisor, credential proxy, egress, rights by role, limits on sub-agents; all 476 titles of the roadmap fetched, those on these points read. The proposal on Docker inside lies in a third repository, a contributor's fork, and was read after the review had pointed to it; that fork was not searched otherwise. Commits, contributors, releases, advisories and issues by git and GitHub's API that day.

- **The source**: <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/.design/github-app.md> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/.github/SECURITY.md> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/GLOSSARY.md> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/README.md#L175> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/README.md#L96> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/deploy/substrate/README.md> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/harnesses/claude/config.yaml#L95> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/harnesses/claude/home/.claude/settings.json> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/harnesses/claude/home/.claude/settings.json#L20> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/harnesses/pi/config.yaml> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/image-build/scion-base/Dockerfile#L176> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/agent/tmuxdeliver/steps.go#L67> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/hub/github_app_mint.go#L79> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/hub/github_token_delivery.go#L640> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/hub/handlers_agent_create_helpers.go#L2963> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/hub/seed.go#L2387> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/hub/seed.go#L2391> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/runtime/common.go#L1224> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/runtime/common.go#L2557> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/runtime/common.go#L623> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/pkg/store/models.go#L5428> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/resources/platform_skills/scion-agent-manage/SKILL.md> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/scripts/single-node-vm/cloud-init.yaml#L44> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/scripts/single-node-vm/scion-layout.sh#L137>
- **googlecloudplatform.github.io**: <https://googlecloudplatform.github.io/scion/contributing/architecture/> · <https://googlecloudplatform.github.io/scion/contributing/architecture/#runtime> · <https://googlecloudplatform.github.io/scion/hosted/ha/permissions/> · <https://googlecloudplatform.github.io/scion/hosted/ha/permissions/#creation-time-role-ceilings> · <https://googlecloudplatform.github.io/scion/hosted/single-node/overview/> · <https://googlecloudplatform.github.io/scion/hosted/user/github-triggers/> · <https://googlecloudplatform.github.io/scion/hosted/user/github-triggers/#own-app-bot-loop-guard> · <https://googlecloudplatform.github.io/scion/hosted/user/mcp-server/> · <https://googlecloudplatform.github.io/scion/hosted/user/messaging/> · <https://googlecloudplatform.github.io/scion/local/agent-credentials/> · <https://googlecloudplatform.github.io/scion/local/agent-lifecycle/> · <https://googlecloudplatform.github.io/scion/local/docker-sandbox/> · <https://googlecloudplatform.github.io/scion/local/workspace/> · <https://googlecloudplatform.github.io/scion/reference/local-mode-removal/> · <https://googlecloudplatform.github.io/scion/reference/security/> · <https://googlecloudplatform.github.io/scion/reference/server-config/> · <https://googlecloudplatform.github.io/scion/release-notes/v0-6-0-preview-1/>
- **Issues**, Google's repository and the author's fork: <https://github.com/GoogleCloudPlatform/scion/issues/4955> · <https://github.com/GoogleCloudPlatform/scion/issues/5773> · <https://github.com/GoogleCloudPlatform/scion/issues/6699> · <https://github.com/ptone/scion/issues/3560> · <https://github.com/ptone/scion/issues/493> · <https://github.com/ptone/scion/issues/7540>
- **Else**: <https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/approving-a-pull-request-with-required-reviews> · <https://github.com/orgs/scion-frontiers/projects/5/views/2>
- **After review round 1**: <https://github.com/miller79/scion/issues/37> · <https://github.com/miller79/scion/pull/249> · <https://github.com/miller79/scion/pull/261> · <https://github.com/GoogleCloudPlatform/scion/blob/ec47c7cbcaf4a7ceab95ca44012e54e1bc96c948/.design/multi-agent-explore.md#L58>

<a id="central-gateway"></a>
### [Everything through agentgateway](findings/11-central-gateway-design.md)

All accessed 2027-01-02.

- **Standards**: NIST [SP 800-207](https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-207.pdf) · [SP 800-207A](https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-207A.pdf) · [SP 800-204](https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-204.pdf) · MITRE [CWE-291](https://cwe.mitre.org/data/definitions/291.html), [CWE-441](https://cwe.mitre.org/data/definitions/441.html) · [OWASP, microservices security](https://cheatsheetseries.owasp.org/cheatsheets/Microservices_Security_Cheat_Sheet.html)
- **Patterns**: Istio, [ambient mode](https://istio.io/latest/docs/ambient/overview/), [sidecar or ambient](https://istio.io/latest/docs/overview/dataplane-modes/), [ambient security](https://istio.io/latest/blog/2022/ambient-security/) · [Linkerd](https://linkerd.io/2/reference/architecture/) · [Cilium](https://docs.cilium.io/en/stable/network/servicemesh/) · [SPIFFE](https://spiffe.io/docs/latest/spiffe-about/spiffe-concepts/) · [BeyondProd](https://cloud.google.com/docs/security/beyondprod) · Azure, [hub and spoke](https://learn.microsoft.com/en-us/azure/architecture/networking/architecture/hub-spoke), [API gateways](https://learn.microsoft.com/en-us/azure/architecture/microservices/design/gateway) · [microservices.io](https://microservices.io/patterns/apigateway.html)
- **Against logic in the middle**: [Fowler and Lewis](https://martinfowler.com/articles/microservices.html) · [Thoughtworks](https://www.thoughtworks.com/radar/platforms/overambitious-api-gateways) · [Saltzer and Schroeder](https://web.mit.edu/Saltzer/www/publications/protection/Basic.html)
- **agentgateway, documentation**: [introduction](https://agentgateway.dev/docs/standalone/latest/documentation/about/introduction.md) · [HTTP authorization](https://agentgateway.dev/docs/standalone/latest/documentation/configuration/security/authorization/http-authz.md) · [network authorization](https://agentgateway.dev/docs/standalone/latest/documentation/configuration/security/authorization/network-authz.md) · [egress proxy](https://agentgateway.dev/docs/standalone/latest/documentation/configuration/egress-proxy.md) · [gateways](https://agentgateway.dev/docs/standalone/latest/documentation/configuration/gateways.md) · [UDP routes](https://agentgateway.dev/docs/standalone/latest/documentation/configuration/udp-routes.md) · [access logs](https://agentgateway.dev/docs/standalone/latest/documentation/observability/access-logs/view.md) · [trace requests](https://agentgateway.dev/docs/standalone/latest/documentation/operations/trace-requests.md) · [OpenSandbox](https://agentgateway.dev/docs/standalone/latest/integrations/opensandbox.md) · [benchmark](https://agentgateway.dev/blog/2026-08-13-benchmarking-agentgateway-vs-litellm-rust-mode.md)
- **agentgateway, repository**: [source at v1.9.0](https://github.com/agentgateway/agentgateway/tree/v1.9.0) · [advisories](https://github.com/agentgateway/agentgateway/security/advisories) · [releases](https://github.com/agentgateway/agentgateway/releases) · [security policy](https://github.com/agentgateway/agentgateway/blob/v1.9.0/SECURITY.md) · issues [3204](https://github.com/agentgateway/agentgateway/issues/3204), [4583](https://github.com/agentgateway/agentgateway/issues/4583), [4605](https://github.com/agentgateway/agentgateway/issues/4605) · [its foundation](https://aaif.io/blog/agentgateway-joins-aaif-as-an-open-gateway-for-agentic-ai-infrastructure)
- **Docker**: [port publishing](https://docs.docker.com/engine/network/port-publishing/) · [CVE-2024-29018](https://github.com/moby/moby/security/advisories/GHSA-mq39-4gv4-mvpx) · [CVE-2025-54410](https://github.com/moby/moby/security/advisories/GHSA-4vq8-7jfc-9cvp)
- **Ours**, at `e052d4ce`: `spec/`, `src/services/*/spec`, `src/broker/`, lab/026 to 031 and 077 to 086, [compose-stack on identity](../compose-stack/findings/03-identity.md)

<a id="mesh-for-docker"></a>
### [A mesh for Docker?](findings/12-mesh-for-docker.md)

All accessed 2027-01-02. Releases and stars by GitHub's API. Three web searches served to find candidates and the common practice; of their results only what is linked was used. OpenZiti's Docker guide could not be read (403), so its row rests on its repository.

- **Meshes**: Consul, [proxies](https://developer.hashicorp.com/consul/docs/connect/proxy), [intentions](https://developer.hashicorp.com/consul/docs/secure-mesh/intention), [on Docker](https://developer.hashicorp.com/consul/docs/deploy/server/docker), [licence](https://github.com/hashicorp/consul/blob/main/LICENSE), [demo of 2019](https://github.com/nicholasjackson/demo-consul-service-mesh) · Kuma, [Docker guide](https://kuma.io/docs/3.0.x/quickstart/universal-docker-demo/), [architecture](https://kuma.io/docs/3.0.x/introduction/architecture/), [permissions](https://kuma.io/docs/3.0.x/policies/meshtrafficpermission/) · [Istio outside Kubernetes](https://istio.io/latest/docs/ops/deployment/vm-architecture/) · [Linkerd](https://linkerd.io/docs/features/non-kubernetes-workloads/) · [Cilium's requirements](https://docs.cilium.io/en/stable/operations/system_requirements/) · [Traefik Mesh](https://github.com/traefik/mesh)
- **By hand**: [Envoy's example](https://www.envoyproxy.io/docs/envoy/latest/start/sandboxes/double-proxy) · [ghostunnel](https://github.com/ghostunnel/ghostunnel) · [SPIRE on Docker](https://github.com/spiffe/spire/blob/main/doc/plugin_agent_workloadattestor_docker.md)
- **Overlays**: [Tailscale on Docker](https://tailscale.com/docs/features/containers/docker) · [NetBird on Docker](https://docs.netbird.io/get-started/install/docker) · [Nebula](https://github.com/slackhq/nebula) · [OpenZiti](https://github.com/openziti/ziti) · Docker, [Swarm's networks](https://docs.docker.com/engine/swarm/networking/)
- **The common practice**: [Compose networking](https://docs.docker.com/compose/how-tos/networking/) · [OWASP on Docker](https://cheatsheetseries.owasp.org/cheatsheets/Docker_Security_Cheat_Sheet.html) · [Traefik's setup](https://doc.traefik.io/traefik/setup/docker/) · [CNCF survey 2025](https://www.cncf.io/wp-content/uploads/2026/01/CNCF_Annual_Survey_Report_final.pdf)

<a id="zero-trust-agents"></a>
### [Zero trust for agents](findings/13-zero-trust-for-agents.md)

All accessed 2027-01-02. Versions, dates and stars by GitHub's API, drafts by the IETF's datatracker. About a dozen web searches served to find candidates; only what is linked was opened and used. **Could not be read:** the six agencies' guidance at cyber.gov.au and its PDF (no answer, 403), so it rests on the two reports named; NCCoE's project page (403).

- **Sandboxes with a proxy**: OpenShell v0.1.15 (2026-12-30), [architecture](https://docs.nvidia.com/openshell/latest/about/architecture), [runtimes](https://docs.nvidia.com/openshell/latest/how-it-works/sandboxes/runtimes.md), [network rules](https://docs.nvidia.com/openshell/latest/how-it-works/policies/network-rules.md), [authentication](https://docs.nvidia.com/openshell/latest/how-it-works/gateways/authentication.md) · GitHub, [agent firewall](https://github.com/github/gh-aw-firewall) v0.30.7 (2027-01-01) with its [architecture](https://github.com/github/gh-aw-firewall/blob/main/docs/architecture.md), [Agentic Workflows](https://github.github.com/gh-aw/introduction/architecture/) v1.5.7 · Anthropic, [sandbox-runtime](https://github.com/anthropics/sandbox-runtime) v0.0.84 (2026-12-18), [deployment guide](https://code.claude.com/docs/en/agent-sdk/secure-deployment), [on sandboxing](https://www.anthropic.com/research/claude-code-sandboxing) · [Codex's Linux sandbox](https://github.com/openai/codex/blob/main/codex-rs/linux-sandbox/README.md), [its cloud](https://learn.chatgpt.com/docs/environments/cloud-environment) · [Docker Sandboxes](https://docs.docker.com/sandboxes/security/isolation/) · [Cloudflare](https://developers.cloudflare.com/sandbox/sdk/guides/outbound-traffic/) · [Vercel](https://vercel.com/docs/sandbox/concepts/firewall) · E2B, [rules on the way out](https://docs.e2b.dev/network/internet-access), and its [source](https://github.com/e2b-dev/runtime/tree/a5ac7e5234cfa3a20a635e86f87ff7c5106ce321/packages/orchestrator/pkg) at `a5ac7e52` (`tcpfirewall/proxy.go`, `sandbox/map.go`, `sandbox/network/network.go`), found by #622's reviewer · [Daytona](https://www.daytona.io/docs/en/secrets/) · [Modal](https://modal.com/docs/guide/sandbox-networking)
- **Identity**: Google, [Agent Identity](https://docs.cloud.google.com/iam/docs/agent-identity-overview), [Agent Gateway](https://docs.cloud.google.com/gemini/platform/govern/gateways/agent-gateway-overview) · [Entra Agent ID](https://learn.microsoft.com/en-us/entra/agent-id/what-is-microsoft-entra-agent-id) (page of 2026-11-17) · AWS, [who may call the gateway](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-inbound-auth.html) · [Uber](https://www.uber.com/us/en/blog/solving-the-agent-identity-crisis/) · [SPIRE](https://github.com/spiffe/spire) v1.17.0 (2026-12-21) · [RFC 8693](https://datatracker.ietf.org/doc/rfc8693/) · [RFC 9449](https://datatracker.ietf.org/doc/rfc9449/) · drafts: [AIMS](https://datatracker.ietf.org/doc/draft-ietf-wimse-aims/) 01 (2026-11-02), [transaction tokens](https://datatracker.ietf.org/doc/draft-ietf-oauth-transaction-tokens/) 11 (2026-07-30), [identity assertion](https://datatracker.ietf.org/doc/draft-ietf-oauth-identity-assertion-authz-grant/) 06 (2026-10-30), [client ID metadata](https://datatracker.ietf.org/doc/draft-ietf-oauth-client-id-metadata-document/) 03 (2026-11-02) · MCP 2026-07-28, [authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization), [security advice](https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices) · [CSA's survey](https://cloudsecurityalliance.org/press-releases/2026/03/24/more-than-two-thirds-of-organizations-cannot-clearly-distinguish-ai-agent-from-human-actions)
- **Policy**: [AgentCore Policy](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy.html), [released 2026-03-03](https://aws.amazon.com/about-aws/whats-new/2026/03/policy-amazon-bedrock-agentcore-generally-available/) · [AuthZEN 1.0](https://openid.net/specs/authorization-api-1_0.html), final 2026-01-11 · [OPA](https://github.com/open-policy-agent/opa) v1.23.3 · [Cedar](https://github.com/cedar-policy/cedar) v4.16.0 · [OpenFGA](https://github.com/openfga/openfga) v1.23.1
- **Below and at the resource**: [Tetragon](https://github.com/cilium/tetragon) v1.8.0 (2026-10-30), [on Docker](https://tetragon.io/docs/getting-started/install-docker/), [enforcement](https://tetragon.io/docs/getting-started/enforcement/) · [GitHub Apps' tokens](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app) · federation at [OpenAI](https://developers.openai.com/api/docs/guides/workload-identity-federation) and [Anthropic](https://platform.claude.com/docs/en/manage-claude/workload-identity-federation)
- **Narrowing tokens**: [Fly.io](https://docs.fly.io/security/tokens) · [Biscuit](https://www.biscuitsec.org/) · [Tenuo](https://github.com/tenuo-ai/tenuo) v0.3.11 (2026-12-13), its [draft](https://datatracker.ietf.org/doc/draft-niyikiza-oauth-attenuating-agent-tokens/) 02
- **Guidance**: [NIST's tenets](https://www.nist.gov/blogs/cybersecurity-insights/design-tenets-agent-identity-management-systems) (2026-10-27) · Anthropic, [Zero Trust for AI Agents](https://claude.com/resources/articles/zero-trust-for-ai-agents) ([PDF](https://assets.claude.com/4e89a59711a145138bd8edbe7539331abc14ac0b.pdf)) · OWASP, [Top 10 for agentic applications](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/), [cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html), [AISVS C9](https://github.com/OWASP/AISVS/blob/main/1.0/en/0x10-C09-Orchestration-and-Agentic-Action.md) · [CISA's page](https://www.cisa.gov/resources-tools/resources/careful-adoption-agentic-ai-services) of the agencies' guidance, reported by [neo.ai](https://www.neo.ai/blog/agentic-ai-security-harness-joint-guidance) and [Security Boulevard](https://securityboulevard.com/2026/12/agent-harness-security-what-the-updated-five-eyes-agentic-ai-guidance-asks-for/), both vendors' texts
- **agentgateway** at v1.9.0: [`gateway.rs`](https://github.com/agentgateway/agentgateway/blob/v1.9.0/crates/agentgateway/src/proxy/gateway.rs) and [the configuration](https://github.com/agentgateway/agentgateway/blob/v1.9.0/schema/config.md) (listens on IP addresses alone) · [its memory](https://agentgateway.dev/blog/2026-08-13-benchmarking-agentgateway-vs-litellm-rust-mode.md), the maker's figures for v1.4.0 · `lab/090` of pull request #621 at `e2780984`, not merged · [AuthZEN example](https://github.com/agentgateway/agentgateway/tree/v1.9.0/examples/mcp-authzen)

### [The user's answers](findings/08-users-answers.md)

The user's words of 2027-01-01, relayed by the orchestrator that leads the work.

### Our side

The repository at `37e8cca0`: README, `spec/`, `agents/`, `plugins/`, `src/services/credproxy/spec/`, and [existing-projects](../existing-projects/index.md). The token measurement on [Costs](findings/05-costs.md) is from the session records of the run that wrote these pages; they are not kept.

For page 09 the repository at `fa0e4318`, its lines counted there by the rule that the page states. For pages 06 and 07 the repository at `1afcdaf0`, with `drivers/`, `src/services/`, `examples/roles/` and the specs of both orchestrator parts besides.
