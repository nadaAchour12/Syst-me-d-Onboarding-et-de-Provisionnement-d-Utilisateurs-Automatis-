#!/usr/bin/env bash
U="${1:-asalhi}"
sep() { echo; echo "==================== $* ===================="; }

sep "Compte et groupes de $U"
id "$U"; getent passwd "$U"

sep "Expiration du mot de passe (doit dire 'password must be changed')"
chage -l "$U" | head -3

sep "Repertoire personnel et cle SSH"
ls -ld "/home/$U"
ls -la "/home/$U/.ssh" 2>/dev/null || echo "(pas de cle SSH)"

sep "Quota de $U"
quota -us "$U"

sep "Quotas de tous les utilisateurs / groupes"
repquota -us /home
repquota -gs /home

sep "LVM"
pvs; vgs; lvs; df -h /home

sep "Repertoires partages + ACL"
ls -l /srv/partage
for d in /srv/partage/*; do getfacl -p "$d"; done

sep "Sudoers generes"
ls -l /etc/sudoers.d/
visudo -c
sep "Droits sudo de $U"
sudo -l -U "$U"
