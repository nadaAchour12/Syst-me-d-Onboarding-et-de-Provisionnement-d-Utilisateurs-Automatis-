#!/usr/bin/env bash
U="${1:-nhamdi}"
echo "Quota avant :"; quota -us "$U"
echo
echo "On essaie d'ecrire 400 Mo dans /home/$U en tant que $U..."
sudo -u "$U" dd if=/dev/zero of="/home/$U/gros_fichier" bs=1M count=400 status=progress || true
echo
echo "Quota apres (l'ecriture doit avoir ete stoppee a la limite dure) :"; quota -us "$U"
ls -lh "/home/$U/gros_fichier"
rm -f "/home/$U/gros_fichier"
echo "Fichier de test supprime."
