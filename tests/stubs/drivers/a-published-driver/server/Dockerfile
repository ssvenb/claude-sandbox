FROM scratch AS pages
RUN --mount=type=bind,source=certificates,target=/certificates true
FROM scratch
COPY server.conf /
