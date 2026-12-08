# Rampe MB1 — intégration de Sedrick Noiseux

Correctif du 8 décembre 2026, sur `dc49afb6e6322f0864fcf0b7b7baa1ad53224ece`.
T06 et feu : William MacDonald (`ef8fb6c`). Moteurs : Javier Bolduc.

## Résultat matériel et raccordement

Le scan de Sedrick du 8 décembre à 12:49:42 donne une seule correspondance :
**MikroBus 1, I2C 0x20, S0 → P0.3, faisceau coupé = présence**, avec réponse
100 % / 0 % / 100 % pendant vide → bloqué → vide. Le scan MB2 ne trouvait
aucune réponse. Aucun défaut matériel n'est déduit du scan MB2.

Le firmware normal MB1 a ensuite été flashé et testé par Sedrick : états `311`
valides pendant toute la capture, présence à 4,591 s, absence à 8,590 s, puis
transitions supplémentaires à 8,730 / 8,810 / 11,150 / 13,610 s. La capture se
termine par `311 00 06 01` (vide, compteur 6, valide). Ce sont six transitions
observées, pas seulement deux. Sedrick confirme le fonctionnement de cet essai.
Les couleurs du feu ne sont pas mesurables dans cette capture CAN.

| Fonction | Ressource du firmware normal |
| --- | --- |
| PCB-04 de la rampe | MikroBus 1, I2C3, PA8 SCL / PC9 SDA |
| Émetteur | S0, porteuse ≈38 kHz sur PB1 |
| Timer de la porteuse | TIM1 CH3N, PB1 AF1, PSC=1, ARR=2210, CCR3=1105 |
| Récepteur | P0.3 ; porteuse absente = présence |
| Feu vert / rouge | P0.1 / P0.2, sorties actives à zéro |
| Capteurs d'étage | PCB-04 du MikroBus 2, I2C1, inchangés |
| Moteur de montée | TIM3 CH3 / PB0, inchangé |

Le banc de William utilisait TIM3 CH4 sur PB1. La montée de l'application
modifie la période de TIM3 : cette porteuse ne peut donc pas y rester.
Le correctif utilise TIM1 CH3N **sur la même broche PB1**, sans changer les fils.
Les fichiers `t06_pcb04.c`, `t06_rampe.c` et `t06_feu.c` restent identiques.
Les réglages de rotation, de montée, du bras et les calibrations sont conservés.

Le référencement automatique au démarrage est retiré. Le référencement explicite
par opérateur (CAN 0x050 ou bouton bleu) reste disponible. Les moteurs restent
commandables dans ce firmware normal : faire le contrôle IR ci-dessous avec
leur alimentation coupée et l'application fermée.

## Installer sur le PC

**La livraison complète est désormais [VERSION_FINALE.md](../../VERSION_FINALE.md).**
La procédure ci-dessous documente le correctif firmware déjà installé. Ne pas
reflasher ni refaire cet essai pour la seule mise à jour de l'interface finale.

Télécharger `ESA_rampe_MB1_integree.zip` dans `~/Downloads`, puis :

```bash
unzip -o ~/Downloads/ESA_rampe_MB1_integree.zip -d ~/Downloads &&
python3 ~/Downloads/ESA_rampe_MB1_integree/appliquer.py   ~/Projects/Projet-session-5-essai-peripheriques
```

L'installateur reconnaît les sources normales dc49afb6 et les diagnostics MB1/MB2
livrés. Il retire les sources du scanner, sauvegarde les fichiers remplacés et
refuse une version locale inconnue avant toute écriture. `--verifier` vérifie
sans modifier. Il ne touche à aucun fichier de calibration ni aux données du Pi.
Aucun commit ni push n'est réalisé. Le patch unifié fourni part de dc49afb6
sans diagnostic ; utiliser l'installateur si le scanner est présent.

Dans CubeIDE : **stm32_haut → Refresh → Clean → Build → flash du STM32 Haut**.
Vérifier que `Core/Src/porteuse_rampe.c` figure dans la compilation.
Ne pas régénérer depuis CubeMX : le raccordement I2C3/PB1 est configuré en C.
Aucun binaire ARM n'est fourni pour préserver les réglages moteurs locaux.

## Un seul contrôle sur le Pi, sans moteurs

Application fermée, alimentation des moteurs coupée. Garder la rampe vide au
lancement, bloquer le faisceau quelques secondes, puis le libérer une seule fois.

```bash
timeout 20s candump -tz can0,310:7FF,311:7FF &
capture_rampe_pid=$!
sleep 0.2
for i in {1..18}; do
    cansend can0 302#02
    sleep 1
done
wait "$capture_rampe_pid"
```

| Situation | Résultat attendu |
| --- | --- |
| Vide | 0x311 : `00 cc 01`, feu vert |
| Bloqué | 0x310 : `00 01 cc`, feu rouge ; 0x311 valide |
| Vide de nouveau | 0x310 : `00 00 cc`, feu vert ; 0x311 valide |

`cc` est le compteur réel, qui augmente aux transitions. Un court état inconnu
au démarrage est possible ; la validité doit ensuite rester à 1 pendant le test.
L'état invalide continue de provoquer le rouge clignotant et l'arrêt verrouillé
sur le Pi. Aucun capteur n'est contourné. Le scanner 0x7F4/0x7F5 n'est plus actif.

## Application Pi

Le Pi à dc49afb6 savait déjà traiter 0x310/0x311. La livraison finale ajoute
l'interface client sans menu opérateur et l'initialisation sur le PC. Après
installation finale, lancer simplement :

```bash
~/.local/share/esa/demarrer-borne.sh
```

Ce profil active les commandes moteurs et la rampe réelle. Le référencement
est demandé dans la supervision PC ; la barrière se ferme automatiquement
dans cette séquence. Les confirmations de passage sont fournies par l'IR réel.
Après un flash, relancer l'application pour réinitialiser sa réception des
compteurs ; les transactions et paiements persistants ne sont pas supprimés.

## Vérification du correctif

Les tests de la livraison sont listés dans [VALIDATION_FINALE.md](../../VALIDATION_FINALE.md).
Le test de porteuse exécute les vrais HAL TIM/TIMEx/GPIO sur des registres simulés :
PB1 AF1, sortie complémentaire activée, TIM3/TIM5 préservés, porteuse inchangée
quand TIM3 démarre, change de fréquence et s'arrête. La syntaxe C est vérifiée
avec les en-têtes STM32 du projet. Ce n'est pas une mesure de fréquence matérielle.

Mosquitto a été préparé et les parcours Qt/MQTT ont depuis été exécutés avec
succès, en matériel simulé. Aucun build ARM ni essai mécanique de la livraison
finale n'a été exécuté dans cet environnement. Le flash et la validation IR
matérielle proviennent de l'essai fourni par Sedrick ci-dessus.

Sources :
- Scan matériel de Sedrick : `scan-rampe-20261208-124942/resultat.json`.
- [STM32F405/407, DS8626, tableau des fonctions alternatives](https://www.st.com/resource/en/datasheet/stm32f407vg.pdf) : PB1 AF1 = TIM1_CH3N.
- [T06 de William à ef8fb6c](https://github.com/laaaaaa10/Projet-session-5/tree/ef8fb6c970d578f76be5a2ffc1aa0c3def843735/prog/stm32_bas).
- `prog/stm32_haut/Drivers/BSP/StepperMotor/stepper_motor.c` : montée TIM3 CH3/PB0.
