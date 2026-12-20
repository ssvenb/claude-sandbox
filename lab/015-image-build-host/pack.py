"""The build context DIR as a tar (OUT), as layer 2's BrokerDocker.build packs one for image.build:
GNU format, not PAX (Python's default), since docker sniffs stdin for a tar by its first header,
which PAX makes an extended one (src/orchestration/host/sandbox_docker.py, pack). A first run here
with PAX failed exactly so: docker took the tar for a Dockerfile.    pack.py DIR OUT"""
import os
import sys
import tarfile

with tarfile.open(sys.argv[2], "w", format=tarfile.GNU_FORMAT) as tar:
    for name in sorted(os.listdir(sys.argv[1])):
        tar.add(os.path.join(sys.argv[1], name), arcname=name)
