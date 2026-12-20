# claude-sandbox-host:name, the host-side container's stand-in: no RUN step (a remapped build
# container cannot start in this nested sandbox), only the heartbeat program.
ARG BASE
FROM ${BASE}
COPY heartbeat.py /heartbeat.py
CMD ["python3", "/heartbeat.py"]
