# Security requirements of `plugins/mermaid`

What `plugins/mermaid` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Plugins › mermaid

A diagram is the agent's text, so whatever a prompt injection put into it: the diagram's tab draws it on
the web UI's own origin, which can start sessions and change settings.

- **SEC-83** If a diagram holds HTML, a script, a click handler or a link, then the mermaid plugin's diagram tab (MMD-10) shall run none of it, show any HTML as text, and follow no link of the diagram's.
- **SEC-84** The mermaid plugin's diagram tab shall load nothing for the diagram from an address other than the web UI's own (no script, font, style or image from elsewhere).
