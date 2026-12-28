# Requirements of `src/broker`

What `src/broker` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Services

### The services' containers

- **STK-08** The Docker broker shall, for NAME alone and without root's password, bring the stack up with the options of STK-28 (`stack.up`), restart one of its containers (`stack.restart`), say of each of them whether it runs and is ready, since when and from which image, and with which options the stack was brought up, their secrets left out (`stack.status`), give the driver's token (`stack.token`, SEC-125), and export and import what the user has entered (`stack.export`, `stack.import`, CFG-30, CFG-31), acting on the compose file of STK-01 and its containers alone, but for `stack.token`, which reads the token that root's program keeps (STK-29) and does nothing else, and taking nothing for it from the caller but a container's name, those options and what an import holds.
- **STK-18** When install-host.sh is run for a NAME other than the user whom the compose file there is of, install-host.sh shall warn, naming that user, that the machine's Docker broker and the services' stack are NAME's from now on and that the other user's sandbox no longer works, and go on.
