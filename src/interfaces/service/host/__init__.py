"""Layer 4's base, the service client, on YOUR machine: the one way to a service (layer 3) for whatever is
above it: the driver interface, a run's hooks, a job, a process a plugin or an agent starts, a page
command or server of a plugin (REQUIREMENTS.md › Services › The client half). The standard library alone.

    client.py       the service interface's client half: a call, a stream, a caller's token
    sandbox.py      the sandbox service: the sessions, a run, `runtime` and `register_container`
    helpers.py      what a run's hooks hand its sandbox (pass_*, sibling_pass, runtime, …)
    agent.py, credentials.py, credproxy.py, delegation.py, plugin_data.py, poll.py
                    the other services, each its ops as functions and what a run's hook does with them
    provider.py     what a credential proxy's route's provider (an agent's or a plugin's code) is given

What a service and its callers both need (the wire, a contract, names, limits) is the service's, in
layer 3, and imported from there. No service imports anything of this.
"""
