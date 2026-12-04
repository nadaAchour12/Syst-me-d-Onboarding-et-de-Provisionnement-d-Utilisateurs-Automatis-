#!/usr/bin/env bash
# ==========================================================================
# setup_lvm_quota.sh - Prepare le stockage de /home :
#   1. installe les paquets (lvm2, quota, acl)
#   2. cree un volume LVM sur un disque dedie (ex : /dev/sdb)
#   3. y copie le /home existant puis le monte sur /home
#      avec les options usrquota,grpquota (+ ACL)
#   4. initialise et active les quotas
# ==========================================================================
set -euo pipefail

DISK="${1:-}"
LV_SIZE="${2:-}"
VG="vg_entreprise"
LV="lv_home"
MOUNT="/home"
TMP_MNT="/mnt/newhome"

die()  { echo -e "\e[31m[ERREUR]\e[0m $*" >&2; exit 1; }
info() { echo -e "\e[32m[INFO]\e[0m $*"; }

[[ $EUID -eq 0 ]] || die "Lancer avec sudo."
[[ -n "$DISK" ]] || die "Usage : sudo $0 /dev/sdX [taille]  (voir 'lsblk')"
[[ -b "$DISK" ]] || die "$DISK n'est pas un disque (verifier avec 'lsblk')"

# Securite : refuser un disque qui contient deja des partitions montees
if lsblk -no MOUNTPOINT "$DISK" | grep -q '[^[:space:]]'; then
    die "$DISK contient des partitions montees : ce n'est pas le disque vide ajoute !"
fi

info "1/6 Installation des paquets"
apt-get update -qq
apt-get install -y lvm2 quota acl rsync >/dev/null
apt-get install -y "linux-modules-extra-$(uname -r)" >/dev/null 2>&1 || true
modprobe quota_v2 2>/dev/null || true

echo
read -rp "ATTENTION : toutes les donnees de $DISK seront effacees. Continuer ? [oui/N] " ok
[[ "$ok" == "oui" ]] || die "Annule."

info "2/6 Creation LVM : PV -> VG ($VG) -> LV ($LV)"
if ! vgs "$VG" &>/dev/null; then
    pvcreate -ff -y "$DISK"
    vgcreate "$VG" "$DISK"
fi
if ! lvs "$VG/$LV" &>/dev/null; then
    if [[ -n "$LV_SIZE" ]]; then
        lvcreate -y -L "$LV_SIZE" -n "$LV" "$VG"
    else
        lvcreate -y -l 90%VG -n "$LV" "$VG"
    fi
fi
DEV="/dev/$VG/$LV"
pvs; vgs; lvs

info "3/6 Formatage ext4 de $DEV"
if ! blkid "$DEV" | grep -q ext4; then
    mkfs.ext4 -q -L home_lvm "$DEV"
fi

info "4/6 Copie du /home actuel vers le nouveau volume"
mkdir -p "$TMP_MNT"
mount "$DEV" "$TMP_MNT"
rsync -aAXH "$MOUNT"/ "$TMP_MNT"/
umount "$TMP_MNT"

info "5/6 Montage permanent sur $MOUNT avec usrquota,grpquota (fstab)"
UUID=$(blkid -s UUID -o value "$DEV")
cp /etc/fstab "/etc/fstab.bak.$(date +%Y%m%d%H%M%S)"
sed -i "\| $MOUNT |d" /etc/fstab   # supprime une ancienne ligne /home s'il y en a une
echo "UUID=$UUID  $MOUNT  ext4  defaults,usrquota,grpquota,acl  0  2" >> /etc/fstab
systemctl daemon-reload 2>/dev/null || true
mount "$MOUNT"
findmnt "$MOUNT"

info "6/6 Initialisation et activation des quotas"
quotaoff "$MOUNT" 2>/dev/null || true
quotacheck -cugm "$MOUNT"          # cree aquota.user et aquota.group
quotaon -v "$MOUNT"
quotaon -p "$MOUNT"

info "Termine. /home est maintenant sur LVM avec quotas actifs."
echo "  - Verifier : df -h /home ; lvs ; repquota -us /home"
echo "  - Agrandir plus tard : lvextend -r -L +1G $DEV"
