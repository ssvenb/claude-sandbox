# Security requirements of `src/services/delegation`

What `src/services/delegation` shall do for security. What holds of more than one component is in [the root's](../../../../spec/SECURITY.md).

## Plugins › orchestrator

- **ORC-190** If the pull request `merge_pull_request` names has a base other than the orchestrator's integration branch on that project (ORC-180), the repo's default branch among them, then the delegation service shall refuse the request without merging it, taking that branch's name from the orchestrator run's own record on the host, never from the request.
- **ORC-191** The delegation service shall create no branch but an orchestrator's integration branch (ORC-180), at the head commit of the repo's default branch, and shall never move, reset or delete a branch.
- **ORC-192** The delegation service shall hand the orchestrator nothing of the forge's token that `create_branch` and `merge_pull_request` act with: it shall answer with branch names, commits and GitHub's messages alone.
- **ORC-302** The delegation service shall tell the orchestrator driver which run a request is from (ORC-295) by the identity its connection was made with alone (SVC-25), never by anything the request says, and shall let the driver alone take the requests and answer them (SVC-27).
- **SEC-59** If the delegation service's directory (ORC-59) is not the user's own or is a link, then the delegation service shall stop with an error message naming `sudo rm -r` of the directory and exit status 1, without listening there.
