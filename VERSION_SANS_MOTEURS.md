# ESA — version sans moteurs, 3 décembre 2026

Adaptation, intégration et installation : **Sedrick Noiseux**.
Les auteurs des modules d'origine sont conservés dans les sources.

Cette version réunit `main` (dont l'intégration Borne appliquée au STM32)
et `integration-t12-peripheriques`. Elle conserve le parcours intégré testé
sur le montage, avec **barrière réelle**, ascenseur et bras **simulés**.
Les essais moteurs viendront seulement après validation du redémarrage du Pi.

## Données et MQTT

Le Raspberry Pi conserve les comptes, soldes, paiements et transactions dans
`~/.local/share/esa/borne-sans-moteurs/` (ou sous `XDG_DATA_HOME`).
Les données restent en dehors des versions de l'application : une réinstallation
ne les remplace pas. Les fichiers ne doivent pas être édités séparément.

MQTT transmet les états et les commandes entre le Pi et le PC. Le broker du
cours n'est pas la base de référence de la borne. Les consignes sont explicites :

- [Énoncé général ESA v1.3](https://chatgpt.com/library?file_id=libfile_fde3_f-dd526ff11b7081918b31629458cf4676_cbe6ad3528f08191af91018d1e714e05&account_id=personal), sections 2, 7 et 10.
- [Interface T13](https://chatgpt.com/library?file_id=libfile_fde3_f-09ca40cfe678819181e979db60e74858_cbe6ad3528f08191af91018d1e714e05&account_id=personal), sections 12.1 et 12.6.
- Stockage existant : `prog/rpi/stockage/comptes_csv.py` et `prog/rpi/modules/facturation.py`.

Au redémarrage, les véhicules dont le dépôt est terminé retrouvent leur place
logique occupée et leur billet. La durée de stationnement continue depuis le
dépôt initial. Les présences IR sont relues : une ancienne mesure n'est jamais
considérée comme une mesure actuelle.

Un dépôt, paiement ou retrait interrompu est conservé et bloque les nouvelles
opérations. Il faut vérifier la voiture et les journaux avant de résoudre
l'incident. Ni le redémarrage ni « Réinitialiser » ne remboursent, n'effacent ou
ne rejouent une transaction. Cette version ne fournit pas d'outil de résolution
automatique des transactions interrompues.

## Installer sur le Pi

Fermer l'application actuelle. Dans le dossier de cette version :

```bash
bash installer-pi.sh
```

L'installateur :

1. Réutilise `~/.venvs/esa-t13` si ses dépendances sont disponibles; sinon les installe.
2. Copie le logiciel dans un dossier de version et conserve les données existantes.
3. Conserve `~/.config/esa/pi-mqtt.json`. En son absence : broker `10.50.86.13`,
   port `1883`, préfixe `esa/Equipe_1`, TLS désactivé comme sur le banc testé.
4. Configure `can0` à 500 kbit/s au démarrage. Un bus déjà actif au bon débit
   reste intact; un bus actif au mauvais débit provoque un refus.
5. Active la connexion automatique au bureau de Raspberry Pi OS et le lancement
   d'ESA dans cette session. L'application tourne comme `etudiant`, sans sudo.
6. Conserve les anciennes versions du logiciel et ne redémarre pas le Pi.

Les droits sudo servent à la configuration système. L'installateur ne modifie
pas l'overlay SPI, la fréquence de l'oscillateur MCP2515 ou le firmware STM32 :
le matériel est celui qui a déjà fonctionné pendant les essais.

Puis, lorsque la borne est libre :

```bash
sudo reboot
```

**Première installation :** si aucun stockage durable n'existe, les comptes
partent du modèle du dépôt (Jason et Lucia). Les anciens dossiers d'essai ne
sont pas sélectionnés automatiquement : plusieurs historiques indépendants
peuvent exister. Pour reprendre une session précise **déjà fermée**, utiliser :

```bash
bash installer-pi.sh --importer-session "$HOME/esa-essais/NOM_DU_DOSSIER"
```

Remplacer `NOM_DU_DOSSIER` par le dossier affiché par le banc. L'import copie
les comptes et tous les journaux ensemble, préserve la source et refuse
d'écraser des données durables déjà présentes. Un dépôt ancien dont la fin
n'est pas attestée dans les traces reste à examiner.

## Utilisation

Au démarrage : application plein écran, **HORS_SERVICE**, aucun mouvement
automatique de barrière. Si une opération a été interrompue, **ARRET_VERROUILLE**.

Le panneau « Simulation / opérateur » est intégré à la fenêtre. Il reste
accessible au tactile et avec F12. Il remplace la fenêtre qui passait derrière
l'application pendant les essais.

Pour un démarrage normal : vérifier la zone, utiliser **Fermer la barrière**,
constater sa fermeture, puis **Remettre en service** depuis le PC. Les boutons
SIMULER entrée / franchissement / départ ne remplacent que l'IR de rampe non
livré. Déplacer les voitures à la main pendant les mouvements d'ascenseur et
de bras simulés, comme pendant l'essai intégré.

Le PC utilise toujours `./esa`. La perte de MQTT n'efface aucune donnée et
n'interrompt pas la progression locale; le PC se resynchronise à la reconnexion.

Pour relancer manuellement la version installée :

```bash
~/.local/share/esa/demarrer-borne.sh --operateur
```

Pour retirer seulement le lancement automatique :

```bash
~/.local/share/esa/demarrer-borne.sh --retirer-demarrage
```

Les comptes restent présents. La connexion automatique au bureau et le service
CAN restent configurés. Pour revenir à une connexion avec mot de passe :
`sudo raspi-config`, options système / connexion automatique.

Les traces par exécution sont dans `~/esa-essais/`. Les journaux financiers
restent dans le dossier durable. Pour une sauvegarde, fermer l'application puis
copier **le dossier durable complet**.

## Validation et limites

| Élément | État |
| --- | --- |
| Heartbeats des trois STM32, 14 IR et DEL de places, éclairage, luminosité, imprimante, RFID, scanner, radar, supervision | Essais matériels rapportés par Sedrick dans la conversation |
| Parcours intégré dépôt, paiement, retrait et libération | Rapporté fonctionnel avec moteurs et IR de rampe simulés |
| Dépôt avec barrière réelle | Rapporté fonctionnel après l'essai intégré |
| Conservation après relancement, import et installateur | Essais logiciels automatisés; voir `VALIDATION_SANS_MOTEURS.md` |
| Démarrage automatique après mise sous tension du Pi | À confirmer sur le Pi après installation |
| Ascenseur, rotation et bras réels | Pas validés, commandes physiques interdites dans ce profil |
| IR de rampe réel | Simulé dans ce profil, pas validé physiquement |

Le redémarrage logiciel ne constitue pas un test de coupure d'alimentation de
la carte SD. La position de la barrière est estimée par temporisation, sans
capteur de fin de course. Le profil ne transmet aucun heartbeat Pi, réarmement
ni commande moteur sur le CAN physique; la barrière reste la seule mécanique
réelle autorisée.

Les prochains essais matériels se limitent au redémarrage et à la reprise des
données : stationner une voiture, fermer proprement et redémarrer le Pi, vérifier
le même billet et le même solde depuis le PC, puis réaliser son retrait. Les
essais moteurs constituent une étape ultérieure distincte.

Références d'installation : [documentation Raspberry Pi OS](https://www.raspberrypi.com/documentation/computers/configuration.html),
[outil officiel raspi-config](https://github.com/RPi-Distro/raspi-config/blob/trixie/raspi-config),
[autostart Raspberry Pi OS](https://forums.raspberrypi.com/viewtopic.php?f=66&t=294014).
