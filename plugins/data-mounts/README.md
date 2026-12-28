# Data mounts

Gives the project a directory of its own at `/data`, the same in each of its sessions, so that files survive from one session to the next.

Switched on per project, in the project's file:

```json
{"plugins": {"data-mounts": {"enabled": true, "readOnly": false}}}
```

With `readOnly` the agent can read `/data` but not change it. A demo's container has it too, always read-only.

**Who can put a file there.** The directory lies in the sandbox's one Docker volume, `claude-sandbox-<your uid>`, which outlives every update and restart, and which a backup of your home does not have.
The agent writes there from inside a session; from the host only root can put a file into it or take one out. As root, this says where the volume lies:

```bash
docker volume inspect -f '{{.Mountpoint}}' claude-sandbox-<uid>
```

**Security.** Each run finds what the agent of any earlier run of the project left there and, unless it is read-only, can change it. Switch it on only where you would let the agent have and change all of it.
