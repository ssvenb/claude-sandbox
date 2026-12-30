# A virtual machine of the stand-in host: its files on a disk of its own, with Debian's kernel, under QEMU (emulated: this sandbox has no /dev/kvm)
FROM csl2-host AS files
RUN printf 'Acquire::Retries "3";' >/etc/apt/apt.conf.d/80r && apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends linux-image-amd64 initramfs-tools openssh-server && rm -rf /var/lib/apt/lists/* \
 && printf '[Match]\nName=en* eth*\n[Network]\nDHCP=yes\n' >/etc/systemd/network/lab.network && systemctl enable systemd-networkd ssh \
 && echo '/dev/vda / ext4 defaults 0 1' >/etc/fstab && printf 'virtio_blk\nvirtio_pci\nvirtio_net\n' >>/etc/initramfs-tools/modules && update-initramfs -u \
 && ssh-keygen -q -t ed25519 -N '' -f /root/lab && mkdir -p /root/.ssh && cp /root/lab.pub /root/.ssh/authorized_keys

FROM debian:trixie@sha256:a6a49c76a9f57125e5351d1fabd20e68b6ee5a0d4a2346dc95e793f240f081c9
RUN apt-get update && apt-get install -y --no-install-recommends qemu-system-x86 e2fsprogs openssh-client && rm -rf /var/lib/apt/lists/*
COPY --from=files / /files
CMD ["bash", "-c", "set -e; mv /files/root/lab /key; chmod 600 /key; rm -f /files/etc/resolv.conf; echo 'nameserver 10.0.2.3' >/files/etc/resolv.conf; echo box >/files/etc/hostname; printf '127.0.0.1 localhost box\\n%s registry.lab\\n' $(getent hosts registry.lab | cut -d' ' -f1) >/files/etc/hosts; \
 cp /files/boot/vmlinuz-* /vmlinuz; cp /files/boot/initrd.img-* /initrd; mke2fs -q -t ext4 -d /files /disk 14G; \
 exec qemu-system-x86_64 -machine q35 -cpu max -accel tcg,thread=multi -smp 6 -m 5120 -nographic -kernel /vmlinuz -initrd /initrd -append 'root=/dev/vda rw console=ttyS0 systemd.show_status=0' \
 -drive file=/disk,format=raw,if=virtio,cache=unsafe -nic user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:2222-:22"]
