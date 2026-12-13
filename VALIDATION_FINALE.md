# Validation — ESA finale, 8 décembre 2026

Intégration : Sedrick Noiseux. Base `dc49afb6`, T06 de William `ef8fb6c`.

## Preuves matérielles fournies par Sedrick

- Scan MB1 : S0 → P0.3, faisceau coupé = présence, réaction 100 % / 0 % / 100 %.
- Firmware normal MB1 flashé : les `0x311` restent valides pendant vingt secondes.
  Passage en présence à 4,591 s ; retour vide et transitions à 8,590 / 8,730 /
  8,810 s ; nouvelle présence à 11,150 s, absence à 13,610 s. Dernier état
  `311 00 06 01`. Six transitions `310` observées, compteur final 6.
- Aucun nouveau cycle moteur demandé pour préparer la livraison finale.

La capture CAN ne mesure ni la fréquence sur PB1 ni les couleurs physiques du
feu. Le code de feu est celui de William, inchangé. Les moteurs et les autres
périphériques ont fait l'objet des essais antérieurs de Sedrick ; cela ne vaut
pas comme nouveau test matériel du parcours complet avec cette interface finale.

## Validation logicielle exécutée

Tests Python avec PyQt6 et un vrai broker Mosquitto local. Moteurs, CAN matériel,
capteurs et I2C sont remplacés explicitement par des doubles dans les parcours.

**119 tests logiciels distincts réussis.** La campagne initiale comptait 117 tests,
dont deux essais broker désactivés par leur variable d'environnement ; ces deux
essais ont ensuite réussi avec `ESA_TEST_BROKER=1`. Deux cas supplémentaires
(arrêt PC pendant fermeture et commande retardée après arrêt) ont aussi réussi.
Les répétitions de vérification ne sont pas ajoutées à ce total.

- Parcours complet : initialisation demandée par MQTT, fermeture automatique,
  référencement, mise en service, dépôt, paiement unique, retrait et clôture
  par les transitions IR. Aucun menu opérateur ou bouton ARRÊT sur le Pi.
- Arrêt PC pendant la fermeture : aucun Home lancé. IR invalide, perte CAN,
  transactions non résolues et réponses manquantes conservent leurs blocages.
- Confirmation graphique obligatoire, revalidation de la session après le
  dialogue, expiration de l'autorisation, arrêt intervenu depuis sa création,
  déduplication et redémarrage sans rejeu de la commande mécanique.
- Installateurs exécutés avec ressources système simulées : profil final réel,
  autostart client unique, lanceurs shell réellement exécutés, persistance des
  comptes/SQLite/MQTT, refus des fichiers étrangers et réinstallation idempotente.
- Compilation hôte et contrats des moteurs/T06 ; vrais HAL TIM/TIMEx/GPIO
  exécutés sur registres simulés. PB1 AF1/TIM1_CH3N actif, TIM3/TIM5 préservés,
  porteuse indépendante des changements de fréquence du moteur de montée.

Commande reproductible depuis la racine, dans le venv de développement :

```bash
PYTHONPATH=prog:prog/rpi:prog/tests \
QT_QPA_PLATFORM=offscreen ESA_TEST_BROKER=1 \
python -B -m unittest \
  test_borne_rampe_reelle test_borne_moteurs test_rampe_moteurs \
  test_moteurs_reels test_moteurs_haut_compile test_installation_borne \
  test_t12_t06_compile test_rampe_integration_compile test_porteuse_rampe_mb1 \
  test_installation_finale test_interface_client_finale \
  test_initialisation_moteurs_t13 test_t13_service_mqtt test_t13_service \
  test_t13_mqtt test_t13_service_broker
```

Mosquitto doit être dans le PATH ou désigné par `ESA_TEST_MOSQUITTO`.
Le compilateur ARM et les STM32 ne sont pas disponibles dans cet environnement :
aucune prétention de flash ou de validation mécanique à distance.

## Livraison

L'archive contient les sources complètes, un patch sur la base Git, les deux
installateurs finaux et un applicateur avec vérification d'empreintes avant
écriture et sauvegarde. Les calibrations moteurs/servo ne figurent pas parmi
les fichiers que l'applicateur remplace. Les données d'exploitation ne sont
pas incluses dans l'archive et ne sont pas réinitialisées à l'installation.

Huit scénarios de livraison ont réussi : base dc49afb6, scanner MB1, scanner MB2,
ancienne intégration MB1, refus d'une modification inconnue, équivalence du patch,
préparation Git sans ajout des calibrations et contrôle de toutes les empreintes
de l'archive extraite. La vérification sans écriture, la sauvegarde et la
réinstallation idempotente font partie de ces scénarios.

Sources : fichiers de tests cités ci-dessus, capture CAN et rapport de scan
de Sedrick, [raccordement rampe](prog/rpi/INTEGRATION_RAMPE_REELLE.md),
[contrats T13](prog/commun/t13/protocole.py),
[initialisation](prog/rpi/application/initialisation_moteurs_t13.py).
