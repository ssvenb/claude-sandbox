# Requirements of `src/broker`

What the Docker broker shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## The Docker broker

- **STK-49** The Docker broker shall carry out the runtime port's operations on Docker for the sessions service, as typed operations and never as a `docker` command line.
- **STK-50** When NAME's `run.sh` connects to the broker's host socket, the Docker broker shall start the CLI driver's program in the CLI's container with the arguments that it is given, carry its terminal or its input and output both ways, and answer with its exit status.
