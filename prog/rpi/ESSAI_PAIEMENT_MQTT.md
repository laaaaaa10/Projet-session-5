# Banc T12/T04/T13 — paiement et MQTT, sans moteurs réels

Suite de la PR #11, depuis `main` au commit `d726d91`.
Ce banc ajoute le vrai transport MQTT à l'écran T01, au lecteur T02 optionnellement
réel et au vrai T04. Il réutilise la machine complète T12 et le raccord de service
T13 existants. Il ne modifie aucun fichier des tâches partenaires.

## État de validation

| Élément | Développé | Testé en simulation / réseau local | Testé sur matériel | Application principale |
| --- | --- | --- | --- | --- |
| Écran, RFID, paiement T04 | Assemblage existant réutilisé | Oui, vrai T04/T02, cartes simulées | Banc financier précédent : écran et RFID validés par l'opérateur | Cet assemblage MQTT reste un banc séparé |
| Commandes T13 par MQTT | Vrais transport, client PC et journaux | Mosquitto local ; voir essais ci-dessous | Essai PC ↔ broker du labo ↔ Pi à faire | Console PC `./esa` inchangée |
| Séquence T12 et arbitrage T11/T12 | Machines existantes réutilisées | CAN virtuel, confirmations acceptation puis fin | Aucun mouvement validé par ce banc | Pas d'activation du retrait réel |
| Sortie et clôture T04 | Vrai T04, une seule clôture | Présence simulée puis départ explicitement injecté | Rampe réelle non validée | Libération du modèle de places encore manquante |
| Arrêt / mise hors service / réinitialisation | Raccord T13 existant | Sécurité et réarmement explicitement simulés | Aucune immobilité mécanique prouvée | Producteur réel de sécurité encore requis |

CAN, STM32, IR, moteurs, barrière, radar et imprimante restent simulés, même si
les trois STM32 sont alimentés. Le banc refuse l'ouverture d'un bus autre que
`virtual` et la construction d'une barrière physique. Le RFID réel conserve le
lecteur T02 : une erreur UART/GPIO arrête le lecteur, sans repli simulé.

## Limites à garder visibles

- Le dépôt initial place 10 est une fixture, avec une vraie transaction T04.
  Chaque lancement utilise un **nouveau dossier de test** ; aucun compte actif
  n'est modifié. Les identifiants des cartes modèles existants sont réutilisés.
- Le dépôt interactif est désactivé. Le passage confirmé T03 → billet/barrière →
  T11 reste hors du contrat actuellement couvert par l'adaptateur de service.
- T04 clôture sa transaction et permet ensuite une autre transaction pour cette
  place dans sa propre base. Il ne libère pas le `ModeleStationnement` partagé.
  **Après la clôture, le modèle reste OCCUPEE.** Le banc ne masque pas cette limite :
  le PC reçoit l'anomalie `MODELE_PLACE_NON_LIBERE`. Ce raccord doit être convenu
  avec les propriétaires avant activation complète ; ce n'est pas un échec du
  paiement ou une permission de réoccuper physiquement la place.
- Les états de places publiés au PC proviennent du modèle du banc ; leurs IR sont
  simulés. Le marqueur T13 `service_simule=true` et une anomalie l'indiquent.
- Une intervention simulée permet d'essayer le réarmement. Elle ne résout pas
  une transaction payée puis interrompue. Aucune reprise automatique.
- Le démarrage automatique du Pi demandé pour la version finale reste à faire
  avec l'application définitive. Ce banc ne s'installe pas au démarrage.

## Préparer les deux postes par Git

Télécharger `ESA_T12_MQTT_PAIEMENT.bundle` sur le **PC** dans `~/Downloads`.
Les commandes utilisent des worktrees neufs et ne changent pas les fichiers du
répertoire principal. Si l'un de ces noms existe déjà, conserver son contenu et
utiliser un autre nom ; ne pas forcer sa suppression.

**PC — publier la branche de test :**

```bash
cd ~/Projects/Projet-session-5 &&
git fetch origin &&
git fetch ~/Downloads/ESA_T12_MQTT_PAIEMENT.bundle integration-t12-t13-paiement &&
git worktree add -b integration-t12-t13-paiement ../Projet-session-5-essai-mqtt FETCH_HEAD &&
git -C ../Projet-session-5-essai-mqtt push -u origin integration-t12-t13-paiement
```

**Raspberry Pi — récupérer la branche :**

```bash
cd ~/Projects/Projet-session-5 &&
git fetch origin &&
git worktree add --detach ../Projet-session-5-essai-mqtt origin/integration-t12-t13-paiement
```

Le venv existant doit fournir PyQt6, python-can, paho-mqtt et, avec `--rfid-reel`,
les dépendances du lecteur T02 déjà utilisées dans le banc précédent.

**Raspberry Pi — vérification des imports :**

```bash
~/.venvs/esa-t13/bin/python -c 'import PyQt6, can, paho.mqtt.client, serial, gpiozero, lgpio; print("Imports OK")'
```

## Premier essai PC / Pi

Fermer l'ancien banc et toute autre application Pi utilisant le même préfixe
MQTT ou le lecteur RFID. Garder un seul client Pi ESA sur `esa/Equipe_1`.
L'adresse `10.50.86.13` est celle du broker, pas celle du Pi.

**Raspberry Pi — depuis SSH, affichage sur l'écran Wayland local :**

```bash
cd ~/Projects/Projet-session-5-essai-mqtt &&
XDG_RUNTIME_DIR=/run/user/1000 \
WAYLAND_DISPLAY=wayland-0 \
QT_QPA_PLATFORM=wayland \
ESA_MQTT_HOTE=10.50.86.13 \
ESA_MQTT_PORT=1883 \
ESA_MQTT_PREFIXE=esa/Equipe_1 \
ESA_MQTT_TLS=0 \
~/.venvs/esa-t13/bin/python -B prog/rpi/outils/essai_paiement_mqtt.py --rfid-reel
```

**PC — console approuvée, journal dédié à ce banc :**

```bash
cd ~/Projects/Projet-session-5-essai-mqtt &&
mkdir -p ~/esa-essais &&
ESA_JOURNAL_PC="$HOME/esa-essais/t13-paiement-mqtt.sqlite3" ./esa
```

1. Le Pi affiche **HORS_SERVICE**. Le PC doit recevoir un état à jour et le
   marqueur de simulation. MQTT déconnecté : vérifier le broker avant de continuer.
2. **PC : Remettre en service.** Attendre la réponse finale et l'activation de
   « Récupérer » sur le Pi. « Déposer » reste désactivé dans ce banc.
3. **Pi : Récupérer**, saisir le billet affiché dans le terminal, puis confirmer.
   T12 vérifie les IR simulés ; T04 fige ensuite le montant pour 60 secondes.
4. Présenter Lucia : refus attendu, sans débit partiel. Retirer la carte, puis
   présenter Jason avant l'échéance : paiement intégral. Le montant dépend du
   temps écoulé depuis le lancement ; utiliser celui réellement affiché.
5. Retirer puis représenter Jason : aucun deuxième débit. Les commandes
   `CAN VIRTUEL` progressent jusqu'à **ATTENTE_RETRAIT_MANUEL**, avec **clôtures=0**.
6. Dans le terminal SSH qui lance le banc, saisir `sortie`, puis Entrée. Cette
   action injecte l'absence IR de la rampe **simulée**. Attendre **TERMINE** et
   **clôtures=1**. Le PC doit ensuite voir la transaction `CLOTUREE`.
7. La place logique reste occupée et l'anomalie du raccord manquant apparaît.
   Saisir encore `sortie` : injection refusée, pas de deuxième clôture.
8. Saisir `fin`, ou Ctrl+C. Le chemin du `compte_rendu.jsonl` local est imprimé.
   Conserver le rapport local ; ne pas publier des traces RFID privées dans Git.

Pour essayer entièrement sur PC, retirer `--rfid-reel`, utiliser `--fenetre` et
ne pas définir les variables Wayland. Le panneau séparé propose les cartes
simulées et les injections ; l'interface PC T13 conserve son apparence.

## Autres scénarios — relancer le banc pour chacun

Les mots ci-dessous se saisissent dans le terminal du banc, suivis d'Entrée.
Ils ne sont pas des commandes shell.

| Scénario | Action | Résultat attendu |
| --- | --- | --- |
| Mise hors service avant paiement | Attendre la carte, puis PC : Mettre hors service | Demande annulée, aucun débit/mouvement/clôture ; facturation T04 continue |
| Mise hors service après paiement | Payer, puis PC : Mettre hors service | `MISE_HORS_SERVICE` ; attendre la sortie manuelle ; `sortie` termine puis `HORS_SERVICE` |
| Coupure MQTT pendant la séquence | Après acceptation de la mise hors service différée, saisir `couper` pendant les commandes CAN virtuelles | Ce client MQTT Pi se ferme ; le broker et le Wi-Fi restent intacts ; T12 continue localement |
| Fin pendant la coupure | Attendre `ATTENTE_RETRAIT_MANUEL`, saisir `sortie`, puis `reconnecter` | Clôture unique, resynchronisation du PC, réponse finale de la même demande T13 ; aucun rejeu mécanique |
| Arrêt immédiat | Payer puis PC : Arrêt immédiat | `ARRET_VERROUILLE`, séquence interrompue, aucune clôture ; nouvelles demandes bloquées |
| Réarmement | Après arrêt, essayer Réinitialiser sans intervention ; puis saisir `intervention` et réessayer | Premier refus ; intervention et fin de réarmement simulées, puis **HORS_SERVICE**, aucun redémarrage mécanique |
| Heartbeats absents | Pendant le retrait, saisir `perte-heartbeats` | Verrouillage après le délai existant ; pas de reprise automatique |
| Résultat CAN final absent | Avant de payer, saisir `perte-fin-can` | Acceptation du premier déplacement, aucune étape suivante ; arrêt après 30 s sans fin CAN |

`intervention` est refusée hors `ARRET_VERROUILLE` ; `sortie` est refusée avant
l'attente du départ manuel. Les injections ne remplacent pas les commandes T13
normales du PC. L'arrêt verrouillé n'est jamais effacé par `reconnecter`.

## Essais automatiques reproductibles — PC, sans matériel

Prérequis supplémentaires : exécutable Mosquitto 2.x dans le PATH (ou chemin
fourni par `ESA_TEST_MOSQUITTO`) et les dépendances Python des tests T13.
Les brokers de test écoutent **uniquement 127.0.0.1 sur des ports libres** ;
aucun essai automatique ne se connecte au broker du laboratoire.

```bash
cd ~/Projects/Projet-session-5-essai-mqtt &&
QT_QPA_PLATFORM=offscreen PYTHONPATH=prog/tests:prog/rpi:prog \
~/.venvs/esa-t13/bin/python -B -m unittest test_t12_paiement_mqtt -v
```

Huit scénarios d'intégration avec le vrai client PC, le vrai transport Paho,
Mosquitto, le vrai T04/T02, le vrai travailleur Qt et le CAN virtuel. Une
confirmation CAN manquante est attendue pendant le délai normal de 30 s.
L'absence de Mosquitto fait échouer les tests explicitement ; aucun test ignoré.

Résultats exécutés le **2 décembre 2026** : Python 3.12.16, PyQt6 6.12.1,
python-can 4.6.1, paho-mqtt 2.2.0, Mosquitto 2.0.22 local sans TLS.
**115 tests réussis** : 8 nouveaux scénarios (47,5 s), 99 régressions existantes
et 8 essais réseau T13 exécutés explicitement. Aucun essai matériel du nouveau
banc à cette date. Les huit essais réseau désactivés par défaut ont été relancés
avec `ESA_TEST_BROKER=1` ; ils ont tous réussi.

Régression complémentaire, depuis la même racine (**PC**) :

```bash
ESA_TEST_BROKER=1 QT_QPA_PLATFORM=offscreen PYTHONPATH=prog/tests:prog/rpi:prog \
~/.venvs/esa-t13/bin/python -B -m unittest \
  test_t12_integration_paiement_reel test_t12_service_integration test_t12_service_qt \
  test_t13_service_broker test_t13_broker test_t04_facturation -q
```

## Sources et points d'assemblage

- [Banc financier précédent](ESSAI_INTEGRATION_PAIEMENT.md), PR #11 : essais RFID/écran.
- [T04 livré](T04_FACTURATION.md) et `modules/facturation.py` : API de paiement et clôture.
- [Contrat de clôture](api/mecanique_retrait.py) et `modules/retrait.py` : présence/absence et reçu corrélé.
- [Raccord T12/T13 existant](SERVICE_T12_T13.md), `application/raccordement_service_t13.py`.
- [Services T01](interface/src/hardware/services.py), [travailleur Qt](interface/qt/pont_t02.py).
- [Transport MQTT](../commun/t13/transport.py), [client PC](../pc/client.py).
- `exemples/banc_retrait.py` : simulateur CAN réutilisé ; restitution niveau 1/angle 0,
  puis retour niveau 0/angle 0, comme la séquence T12 existante. Aucun choix de
  convention mécanique réelle n'est modifié par ce banc.
