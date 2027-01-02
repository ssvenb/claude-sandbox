# The stand of the Envoy experiments

No experiment of its own: what 096 uses and the ones after it are to use. [stand.sh](stand.sh) makes the networks as the Docker broker does, one Envoy (v1.40.2 by digest) and the stand-ins; [svc.py](svc.py) is a service that says what it saw; [Dockerfile](Dockerfile) is the image of services and clients, with Debian's packages unpinned.
