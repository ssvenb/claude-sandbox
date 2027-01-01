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

# The second round: a tag that moves within a minor

Run the same day, after the user's scheme `<major>.<minor>.<bugfix>`, on the same versions, with a registry and a project `ft4` of their own. Both services begin with the image `a` at `1.4.0` and `1.4`; `1.4.1` has another `svc` (`b`), `1.4.2` another `drv` (`c`). `tag` sets the exact tag and moves `1.4`. After each step: the container's ID, its image's name, and what it holds. Lines on layers and on what is about to be done are left out.

```bash
tag(){ docker buildx imagetools create --prefer-index=false -t $R/$1:$2 -t $R/$1:$3 $R/$1:x; }
file(){ printf 'name: ft4\nx-c: &c {command: [sleep, "9999"], init: true, stop_grace_period: 1s%s}\nservices:\n  svc: {<<: *c, image: "%s"}\n  drv: {<<: *c, image: "%s"}\n' "$3" "$1" "$2" >compose.yml; }
```

<a id="f8"></a>
## F8: a new bugfix, and commands that do not fetch it

```
== 1.4.0 out, file names 1.4
svc 7d8490bf5fd6 localhost:5998/o/svc:1.4 holds a
drv c858e42ec650 localhost:5998/o/drv:1.4 holds a
== 1.4.1 out (svc another image): plain up -d
 Container ft4-drv-1 Running 
 Container ft4-svc-1 Running 
exit 0
svc 7d8490bf5fd6 localhost:5998/o/svc:1.4 holds a
drv c858e42ec650 localhost:5998/o/drv:1.4 holds a
== docker restart of both (as at a boot)
svc 7d8490bf5fd6 localhost:5998/o/svc:1.4 holds a
drv c858e42ec650 localhost:5998/o/drv:1.4 holds a
== up -d --pull always
 Container ft4-drv-1 Running 
 Container ft4-svc-1 Recreated 
 Container ft4-svc-1 Started 
exit 0
svc 699640241daf localhost:5998/o/svc:1.4 holds b
drv c858e42ec650 localhost:5998/o/drv:1.4 holds a
```

**Shows:** without a word on pulling, `up -d` and a restart leave the older image. With it only the changed image's container is made anew.

<a id="f9"></a>
## F9: `pull_policy: always` in the file, a plain `up -d`

`1.4.2` is out; `file … ', pull_policy: always'`, then `docker compose up -d`.

```
 Container ft4-svc-1 Running 
 Container ft4-drv-1 Recreated 
 Container ft4-drv-1 Started 
exit 0
svc 699640241daf localhost:5998/o/svc:1.4 holds b
drv 6dd3bffc6001 localhost:5998/o/drv:1.4 holds c
```

**Shows:** the plain command brings the bugfix. The new word in the file made `svc` not anew.

<a id="f10"></a>
## F10: the registry away

```
== registry away, plain up -d, pull_policy always
Error response from daemon: Get "http://localhost:5998/v2/": dial tcp [::1]:5998: connect: connection refused
exit 1
svc 699640241daf localhost:5998/o/svc:1.4 holds b
drv 6dd3bffc6001 localhost:5998/o/drv:1.4 holds c
== registry away, plain up -d --pull missing on the command line
 Container ft4-svc-1 Running 
 Container ft4-drv-1 Running 
exit 0
```

**Shows:** with `pull_policy: always` the command fails without the registry, and touches nothing. `--pull missing` on the command line goes before the file.

<a id="f11"></a>
## F11: `1.4` with a digest

The file names `svc:1.4@sha256:4c02…`, the digest of `1.4.0`, while `1.4` is at `1.4.2`. `up -d --pull always`:

```
 Image localhost:5998/o/svc:1.4@sha256:4c021eaae82a5d0efc4f0f24f04bcb12807c3837cf4cefc71888f4ae02dbe818 Pulled 
 Container ft4-svc-1 Recreated 
exit 0
svc 06694afa9e36 localhost:5998/o/svc:1.4@sha256:4c021eaae82a5d0efc4f0f24f04bcb12807c3837cf4cefc71888f4ae02dbe818 holds a
```

**Shows:** the digest decides. The bugfixes since do not arrive, not even with `--pull always`.

<a id="f12"></a>
## F12: a second file that pins one image

The file names `1.4` again; `pin.yml` has `svc:1.4.1@sha256:369a…`. `docker compose -f compose.yml -f pin.yml up -d --pull always`:

```
 Container ft4-drv-1 Running 
 Container ft4-svc-1 Recreated 
svc 007dfd5d9450 localhost:5998/o/svc:1.4.1@sha256:369ac9ab504f051b2a8b2d684922e2212efc5b54e44383f7dbfdedf16ac2e019 holds b
drv 6dd3bffc6001 localhost:5998/o/drv:1.4 holds c
```

**Shows:** a second file holds an image at an exact version, for the commands that name it.
