# The VM container's image of the lab: QEMU, a tiny guest (Alpine's kernel, busybox, dropbear), Debian's cloud image as a file of a layer (ASM-93), and in /direct that image's own kernel and initrd, for LAB_DIRECT=1.
FROM alpine:3.22@sha256:49340b346798875b5592e5d420241f2f9cfba5f47e62ebb1446a1b34734e898f AS guest
RUN apk add -q linux-virt busybox-static dropbear zstd
COPY init /g/init
RUN cd /g && mkdir -p bin mod lib usr/lib usr/sbin etc root && cp /bin/busybox.static bin/busybox && cp /usr/sbin/dropbear bin/ \
 && for l in $(ldd /usr/sbin/dropbear | grep -oE '/[^ ]+' | sort -u); do mkdir -p ./$(dirname $l); cp -L $l ./$l; done \
 && for m in net/core/failover drivers/net/net_failover drivers/net/virtio_net; do f=$(ls /lib/modules/*/kernel/$m.ko*); cp $f mod/; done && (cd mod; gunzip -q *.gz 2>/dev/null; unzstd -q --rm *.zst 2>/dev/null; true) \
 && echo root::0:0:root:/root:/bin/sh > etc/passwd && echo /bin/sh > etc/shells && chmod 755 init && find . | busybox cpio -o -H newc | gzip -1 > /initrd && cp /boot/vmlinuz-virt /vmlinuz
FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS direct
RUN apt-get update && apt-get install -y --no-install-recommends qemu-utils=1:10.0.* e2fsprogs fdisk && rm -rf /var/lib/apt/lists/*
COPY debian.qcow2 /d.qcow2
RUN mkdir /direct && qemu-img convert -O raw /d.qcow2 /d.raw && at=$(( $(sfdisk -d /d.raw | sed -n 's/^\/d.raw1 : start= *\([0-9]*\),.*/\1/p') * 512 )) \
 && k=$(debugfs -R 'ls -p /boot' "/d.raw?offset=$at" 2>/dev/null | grep -oE 'vmlinuz-[^/]+' | head -1) && debugfs -R "dump /boot/$k /direct/vmlinuz" "/d.raw?offset=$at" && debugfs -R "dump /boot/initrd.img-${k#vmlinuz-} /direct/initrd" "/d.raw?offset=$at" \
 && rm /d.raw && test -s /direct/vmlinuz -a -s /direct/initrd && chmod 444 /direct/*
FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979
RUN apt-get update && apt-get install -y --no-install-recommends qemu-system-x86=1:10.0.* qemu-utils=1:10.0.* genisoimage openssh-client python3 && rm -rf /var/lib/apt/lists/*
COPY --from=guest /vmlinuz /initrd /guest/
COPY --from=direct /direct /direct
COPY debian.qcow2 /base/debian.qcow2
RUN chmod 755 /base && chmod 444 /base/debian.qcow2 /guest/*
