# Security requirements of `web`

What `web` shall do for security. What holds of more than one component is in [the root's](../../spec/SECURITY.md).

## Authentications › Authentication types

- **AUTH-13** The web UI shall send the page a field of an authentication's entry that holds a value only as `(saved, not shown)`, never its value, unless the entry's own `type` is one that a manifest declares and that type has the field and does not list it in `secrets`: a field that its type does not have, and every field of an entry whose type nobody declares, counts as a secret.

## Web UI › Installation and launch

- **SEC-85** The web pages shall load a plugin web part's dependencies (WEB-289) from the web UI's own address alone, bundled with the pages at build time, and never from another address at run time.

## Web UI › Development server

- **WEB-119** The development server shall listen on loopback only (reach it from elsewhere through an SSH tunnel).
- **WEB-145** The development server shall have no login.
- **SEC-76** If a request for `/api` or `/plugins` reaches the development server with an `Origin` other than the development server's own, then the development server shall refuse it without passing it on to the web UI server.
