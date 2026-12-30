**Feasibility:** no assumptions

# Experiments: fixed tags

Run 2026-12-30 on Docker Engine 29.10.2 (overlay2) with Compose 5.8.1 and buildx 0.39.1, inside this sandbox, against a registry of its own (`registry:3`), with two small images of `alpine:3.22`, `svc` and `drv`. **Not the real stack**: that is ASM-94 and ASM-95.
The scripts are shortened to what each step does. The output is verbatim, but for lines on layers and on what Compose is about to do (`Creating`, `Starting`), which are left out.

```bash
R=localhost:5999/o
docker run -d --name ft-reg -p 127.0.0.1:5999:5000 registry:3
mk(){ printf 'FROM alpine:3.22\nLABEL claude-sandbox.host-image=%s\nRUN echo %s >/v\n' "$1" "$2" | docker build -q --provenance=false -t $R/$1:main -; docker push -q $R/$1:main; }
tag(){ docker buildx imagetools create --prefer-index=false -t $R/$1:$2 $R/$1:$3; }
file(){ cat >compose.yml <<E
name: ft
services:
  svc: {image: "$R/svc:$1", command: [sleep, "9999"], init: true, stop_grace_period: 1s}
  drv: {image: "$R/drv:$2", command: [sleep, "9999"], init: true, stop_grace_period: 1s}
E
}
```

<a id="f1"></a>
## F1: another tag for an image, in the registry alone

`mk svc one; mk drv one`, then the tag `v1` with `--prefer-index=false` and `idx` without it.

```
svc:main sha256:f905e1c5b565963978a5026b67c670811c2a49dc1f96be04b2275bd68ef50831 application/vnd.docker.distribution.manifest.v2+json
svc:v1 sha256:f905e1c5b565963978a5026b67c670811c2a49dc1f96be04b2275bd68ef50831 application/vnd.docker.distribution.manifest.v2+json
svc:idx sha256:f5ad6345f5e7c0a31ced3aaedf6305cdbed562e3f0074b347ad4aa5abb560879 application/vnd.docker.distribution.manifest.list.v2+json
```

**Shows:** the digest stays the same with `--prefer-index=false`. Without it the image is wrapped and has another.

<a id="f2"></a>
## F2: an update to the next tag

`mk svc two`, then the tag `v2` for both: `svc` is another image, `drv` the same as in `v1`. The images were removed from the machine. Then `file v1 v1`, `docker compose up -d`, `file v2 v2`, `docker compose up -d`, and that once more.

```
## v1
/ft-svc-1 886bea8ee777 img 3e826ffdf1a7 localhost:5999/o/svc:v1
/ft-drv-1 190819b2089f img 4e381b005400 localhost:5999/o/drv:v1
## v2 (svc another image, drv the same image under a new tag)
 Image localhost:5999/o/drv:v2 Pulled 
 Image localhost:5999/o/svc:v2 Pulled 
 Container ft-drv-1 Recreate 
 Container ft-svc-1 Recreate 
 Container ft-drv-1 Recreated 
 Container ft-svc-1 Recreated 
 Container ft-svc-1 Started 
 Container ft-drv-1 Started 
exit 0
/ft-svc-1 c573563a1cf4 img 7531758ffe09 localhost:5999/o/svc:v2
/ft-drv-1 5421b662cf92 img 4e381b005400 localhost:5999/o/drv:v2
## again
 Container ft-drv-1 Running 
 Container ft-svc-1 Running 
exit 0
```

**Shows:** a new tag is fetched without `--pull`. **`drv` was made anew although its image is the same** (`4e381b005400`): the image's name is part of the hash that Compose compares ([compose-hash]). With nothing new, nothing changes.

<a id="f3"></a>
## F3: the tag overwritten in the registry

`v2` of `svc` moved to a third image, then a plain `docker compose up -d`, and what the container holds.

```
 Container ft-svc-1 Running 
 Container ft-drv-1 Running 
exit 0
two
```

**Shows:** the machine has `v2` and does not ask again.

<a id="f4"></a>
## F4: old images

After the update to `v2`: `docker image prune -f`, then `docker image prune -a -f --filter label=claude-sandbox.host-image`.

```
Total reclaimed space: 0B
IMAGE                     ID             DISK USAGE   CONTENT SIZE   EXTRA
localhost:5999/o/drv:v1   4e381b005400        8.3MB             0B   U    
localhost:5999/o/drv:v2   4e381b005400        8.3MB             0B   U    
localhost:5999/o/svc:v1   3e826ffdf1a7        8.3MB             0B        
localhost:5999/o/svc:v2   7531758ffe09        8.3MB             0B   U    
Deleted Images:
untagged: localhost:5999/o/drv:v1
untagged: localhost:5999/o/svc:v1
```

**Shows:** the plain `prune` leaves an old version, since it has a name. The second removes what no container uses. Our images have that label today (`HOST_LABEL`, `src/orchestration/host/image.py`).

<a id="f5"></a>
## F5: the version in a variable

A project of its own, with `image: "$R/svc:${VERSION:?which version}"`.

```
## none
error while interpolating services.svc.image: required variable VERSION is missing a value: which version
exit 1
## command line alone
localhost:5999/o/svc:v1
error while interpolating services.svc.image: required variable VERSION is missing a value: which version
exit 1 (next command without it)
## .env v1, command line v2, then without
localhost:5999/o/svc:v2
exit 0
localhost:5999/o/svc:v1
```

**Shows:** a version on the command line holds for that command alone. The next one stops, or **brings the version of `.env` back**.

<a id="f6"></a>
## F6: a release that is not there

First F2's project with `svc:v9`. Then F5's with the file's own number in the tag, `svc:11.${VERSION}`, while the registry has only `12.7`.

```
 Image localhost:5999/o/svc:v9 Error manifest for localhost:5999/o/svc:v9 not found: manifest unknown: manifest unknown
Error response from daemon: manifest for localhost:5999/o/svc:v9 not found: manifest unknown: manifest unknown
exit 1
/ft-svc-1 c573563a1cf4 img 7531758ffe09 localhost:5999/o/svc:v2
/ft-drv-1 5421b662cf92 img 4e381b005400 localhost:5999/o/drv:v2
```

```
Error response from daemon: manifest for localhost:5999/o/svc:11.7 not found: manifest unknown: manifest unknown
exit 1
localhost:5999/o/svc:v1
```

**Shows:** the command fails and no container is touched. The message does not say why the release is missing.

<a id="f7"></a>
## F7: a tag and its digest

`image: "$R/drv:v1@sha256:21c4…"`, `up -d` twice. Then all removed, `drv:v1` overwritten in the registry with an image of `svc`, and `up -d` again.

```
 Image localhost:5999/o/drv:v1@sha256:21c487d46456e888893ba2fb957337826be49f1045f5d0302bd6a11b08f6dc33 Pulled 
 Container ft3-drv-1 Started 
 Container ft3-drv-1 Running 
exit 0
localhost:5999/o/drv:v1@sha256:21c487d46456e888893ba2fb957337826be49f1045f5d0302bd6a11b08f6dc33
## tag overwritten, digest stays
exit 0
one
```

**Shows:** Compose takes both together, and Docker goes by the digest: the content is the old one (`one`), whatever the tag names by now.
