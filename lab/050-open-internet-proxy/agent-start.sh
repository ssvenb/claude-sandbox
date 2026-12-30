#!/bin/sh
# The sandbox's start script: OpenShell takes proxy variables out of what it starts, so they are set here.
# Kept in a file too, which later `sandbox exec` commands source (they are started by OpenShell, not by this script).
cat > /sandbox/proxy.env <<V
export HTTPS_PROXY=http://host.openshell.internal:3128 HTTP_PROXY=http://host.openshell.internal:3128
export https_proxy=\$HTTPS_PROXY http_proxy=\$HTTP_PROXY
export NO_PROXY=github.com,api.github.com,host.openshell.internal,localhost,127.0.0.1 no_proxy=github.com,api.github.com,host.openshell.internal,localhost,127.0.0.1
V
. /sandbox/proxy.env
"$@"
