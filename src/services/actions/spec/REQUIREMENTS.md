# Requirements of `src/services/actions`

What the actions service shall do. What holds of more than one component is in [the root's requirements](../../../../spec/REQUIREMENTS.md).

## Actions

- **ACT-01** The actions service shall offer the actions that the enabled plugins and the agents declare, each with its name, what it is for, the JSON schemas of its arguments and its answer, who may ask for it (`agent`, `user`, `driver`), and the code that does it.
- **ACT-02** The actions service shall offer a run's agent, as one MCP server over HTTP, the actions of its grants that name `agent`, and no other.
- **ACT-03** When a driver asks for an action of a project or a run that names `user` or `driver`, the actions service shall do it in the configuration of that project or run.
- **ACT-04** If an action is asked for by somebody whom it does not name or whose grants do not have it, or with arguments that do not match its schema, then the actions service shall refuse it, naming what is wrong, and do nothing.
- **ACT-05** The actions service shall do an action as a job of the plugin that declares it, or, where the action names a driver, hand it to that driver, which has connected for it, each with the run or the project that it is for and the plugin's settings there.
- **ACT-06** If a driver that an action names is not connected within 10 s, or its connection ends before it has answered, then the actions service shall answer `failed`, saying which.
- **ACT-07** An action may take the time that it declares, at most 900 s, and the actions service shall end it then or when the one who asked for it cancels it, and send an MCP client a sign of life every 10 s meanwhile.
- **ACT-08** An action shall take from its arguments nothing that says for which run, project or branch it is done where its caller's run settles that.
- **PLG-60** If two enabled plugins declare an action of one name, then the sessions service shall refuse the run, and the views service say so in the project's view, naming both.
- **ACT-09** When a driver has had an action done, the service client shall ask the views service to call that plugin's sources of the project at once.
