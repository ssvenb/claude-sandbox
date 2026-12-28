# The service client

How everything above the services asks them: the plugin and the agent interface and, through these, the driver interface. It opens a connection to a service as the caller that its token says it is, checks that the
service is the user's own before it sends anything, and gives each service's ops as functions:

| Module in `host/` | Service |
|---|---|
| `client.py` | any of them: the connection, a call, a stream; the tokens this process was handed |
| `sandbox.py`, `helpers.py` | the sandbox service: a run, its container and what its hooks hand it |
| `credentials.py` | the credentials service |
| `plugin_data.py` | the plugin data service |
| `agent.py` | the agent service |
| `credproxy.py`, `provider.py` | the credential proxy: a set of routes served; what a route's provider is given |
| `delegation.py` | the delegation service |
| `poll.py` | the polling service |
| `jobs.py` | a service's jobs, for the executors that take them |

`container/` is the same for a tool in a run's container that asks the delegation service. Where the services are comes from `CLAUDE_SANDBOX_SERVICES` (`name=host:port,…`), else each has its own port of loopback; a service that is
away, or that cannot prove that it is the user's, is an error that says so.

An op that a service declares in its `host/contract.py` is what this client may ask. A change of one concerns all that is built on the client.
