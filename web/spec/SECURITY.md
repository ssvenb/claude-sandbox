# Security requirements of `web`

What the pages shall do for security. What holds of more than one component is in [the root's](../../spec/SECURITY.md).

## The pages

- **WEB-77** The pages shall show what comes from an agent, a plugin or a project's view as text or markdown, never as HTML, and make a link only of an `http`, `https` or `mailto` address.
- **SEC-76** The development server shall listen on loopback alone, and refuse a request for `/api` whose `Origin` is not its own.
