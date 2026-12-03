# Borne — intégration préparée par Sedrick Noiseux pour Edwin

**Adaptation et intégration : Sedrick Noiseux — 2 décembre 2026.**
Base : `main`, commit `4d372d99ed8d70ba09d530ccafc7669881bc8dd3` (« billet », Edwin).
Branche de livraison : `integration-borne-sedrick`.

## Contributions

| Contribution | Auteur |
|---|---|
| Base du firmware Borne, service CAN, T01 luminosité, T05 impression et billet | Edwin Quito |
| T07 : DEL de places, éclairage, configurations des trois nœuds | William MacDonald |
| Squelette du pilote RgbLedChain | Jonathan Marois |
| Complément du pilote RgbLedChain pour T07 | William MacDonald |
| Raccord T01/T05/T07 dans la Borne, supervision, arrêts/réarmement, reprise des réponses, raccord heartbeat Pi, essais et présente livraison | **Sedrick Noiseux** |
| Base de l'application Pi / `services.py` | Javier Bolduc ; autres contributeurs conservés dans Git |
| HAL, CMSIS, fichiers générés | STMicroelectronics et auteurs indiqués dans les fichiers |

Les commentaires « Adaptation et intégration : Sedrick Noiseux » marquent les ajouts.
Les en-têtes de William, Jonathan et ST sont conservés. Le module T07 est copié
localement pour que le projet Borne soit importable seul ; il ne remplace pas le
firmware BAS ou HAUT. La version intégrée doit être flashée **sur la Borne**.

## Ce qui est prêt

| Fonction | Intégration |
|---|---|
| CAN | CAN1 normal, 500 kbit/s, ID standard 11 bits, PD0 RX / PD1 TX. Un seul service et callback RX. Retransmission et récupération bus-off activées. |
| Transport | File RX de 63 trames, file TX de 32 trames, quatre emplacements TX réservés aux messages de supervision. Trames étendues/RTR/DLC invalide rejetées. Arrêt reçu prioritaire, anciennes commandes purgées. Débordement RX ou blocage CAN prolongé : verrou. |
| Heartbeat Borne | `0x043 [compteur, état]` au démarrage puis toutes les 500 ms ; état 1 prêt, 2 demande d'impression/appariement, 3 verrouillé, 4 initialisation T07 impossible. |
| Heartbeat Pi | `modules/heartbeat.py`, raccordé à `Services.demarrer()` et `Services.mettre_a_jour()` ; `0x040` toutes les 500 ms par le CAN déjà partagé. |
| Perte du Pi | Après le premier heartbeat valide, compteur qui ne change plus pendant 1,5 s : abandon de l'impression, verrou, `0x003` puis `0x012`. Retour du heartbeat seul : aucun réarmement. |
| DEL T07 | Places **8–14**, réponses `0x342`. Éclairage du **niveau 1**, réponses `0x351`. Indices impairs = places, pairs = dessous. SPI1 PA5 SCK / PA7 MOSI, 1,3125 MHz (`/64`), sans DMA ; pilote existant en repli bloquant court, délai HAL limité à 10 ms. |
| Impression | USART3 PD8 TX / PB11 RX, 9600 bauds, logique ESC/POS d'Edwin conservée. Réponses `0x230` mises en file ; si elle est pleine, dernier résultat conservé par séquence et repris. Délai UART limité à 3,5 s, avec marge sur les 5 s du Pi même après presque 1 s d'appariement. |
| Arrêts | `0x001..0x004`, DLC 3 : annulent l'appariement et l'UART, refusent les nouvelles impressions et commandes DEL. Témoins jaunes clignotants ; éclairage du dessous conservé. L'UART arrêté ne retire pas ce qui est déjà sur le papier. |
| Réarmement local | `0x050 [seq, 1]` → `0x053 [seq, résultat, motif]`. Heartbeat Pi récent, CAN disponible, T07 initialisé et UART au repos requis. Aucune ancienne impression ni couleur de place n'est rejouée. |
| Boucle principale | Scénarios « bouton bleu = faux Pi » et traces UART bloquantes retirés. ADC, UART, DEL et heartbeat progressent dans la même boucle. |

`CanBorne_Envoyer()` retourne vrai quand la trame a été **copiée dans la file**,
pas quand le Pi l'a reçue. Les réponses de même ID gardent leur ordre. Si une
acceptation d'impression est encore en attente dans T05 lorsque le résultat final
arrive, seul le résultat final est nécessaire : le client Pi l'accepte directement.
Une coupure longue reste une coupure : ces files ne garantissent pas une livraison
dans le délai du Pi lorsque le bus est indisponible.

**Mode de banc :** avant le premier `0x040` valide, l'absence de heartbeat Pi ne
verrouille pas la Borne. Cela permet les outils IR/DEL existants, qui interdisent un
Pi applicatif concurrent. Ce mode ne prouve pas que le Pi est présent. Avec le Pi
principal mis à jour, la surveillance démarre dès son premier heartbeat. Après
avoir arrêté ce Pi, il faut réarmer explicitement ou redémarrer la Borne pour
revenir à un banc neuf. Une trame répétée avec le même compteur ne maintient pas
la liaison artificiellement en vie.

Le réarmement de la Borne est **local** : la validation mécanique et le réarmement
coordonné T13 des autres STM32 restent du ressort de leur propriétaire. Cette
livraison ne fabrique aucune preuve de bras rétracté ou de références moteurs.

## Prise en main pour Edwin

### 1. Récupérer le code sur le PC

Depuis une copie du dépôt sans modifications en cours :

```bash
git fetch origin integration-borne-sedrick
git switch --track origin/integration-borne-sedrick
```

Si la branche existe déjà localement : `git switch integration-borne-sedrick`.
Importer **`prog/stm32_borne`** dans STM32CubeIDE, puis **Project → Clean → Build**.
Les chemins BSP sont présents pour Debug et Release. L'outil en ligne de commande
permet aussi un build reproductible avec GNU Arm Embedded GCC 11 ou plus récent :

```bash
make -C prog/stm32_borne -j4
```

Sorties : `build/stm32_borne.elf`, `.hex`, `.bin`. Flasher seulement la Discovery de
la Borne via ST-LINK. Ce dépôt ne flashe rien automatiquement. Après une
régénération CubeMX, vérifier que les chemins `Drivers/BSP/RgbLedChain`, le
préscaler SPI `/64`, la retransmission CAN et les appels `NoeudBorne_*` sont conservés.

### 2. Mettre les fichiers Pi correspondants à jour

Récupérer la même branche sur le Pi. Les changements Pi concernent uniquement :

- `modules/heartbeat.py` : émetteur ;
- `interface/src/hardware/services.py` : raccord à l'application ;
- `modules/billets.py` : libellé du code d'arrêt `0x0A` ;
- `outils/observer_borne.py` : outil de banc.

Lancer l'application habituelle utilise le nouveau heartbeat. Les outils de banc
se lancent **application Pi arrêtée** ; ne pas lancer deux émetteurs de `0x040`.

### 3. Essais sur un banc Borne isolé

Préparer `can0` à 500 kbit/s selon la configuration habituelle du Pi. Les commandes
ci-dessous supposent `python-can` et `can-utils` déjà installés. Le transceiver,
le GND commun et les terminaisons du bus doivent être ceux du montage validé.
Depuis `prog/rpi`, observer sans envoyer :

```bash
python3 -m outils.observer_borne --duree 10
```

Attendu : `043#...` avec compteur qui avance toutes les 500 ms, `320#...` pour la
luminosité. Absence de heartbeat Borne : sortie de l'outil en erreur.

Pour maintenir un heartbeat Pi de banc pendant les commandes suivantes, dans un
premier terminal :

```bash
python3 -m outils.observer_borne --heartbeat --duree 180
```

Dans un second terminal **sur le Pi** :

```bash
cansend can0 080#01
cansend can0 340#110800400000
cansend can0 340#120E40000000
cansend can0 130#1301101010
```

Attendus : nouvelle `0x320`, `342#110801`, `342#120E01`, `351#130101`.
Vérifier **visuellement** place 8 verte, place 14 rouge et dessous blanc faible.
Un accusé CAN ne prouve pas que la chaîne est branchée.

Imprimer un billet de test (transaction 123456, place 12, 2026-12-02 15:00:00) :

```bash
cansend can0 360#210140E201000C00
cansend can0 361#211A0C020F0000
```

Attendus : `230#210100` puis `230#210200`. Confirmer séparément **papier, texte,
logo et code-barres**. Réenvoyer exactement la même paire dans les 10 s : retour
d'état, **aucun deuxième billet**. `0x230` résultat 2 prouve seulement la fin UART.

Tester l'arrêt en cours d'une **nouvelle** impression, séquence 0x22 :

```bash
cansend can0 360#220141E201000C00
cansend can0 361#221A0C020F0001
cansend can0 004#010600
```

Attendus : résultat d'impression `230#22030A` si l'envoi avait commencé ; heartbeat
Borne état 3 ; nouvelles impressions refusées avec erreur `0x0A`. Si l'arrêt passe
avant la paire, aucun envoi ne doit démarrer. Le papier peut être partiel.

**`0x050` réarme tous les contrôleurs connectés : cet essai est réservé au banc
isolé de la Borne.** Avec le heartbeat de banc encore actif :

```bash
cansend can0 050#3101
```

Attendu : `053#310100`, aucun billet spontané. Envoyer de nouvelles consignes DEL
pour remplacer le jaune d'attente. En arrêtant ensuite l'émetteur de heartbeat,
attendre au moins 1,5 s : `003#040701`, `012#07010200`, état Borne verrouillé.
Relancer un heartbeat ne doit pas réarmer. Pour reprendre le banc, arrêter les
anciens outils puis utiliser une seule instance :

```bash
python3 -m outils.observer_borne --heartbeat --rearmer 50 --banc-isole --duree 180
```

L'outil écoute d'abord 1,1 s et refuse d'émettre s'il voit déjà un heartbeat Pi.
À sa fermeture, la Borne se verrouille de nouveau après 1,5 s : comportement attendu.
Pour l'essai IR/DEL existant avec BAS et Borne : redémarrer la Borne, garder
l'application Pi et l'outil de heartbeat arrêtés, puis lancer
`python3 -m outils.essai_ir_del_guide`. Suivre les prérequis de son README.

## Codes locaux ajoutés

| Trame | Valeur | Sens |
|---|---|---|
| `0x230`, DB2 | `0x0A` | Impression annulée/refusée par arrêt verrouillé |
| `0x053`, DB2 | `0` | Réarmement accepté |
| `0x053`, DB2 | `1` | DLC/action invalide |
| `0x053`, DB2 | `2` | Heartbeat Pi absent ou périmé |
| `0x053`, DB2 | `3` | CAN bloqué ou signalement critique pas encore pris en charge |
| `0x053`, DB2 | `4` | Initialisation T07 échouée |
| `0x053`, DB2 | `5` | UART pas au repos |
| `0x012`, DB1 | `1` | Heartbeat Pi perdu |
| `0x012`, DB1 | `2` | Débordement RX matériel ou logiciel |
| `0x012`, DB1 | `3` | Bus-off ou TX bloqué pendant 1,5 s |
| `0x012`, DB1 | `4` | Initialisation T07 échouée |

## Validation réalisée le 2 décembre 2026

| Vérification | Résultat | Nature |
|---|---|---|
| Firmware complet, HAL/CMSIS réels, assemblage Cortex-M4F et liaison | Réussi, GNU Arm Embedded GCC 12.2.1 | Compilation, pas exécution sur STM32 |
| Nouveau banc `test_borne_integration.py` | 29 tests réussis | Vrai C Borne et clients Python ; HAL simulée |
| T01 existant | 37 tests réussis | Python/Qt, matériel simulé |
| T05 existant | 10 tests réussis | Python/Qt, matériel simulé |
| Raccord T12 existant | 23 tests réussis | Python/Qt, matériel simulé |
| Tests de William exécutés contre la copie T07 Borne | 89/89 vérifications | C avec SPI simulé |
| Flash, bus réel, signaux SPI, papier et capteur | **À réaliser par Edwin sur le banc** | Aucune validation matérielle revendiquée |

Le build final contient 35 076 octets de code/constantes, 144 octets de données
initialisées et 8 680 octets de BSS. Les avertissements du build complet concernent
sept paramètres inutilisés dans les sources HAL/USB d'origine ; aucun dans les
modules ajoutés/modifiés. Le banc C est compilé avec `-Wall -Wextra -Werror`.

Relancer le banc principal depuis la racine du dépôt :

```bash
python3 -m unittest discover -s prog/tests -p test_borne_integration.py -v
```

Les tests Qt exigent les dépendances existantes du projet ; sur un PC sans écran,
utiliser `QT_QPA_PLATFORM=offscreen`. Les tests ne font aucun flash ni accès matériel.

## Sources et filiation

- [Base d'Edwin, commit 4d372d9](https://github.com/laaaaaa10/Projet-session-5/tree/4d372d99ed8d70ba09d530ccafc7669881bc8dd3/prog/stm32_borne).
- [T07 de William et répartition décidée par l'équipe](https://github.com/laaaaaa10/Projet-session-5/blob/4d372d99ed8d70ba09d530ccafc7669881bc8dd3/prog/stm32_bas/Core/Src/t07_del.c).
- [Pilote RgbLedChain et auteurs d'origine](https://github.com/laaaaaa10/Projet-session-5/blob/4d372d99ed8d70ba09d530ccafc7669881bc8dd3/prog/stm32_bas/Drivers/BSP/RgbLedChain/rgb_led_chain.c).
- [Client T05 du Pi](https://github.com/laaaaaa10/Projet-session-5/blob/4d372d99ed8d70ba09d530ccafc7669881bc8dd3/prog/rpi/modules/billets.py).
- Document fourni : **ESA_Protocole_CAN_243-557_A2026_v1.6.docx**, sections surveillance,
  arrêts/réarmement, T07 et T05. La répartition T07 appliquée est celle de l'équipe
  du 25 novembre (Borne = places 8–14 et niveau 1), déjà inscrite dans le code de William.
