# VS Code's own container (vscode.py): VS Code's standalone CLI and the server it serves, both of a
# fixed release and checked against their SHA-256, so it runs with no network. Python for
# vscode.py's settings. Nothing of the agent's, no credentials.
# To move to another release: its commit and the hashes from
# https://update.code.visualstudio.com/api/versions/commit:<commit>/<cli-alpine-x64|server-linux-x64-web|…>/stable
FROM debian:bookworm-slim
# VS Code 1.149.0
ENV VSCODE_COMMIT=fd90a6deb021003d28f232fd2199a70348aa3d28
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git python3 \
    && rm -rf /var/lib/apt/lists/* \
    && case "$(dpkg --print-architecture)" in \
         amd64) cli=cli_alpine_x64 server=server-linux-x64-web \
                cli_sha=d342509f67386acc0a02877f382ea780f43934cb2510dd72cdea09512562f04a \
                server_sha=189fa59b447fdea26f9764fb6511ef173ce512046eb15d38f3651f1c5715c306 ;; \
         arm64) cli=cli_alpine_arm64 server=server-linux-arm64-web \
                cli_sha=e8ef83b03dd5384ad3e4ad04026dc53c72e59afa5533b817028b3541da94179f \
                server_sha=b960b0e8ffb44c46727a3ff89159a51784267ee44485baa21686504a4c95ebe5 ;; \
         *) echo "no VS Code server for $(dpkg --print-architecture)" >&2; exit 1 ;; \
       esac \
    && url=https://vscode.download.prss.microsoft.com/dbazure/download/stable/$VSCODE_COMMIT \
    && curl -fsSL -o /tmp/cli.tar.gz "$url/vscode_${cli}_cli.tar.gz" \
    && curl -fsSL -o /tmp/server.tar.gz "$url/vscode-$server.tar.gz" \
    && printf '%s  %s\n' "$cli_sha" /tmp/cli.tar.gz "$server_sha" /tmp/server.tar.gz | sha256sum -c - \
    && tar -xzf /tmp/cli.tar.gz -C /usr/local/bin code \
    # Where `code serve-web --cli-data-dir /opt/vscode-cli` looks for the server of this commit.
    && mkdir -p /opt/vscode-cli/serve-web/$VSCODE_COMMIT \
    && tar -xzf /tmp/server.tar.gz --strip-components=1 -C /opt/vscode-cli/serve-web/$VSCODE_COMMIT \
    && rm /tmp/cli.tar.gz /tmp/server.tar.gz \
    # The CLI keeps its locks and key there: writable, in each container's own layer.
    && chmod -R go-w /opt/vscode-cli && chmod 1777 /opt/vscode-cli /opt/vscode-cli/serve-web
