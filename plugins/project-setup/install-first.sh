#!/bin/sh
# Build-time install, before every other plugin's: the recipes, heavy and shared by most projects (install.sh).
exec sh "$(dirname "$0")/install.sh" tools
