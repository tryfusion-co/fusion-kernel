#!/bin/bash
# Boot a linux-image package in QEMU: UEFI firmware -> GRUB on a disk -> this kernel. By hand, on any
# Debian 13; not part of CI. It proves that the kernel starts and loads its signed modules on a plain
# UEFI machine. It says nothing about real network cards: that is the stress run's work.
#
#   tests/boot-qemu.sh linux-image-KREL_KREL_ARCH.deb
#
# Needs: busybox-static cpio kmod xz-utils xorriso mtools grub-common, and for amd64
# qemu-system-x86 ovmf grub-efi-amd64-bin, for arm64 qemu-system-arm qemu-efi-aarch64
# grub-efi-arm64-bin. The GRUB and busybox used are this machine's, so run it on the same architecture.
# With /dev/kvm it takes seconds, without it minutes (BOOT_TIMEOUT, default 900 s).
set -euo pipefail
DEB=$(realpath "$1"); W=$(mktemp -d); trap 'rm -rf "$W"' EXIT
ARCH=$(dpkg-deb -f "$DEB" Architecture); K=$(dpkg-deb -f "$DEB" Package); K=${K#linux-image-}
MODS="virtio_pci virtio_net virtio_scsi nvme igc igb ixgbe i40e mlx5_core xfs btrfs wireguard"
dpkg-deb -x "$DEB" "$W/img"
R=$W/rd; mkdir -p "$R"/{bin,proc,sys,dev,lib/modules/$K}
cp /bin/busybox "$R/bin/"
M=$W/img/lib/modules/$K; [ -d "$M" ] || M=$W/img/usr/lib/modules/$K
cp "$M"/modules.{order,builtin,builtin.modinfo} "$R/lib/modules/$K/"
depmod -b "${M%/lib/modules/*}" "$K"
for m in $MODS; do modprobe -d "${M%/lib/modules/*}" -S "$K" -D "$m"; done | awk '$1 == "insmod" {print $2}' | sort -u | while read -r f; do
  t=$R/lib/modules/$K/${f#*/lib/modules/$K/}; mkdir -p "${t%/*}"
  case $f in *.xz) xz -dc "$f" > "${t%.xz}" ;; *) cp "$f" "$t" ;; esac   # the signature is inside
done
depmod -b "$R" "$K"
cat > "$R/init" <<EOF
#!/bin/busybox sh
/bin/busybox --install -s /bin; export PATH=/bin
mount -t proc p /proc; mount -t sysfs s /sys; mount -t devtmpfs d /dev
echo "@T uname \$(uname -r) \$(uname -m)"
echo "@T efi \$([ -d /sys/firmware/efi ] && echo yes) acpi \$([ -d /sys/firmware/acpi/tables ] && echo yes) cpus \$(nproc)"
for m in $MODS; do modprobe \$m && echo "@T module \$m ok" || echo "@T module \$m FAILED"; done
echo "@T btf \$([ -s /sys/kernel/btf/vmlinux ] && [ -s /sys/kernel/btf/igc ] && echo yes)"
echo "@T igc \$(od -An -v -tx1 /sys/module/igc/notes/.note.gnu.build-id | tr -d ' \n' | cut -c33-)"
n=\$(ls /sys/class/net | grep -v lo | head -1); ip link set \$n up; ip addr add 192.0.2.15/24 dev \$n; sleep 2
echo "@T net \$(ping -c 3 -W 5 192.0.2.2 > /dev/null && echo yes)"
echo "@T taint \$(cat /proc/sys/kernel/tainted)"
echo "@T warnings \$(dmesg | grep -cE 'WARNING:|BUG:|Oops|Call [Tt]race')"
echo "@T end"; sync; poweroff -f
EOF
chmod +x "$R/init"
mkdir -p "$W/iso/boot/grub"
cp "$W/img/boot/vmlinuz-$K" "$W/iso/vmlinuz"
(cd "$R" && find . | cpio -o -H newc --quiet | gzip -1) > "$W/iso/initrd"
case $ARCH in
  amd64) con=ttyS0 Q=(qemu-system-x86_64 -M q35) cpu=max fw=/usr/share/OVMF/OVMF_CODE_4M.fd vars=/usr/share/OVMF/OVMF_VARS_4M.fd ;;
  arm64) con=ttyAMA0 Q=(qemu-system-aarch64 -M "virt,gic-version=3") cpu=neoverse-n1 fw=/usr/share/AAVMF/AAVMF_CODE.no-secboot.fd vars=/usr/share/AAVMF/AAVMF_VARS.fd ;;
  *) echo "boot-qemu: no machine for $ARCH" >&2; exit 2 ;;
esac
[ -e "$fw" ] || fw=${fw/.no-secboot/}
printf 'set timeout=0\nmenuentry k {\n linux /vmlinuz console=%s panic=-1\n initrd /initrd\n}\n' $con > "$W/iso/boot/grub/grub.cfg"
grub-mkrescue -o "$W/boot.iso" "$W/iso" > "$W/mk.log" 2>&1 || { cat "$W/mk.log"; exit 1; }
cp "$vars" "$W/vars.fd"
if [ -w /dev/kvm ]; then cpu=host; Q+=(-accel kvm); else Q+=(-accel "tcg,thread=multi"); fi
timeout "${BOOT_TIMEOUT:-900}" "${Q[@]}" -cpu $cpu -smp 4 -m 2G -display none -serial stdio -monitor none -no-reboot \
  -drive if=pflash,format=raw,readonly=on,file="$fw" -drive if=pflash,format=raw,file="$W/vars.fd" \
  -device virtio-scsi-pci -drive if=none,id=cd,format=raw,readonly=on,file="$W/boot.iso" -device scsi-cd,drive=cd \
  -netdev user,id=n,net=192.0.2.0/24 -device virtio-net-pci,netdev=n,romfile= < /dev/null > "$W/log" 2>&1 || true
tr -d '\r' < "$W/log" | sed -n 's/^.*@\(T [a-z].*\)$/\1/p' | tee "$W/t"
want() { grep -qx -- "T $1" "$W/t" || { echo "boot-qemu: missing: $1"; bad=1; }; }
bad=0; m=x86_64; [ "$ARCH" = amd64 ] || m=aarch64
want "uname $K $m"; want "efi yes acpi yes cpus 4"; for x in $MODS; do want "module $x ok"; done
want "btf yes"; want "net yes"; want "taint 0"; want "warnings 0"; want end
if [ $bad = 1 ]; then tail -40 "$W/log"; exit 1; fi
echo "boot-qemu: $K $ARCH boots"
