#!/bin/sh
# Build-time install, after every other plugin's: the Node and the packages, the project's own (install.sh).
exec sh "$(dirname "$0")/install.sh" extras
