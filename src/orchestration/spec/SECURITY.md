# Security requirements of `src/orchestration`

What `src/orchestration` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Runtime port

- **SEC-92** The runtime port shall take every value of a workload's environment as a secret: it and its backend shall put none on a command line or in a line of their diagnostics.

## Storage port

- **SEC-95** The storage port and its backend shall take every item's content as a secret: they shall put none of it in an error message or a line of their diagnostics, which name an item only by its collection, its key and the name or path of its file, and a directory on the way to it by its name or path (SEC-94), none of which is content.
