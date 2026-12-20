#!/bin/sh
# (a) the entrypoint appends the uid's entry to /etc/passwd at start, then runs the command.
grep -q "^[^:]*:x:$(id -u):" /etc/passwd || echo "user:x:$(id -u):$(id -g)::$HOME:/bin/sh" >> /etc/passwd \
  || echo "  entrypoint: cannot write /etc/passwd"
exec "$@"
