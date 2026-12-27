# The web server's image, claude-sandbox-web-server (ARCHITECTURE.md › The web server's image): the web pages, and nginx, which hands them out and passes
# everything else on to the web driver. Its context is laid out by stack.py beside this file, never the checkout itself: checkout/ (what the pages are built from,
# where the checkout has it), nginx.conf, page-policy.txt, commit and certificates/ (the host's authorities). Nothing of the user, the host or the stack's options is in the image.
FROM node:24-trixie-slim@sha256:fc3d17e5f2086c620cceb5410af6a7b1e44e6e3079865fbd991101784c896fe6 AS pages
COPY checkout/ /checkout/
WORKDIR /checkout/web
# The host's authorities, by which npm reaches its registry behind a proxy that opens TLS, are mounted for this one step: no layer has them, of this stage either.
RUN --mount=type=cache,target=/root/.npm --mount=type=bind,source=certificates,target=/certificates \
    if [ -s /certificates/host.crt ]; then export NODE_EXTRA_CA_CERTS=/certificates/host.crt; fi; \
    npm ci --no-audit --no-fund && npm run build

FROM nginx:1.30-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce
COPY nginx.conf page-policy.txt /etc/nginx/
RUN sed -i "s|@PAGE_POLICY@|$(cat /etc/nginx/page-policy.txt)|" /etc/nginx/nginx.conf && rm /etc/nginx/page-policy.txt
COPY --from=pages /checkout/web/dist /srv/pages
COPY commit /srv/commit
# None of the image's own start: it writes to /etc/nginx, which is read-only.
ENTRYPOINT ["nginx"]
CMD ["-g", "daemon off;"]
