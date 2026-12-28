# Security requirements of `agents/deepseek`

What `agents/deepseek` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Agents › deepseek

- **AGT-65** The deepseek agent shall keep its API key on the host, behind the [credential proxy](../../../src/services/credproxy/spec/ARCHITECTURE.md#the-credential-proxy): no part of the key shall enter the container.
- **SEC-145** The deepseek agent's `models` command shall ask for the models at `/models` under the profile's `apiUrl` alone, and send the key nowhere else.
