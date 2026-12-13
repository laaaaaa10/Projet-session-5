# Intégration du nouveau code moteurs de Javier

Adaptation et intégration dans la branche moteurs : **Sedrick Noiseux**.
Firmware Haut et nouvelle séquence fourche/barrière : **Javier Bolduc**, commit
[`4f8b448`](https://github.com/laaaaaa10/Projet-session-5/commit/4f8b448d2a03d28b9039f12c02619e1973adfa48),
3 décembre 2026 à 14 h 20 (Québec). Les auteurs des modules existants sont conservés.

## Comportement de cette version

| Moment | Comportement |
| --- | --- |
| Billet de dépôt confirmé | Lectures moteurs, puis déploiement de la fourche au niveau 0, barrière fermée |
| Fin CAN du déploiement | Barrière ouverte ; attendre que l'opérateur avance la voiture sur la fourche |
| « Franchissement effectué » | Fermer la barrière, attendre sa fermeture estimée, puis soulever et ranger |
| Retrait | Prise à la place, niveau 1, rotation 0, restitution, rétraction et retour au niveau 0 |
| Sortie | Confirmations opérateur conservées, sans l'ancien délai humain de 30 s |
| Défaut CAN avant ouverture | Ouverture refusée immédiatement, même avant la prochaine actualisation T13 |

Le code de Javier est fusionné avec `integration-moteurs-reels` après `f3a2b7f`.
Les contrôles stricts des résultats CAN, le délai moteur de 90 s, les données durables,
les crédits de Sedrick et le correctif de retrait sont conservés. Les IR des 14 places
restent réels ; la rampe reste confirmée par l'opérateur, conformément aux essais convenus.

Les anciennes fonctions de banc STM32 `PrepareStore`, `Store` et `Retrieve` sont
retirées par Javier. L'application envoie toujours les primitives CAN existantes
`100/110/120`, une commande à la fois. Aucun nouvel identifiant CAN n'est ajouté.

## Home du STM32 et référencement local

**Le nouveau firmware effectue un Home automatiquement à la mise sous tension ou
au reset du Haut.** Aligner le plateau sur 0, vider la fourche et dégager le trajet
avant cette action. Une installation Python ne flashe aucun STM32.

Cette branche Pi conserve son arrêt CAN initial et celui de sa fermeture. Ces
arrêts invalident les références du Haut : le bouton opérateur **Référencer les moteurs**
reste donc nécessaire avant la remise en service. `050` lance un Home si le Haut
n'est pas référencé ; sinon il accepte sans mouvement. Dans les deux cas, l'app
attend les réponses Haut/Borne et les positions finales, puis le PC peut réinitialiser.
La seule perte du heartbeat Pi au repos ne fait plus perdre les références dans le
firmware de Javier ; elle n'annule pas un arrêt CAN reçu.

## PC — importer et pousser

Télécharger `ESA_integration_Javier_Sedrick.zip` dans `~/Downloads` :

```bash
unzip ~/Downloads/ESA_integration_Javier_Sedrick.zip -d ~/Downloads &&
cd ~/Projects/Projet-session-5-essai-peripheriques &&
git switch integration-moteurs-reels &&
git bundle verify "$HOME/Downloads/ESA_integration_Javier_Sedrick/integration-javier.bundle" &&
git fetch "$HOME/Downloads/ESA_integration_Javier_Sedrick/integration-javier.bundle" integration-moteurs-reels &&
git merge --ff-only FETCH_HEAD &&
git push origin integration-moteurs-reels
```

Le bundle garde les commits de Javier et l'historique de ta branche. Il contient
la fusion et l'adaptation : ne pas appliquer en plus le fichier de différences.
Si Git refuse la mise à jour, conserver les modifications et transmettre le message,
sans forcer la branche ni effacer son contenu.

## Pi — application fermée

```bash
cd ~/Projects/Projet-session-5-essai-peripheriques &&
git switch integration-moteurs-reels &&
git pull --ff-only &&
bash installer-pi.sh --moteurs-reels
```

Puis, depuis la session graphique :

```bash
~/.local/share/esa/demarrer-borne.sh --operateur
```

Fermer la barrière, confirmer la rampe libre, vérifier orientation 0 / fourche vide /
trajet libre, puis demander le référencement. Attendre les références confirmées,
puis PC : **Réinitialiser → Remettre en service**.

Les données ne sont ni effacées ni réconciliées automatiquement. Si le billet 457234
reste interrompu à cause de l'ancien délai de sortie, utiliser la procédure distincte
[CORRECTIF_RETRAIT_OPERATEUR.md](CORRECTIF_RETRAIT_OPERATEUR.md), application fermée.

## Essai matériel à refaire

Faire un dépôt : vérifier que la fourche sort **avant** la barrière et ne soulève
qu'après le franchissement confirmé et la fermeture. Puis faire un retrait complet,
confirmer l'arrivée à la sortie et le retrait de la voiture après le retour mécanique.
Vérifier la place libre et une seule clôture du billet.

Les essais logiciels comprennent Qt, MQTT, la persistance et le vrai code C du Haut
exécuté sur PC avec des périphériques doubles. Ils ne valident pas la mécanique réelle
et ne constituent pas une compilation ARM du firmware. Voir [VALIDATION_MOTEURS.md](VALIDATION_MOTEURS.md).

## Sources

- [Notes de Javier](https://github.com/laaaaaa10/Projet-session-5/blob/4f8b448/prog/stm32_haut/README.md).
- [Home automatique et bouton B1](https://github.com/laaaaaa10/Projet-session-5/blob/4f8b448/prog/stm32_haut/Core/Src/main.c).
- [Commandes CAN et surveillance](https://github.com/laaaaaa10/Projet-session-5/blob/4f8b448/prog/stm32_haut/Core/Src/parking_high_can.c).
- Intégration : `prog/rpi/modules/depot.py`, `prog/rpi/modules/entree.py`,
  `prog/rpi/application/entree_interverrouillee.py`, `prog/rpi/outils/borne_moteurs.py`.
- Contrat C : `prog/tests/haut/contrat_moteurs.c` et `prog/tests/test_moteurs_haut_compile.py`.
