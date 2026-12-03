# Conserver la cause initiale des arrêts moteurs

Adaptation et intégration : **Sedrick Noiseux**, 3 décembre 2026.

## Incident observé

Le journal fourni par Sedrick,
`paiement-20261203-173252-dlckypy3/peripheriques.jsonl`, montre :

| Temps monotone (s) | Observation |
| --- | --- |
| 2510,0005 | Déploiement demandé : `120#050100` |
| 2530,2065 | Confirmation opérateur de franchissement, puis fermeture de barrière |
| 2530,9013 | Soulèvement demandé : `100#060300` |
| 2535,6056 | Première émission d'arrêt Pi visible : `004#010600` |
| 2535,6058 | Entrée interrompue par T13 |

Le délai observé entre soulèvement demandé et arrêt est de **4,704 secondes**.
L'extrait ne montre aucun appui sur ARRÊT. Les anciens événements
`CAN_PERIPHERIQUE` représentent des **émissions**, pas les réponses reçues.
Ils ne permettent donc pas d'identifier le premier déclencheur : une trame
d'arrêt d'une carte, un défaut reçu ou une surveillance locale restent à départager.
Le délai moteur configuré de 90 secondes ne justifie pas à lui seul cet arrêt.

Le firmware Haut met le code à zéro dans `report_end()`, y compris pour
`RES_INTERROMPUE`. « Interrompu, code 0 » ne donne pas une cause détaillée.
La supervision Pi remplaçait ensuite sa cause précédente lors d'une émission
d'arrêt par « Arrêt demandé : nouveau référencement requis » : ce message
ne prouvait pas une action humaine.

## Correction livrée

- Premier motif de blocage conservé jusqu'à un nouveau référencement local
  explicitement demandé et admis. Le retour des heartbeats ne l'efface pas.
- Événement `ARRET_MOTEURS` : source, motif, horodatage, premier arrêt ou suite,
  identifiant et octets de la trame déclenchante lorsqu'elle est connue.
  Le premier événement garde aussi le mouvement en cours et les âges des états,
  des heartbeats et du travailleur.
- Événement `CAN_MOTEURS_RECU` : trames d'arrêt/défaut, heartbeats, réponses
  moteurs/référencement et IR des places. Elles sont enregistrées même si une
  validation les refuse. Les confirmations opérateur restent distinctes.
- Émissions datées au moment de l'envoi et marquées `TX`, réceptions marquées
  `RX`. Les nouvelles traces de réception restent dans le fichier sans inonder
  le terminal. `SUIVI` contient aussi l'erreur T11.
- Panneau opérateur : premier motif visible en priorité. Un appui réel sur ARRÊT
  est identifié par `source=OPERATEUR`.

Cette correction améliore le diagnostic et l'affichage. **Elle ne prétend pas
résoudre le déclencheur matériel ou logiciel de l'incident observé.** Les seuils,
commandes, séquences et conditions de réarmement restent en vigueur. Aucun
paiement, billet ou état d'occupation n'est réinitialisé par cette mise à jour.

## Installation

Télécharger `ESA_diagnostic_arret_moteurs_Sedrick.zip` dans `~/Downloads` du PC.

```bash
unzip ~/Downloads/ESA_diagnostic_arret_moteurs_Sedrick.zip -d ~/Downloads &&
cd ~/Projects/Projet-session-5-essai-peripheriques &&
git switch integration-moteurs-reels &&
git bundle verify "$HOME/Downloads/ESA_diagnostic_arret_moteurs_Sedrick/diagnostic-arret-moteurs.bundle" &&
git fetch "$HOME/Downloads/ESA_diagnostic_arret_moteurs_Sedrick/diagnostic-arret-moteurs.bundle" integration-moteurs-reels &&
git merge --ff-only FETCH_HEAD &&
git push origin integration-moteurs-reels
```

Le bundle part de `39e7724` et inclut le correctif de clôture manuelle `a7d9e91`.
L'import reste en avance rapide si ce dernier est déjà installé. En cas de refus
Git, conserver le message ; ne pas réécrire la branche de force.

Sur le Pi, application fermée :

```bash
cd ~/Projects/Projet-session-5-essai-peripheriques &&
git switch integration-moteurs-reels &&
git pull --ff-only origin integration-moteurs-reels &&
bash installer-pi.sh --moteurs-reels
```

Cette installation ne lance pas l'application et ne commande aucun mouvement.
Pour cet incident, Sedrick indique que **la voiture est toujours sur la fourche**.
Conserver l'arrêt verrouillé. Aucun reset du STM32, référencement ou nouveau
dépôt n'est prévu avant résolution de cette situation physique et du billet actif.
La mise à jour ne fournit pas une autorisation de reprise et ne rejoue pas le dépôt.

## Lecture après un prochain essai autorisé

Ne pas appliquer ce filtre aux anciens journaux en espérant récupérer des
réceptions qui n'étaient pas enregistrées. Pour le nouveau journal :

```bash
python3 - <<'PY'
import json
from pathlib import Path
fichiers = list((Path.home() / 'esa-essais').glob('paiement-*/peripheriques.jsonl'))
if not fichiers:
    raise SystemExit('Aucun journal trouvé.')
p = max(fichiers, key=lambda f: f.stat().st_mtime)
print(p)
for ligne in p.read_text().splitlines():
    try:
        e = json.loads(ligne)
    except json.JSONDecodeError:
        continue
    if e.get('type') == 'ARRET_MOTEURS':
        print(json.dumps(e, ensure_ascii=False))
PY
```

La première cause est aussi publiée dans le diagnostic MQTT,
`diagnostic_service.peripheriques.moteurs.premier_arret`.
Un journal complet permet de retrouver les trames antérieures au blocage.
Les temps sont pris à la réception/émission ; les événements de plusieurs fils
peuvent être écrits dans un ordre légèrement différent de leurs horodatages.

## Sources et validation

- Journal et observations physiques fournis par Sedrick ; interprétation limitée
  à l'extrait disponible.
- `prog/rpi/application/securite_moteurs.py` : gardes et première cause.
- `prog/rpi/application/can_moteurs.py` : réception physique.
- `prog/stm32_haut/Core/Src/parking_high_can.c` : `report_end()`, code zéro.
- `prog/tests/test_moteurs_reels.py` : blocages successifs, retour des heartbeats,
  nouveau référencement, panne du journal et trames invalides.
- `prog/tests/test_borne_moteurs.py` : écran et journal avec arrêt externe pendant
  le soulèvement, puis arrêt T13, sans facturation ni reprise.
- Résultats détaillés dans `VALIDATION_MOTEURS.md`. Ces essais utilisent des
  doubles CAN et n'identifient pas la cause réelle sur la maquette.
