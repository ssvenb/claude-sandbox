# Security requirements of `plugins/mermaid`

What the mermaid plugin shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Diagrams in the chat

- **SEC-83** The diagram's tab shall run no script, HTML, click handler or link of a diagram's, and load nothing for it from another address than the web UI's.
