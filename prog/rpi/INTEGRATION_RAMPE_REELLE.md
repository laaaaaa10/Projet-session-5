# Rampe de William intégrée à la borne — Sedrick Noiseux

Version consolidée du 8 décembre 2026. Base : `integration-moteurs-reels`
`aad8a5bd4cb0a5998b25689c7c510930c04fd5b2`. Source T06 : `main`
`ef8fb6c970d578f76be5a2ffc1aa0c3def843735`.

## Contenu

- Détecteur IR, pilote PCB-04 et feu repris **sans modification** de William
  MacDonald. Raccordement dans le projet `stm32_haut` de Javier Bolduc, sur
  MikroBus 2 : I2C1, porteuse TIM2 CH2, émetteur S0, récepteur P0.3.
- DEL physiques automatiques : P0.1 verte si libre, P0.2 rouge si occupé,
  rouge clignotant si inconnu ou invalide. P0.5 à P0.7 restent les entrées d'étage.
- CAN normal et moteurs actifs. Les variantes temporaires de diagnostic et
  le forçage « feu éteint » sont retirés par l'installateur de l'archive.
- Application Pi : `--rampe reelle` raccorde les trames 0x310/0x311 aux parcours
  d'entrée et de retrait. L'IR remplace les confirmations opérateur de passage,
  d'arrivée en sortie et de départ. Les arrêts restent verrouillés après défaut.
- Les fichiers de calibration `parking_high.c` et `stepper_motor.c` sont conservés.
  Les comptes, paiements, stationnements et configurations MQTT sont conservés.

**Limite connue :** les premiers essais utilisaient déjà ces mêmes algorithmes
T06. Cette consolidation remet le firmware et l'application en fonctionnement
normal ; elle ne prouve pas que la détection bloquée constatée sur la maquette
est corrigée. Aucun essai matériel n'a été réalisé par l'assistant.

Intégration et tests : Sedrick Noiseux. T06 : William MacDonald. Moteurs :
Javier Bolduc. Les crédits BSP de Jonathan Marois restent dans leurs fichiers.

## Installation des sources (PC et Pi)

Télécharger l'archive `ESA_rampe_Will_integree.zip` dans `~/Downloads`.
Fermer l'application avant de mettre à jour sa copie sur le Pi.
Depuis chaque ordinateur où les sources doivent être mises à jour :

```bash
cd ~/Projects/Projet-session-5-essai-peripheriques &&
unzip -o ~/Downloads/ESA_rampe_Will_integree.zip -d ~/Downloads &&
python3 ~/Downloads/ESA_rampe_Will_integree/appliquer.py .
```

Le script reconnaît la branche d'origine, le premier correctif de rampe et les
variantes de diagnostic livrées. Il vérifie tous les fichiers avant d'écrire,
refuse une version locale inconnue et sauvegarde les fichiers remplacés dans
le répertoire Git indiqué à la fin. Il est réexécutable. `--verifier` effectue
seulement la vérification. Aucun commit ni push n'est effectué.

Le fichier `0001-rampe-will-integree.patch` est aussi fourni pour une application
classique depuis la base `aad8a5b` sans aucun précédent correctif de rampe.
Utiliser le script ci-dessus si les anciens correctifs sont présents.

### STM32 Haut — sur le PC

Dans CubeIDE : sélectionner **stm32_haut**, rafraîchir le projet, faire
**Project > Clean**, puis **Build** et flasher le STM32 qui commande les moteurs.
Les nouveaux `t06_*.c` sont dans `Core/Src`, inclus par le projet CubeIDE.
Ne pas flasher le projet d'essai `stm32_bas` sur le contrôleur moteur.

Le firmware moteur existant lance son référencement au démarrage : fourche
vide et trajet dégagé au flash/redémarrage. Les anciens diagnostics inhibaient
les moteurs ; cette version remet leur fonctionnement normal.

### Application — sur le Pi

Après application de l'archive dans le dépôt du Pi :

```bash
cd ~/Projects/Projet-session-5-essai-peripheriques &&
python3 prog/rpi/outils/installer_pi.py --sans-systeme --moteurs-reels &&
~/.local/share/esa/demarrer-borne.sh --operateur --rampe reelle
```

Le feu est piloté par le STM32 ; il fonctionne aussi lorsque l'application est
fermée. Dans le panneau Opérateur, la présence et la validité de la rampe viennent
maintenant du CAN. Attendre **IR rampe : LIBRE**, fermer la barrière et référencer
avec la fourche vide. Sur le PC : **Réinitialiser**, puis **Remettre en service**.

Pour le dépôt, attendre l'ouverture de la barrière avant d'avancer la voiture
sur la fourche : libérer le faisceau déclenche le franchissement. Pour le retrait,
attendre l'invitation de l'application avant de retirer la voiture de la sortie.
Aucun bouton de confirmation de passage n'est nécessaire en mode réel.

Une fois le parcours validé sur la maquette, conserver ce mode au démarrage :

```bash
python3 prog/rpi/outils/installer_pi.py --sans-systeme --moteurs-reels --rampe reelle
```

## Validité et reprise

Le Pi demande un état IR chaque seconde. Un état invalide ou vieux d'au moins
1,5 s bloque le parcours. Une resynchronisation complète 0x311 ne remplace pas
un franchissement 0x310 perdu. Le retour d'une lecture fiable ne relance aucun
mouvement. Après reset/flash du STM32, relancer l'application pour repartir
avec les compteurs du contrôleur ; un retrait payé ou interrompu reste enregistré.
La rotation reste estimée par les pas, le bras par le temps ; l'IR ne remplace pas
ces références mécaniques.

## Vérifications

55 tests réussis sur PC : contrats CAN et arrêts, installation durable,
parcours Qt/MQTT avec doubles matériels, algorithmes C T06, pilotes C réels
avec registres simulés pour le partage PCB-04 et syntaxe avec en-têtes STM32.
Les tests de partage couvrent vert/rouge/vert, panne I2C et retour fiable sans
faux franchissement. Aucun binaire ARM fourni : compiler dans CubeIDE pour
conserver les réglages moteurs locaux.

```bash
PYTHONPATH=prog:prog/rpi:prog/tests QT_QPA_PLATFORM=offscreen \
python3 -m unittest test_rampe_moteurs test_borne_rampe_reelle test_borne_moteurs \
test_moteurs_reels test_moteurs_haut_compile test_installation_borne \
test_t12_t06_compile test_rampe_integration_compile
```

Dépendances des tests : gcc, PyQt6, python-can, paho-mqtt, Mosquitto.

Sources :
- [Compte rendu et intégration publiés par William](https://github.com/laaaaaa10/Projet-session-5/blob/ef8fb6c970d578f76be5a2ffc1aa0c3def843735/prog/tests/t06/rampe_pcb09.md).
- [Détecteur et câblage T06](https://github.com/laaaaaa10/Projet-session-5/blob/ef8fb6c970d578f76be5a2ffc1aa0c3def843735/prog/stm32_bas/Core/Inc/t06_rampe.h).
- [Feu automatique T06](https://github.com/laaaaaa10/Projet-session-5/blob/ef8fb6c970d578f76be5a2ffc1aa0c3def843735/prog/stm32_bas/Core/Src/t06_feu.c).

Le banc publié de William utilisait le projet d'essai, MikroBus 1 et le CAN en
loopback. Le raccordement ci-dessus utilise MikroBus 2 et le CAN réel du Haut.
