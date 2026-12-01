# T12/T13 — Adaptateur de service dans la borne

Base vérifiée : `36b5ae78d43af534293ea985e554bd632c0e2869` (main, 1 décembre 2026).
Branche : `integration-t12-service`.

## Portée et propriété des fichiers

Ce jalon ajoute l'adaptateur entre la supervision existante et les API de
T03/T11/T12. La configuration matérielle de l'application n'est pas activée.

**Aucun fichier existant de T01, T02, T03, T04, T05, T06, T07, T11 ni des
firmwares STM32 n'est modifié.** Les deux seuls fichiers existants modifiés
appartiennent à T13 : `modules/service_t13.py` et `tests/test_t13_service.py`.
Les autres fichiers sont de nouveaux raccords T12/T13, contrats, bancs et tests.

| Élément | Développé | Testé en simulation | Testé sur matériel | Application principale |
| --- | --- | --- | --- | --- |
| Adaptateur T13 vers T12, T11 et garde de réservation T03 | Oui | Vrais modules et données temporaires | Non | Validé par injection, pas activé au lancement normal |
| Notifications de service vers le crochet existant T01 | Oui | Vraie fenêtre et vrai travailleur Qt | Non | Validé par injection, fichiers T01 inchangés |
| Annulation avant paiement / arrêt différé après paiement | Oui | Vrai T02, T04 simulé | Non | Même limite |
| MQTT, reprise du même ID et réponse finale | Code T13 existant réutilisé | Transport en mémoire, vrai client PC et journaux | Pas d'essai réseau pour ce jalon | Même limite |
| Sécurité et réarmement | Contrat typé ; producteur réel absent | Double identifié, fin explicitement injectée | Non | Bloqué sans observations réelles |
| Dépôt entre création T03 et démarrage T11 | Contrat de passage manquant | Refus conservateur testé | Non | Non activé |

Les essais matériels IR/DEL antérieurs ne valident ni cet adaptateur ni un
mouvement mécanique. La rampe non raccordée et T04 restent des dépendances.

## Raccord fourni

- `modules/reservations_service_t13.py` enveloppe un **GestionReservation neuf**.
  Tous les clients de réservation doivent ensuite utiliser cette vue. Elle
  refuse réservation/confirmation hors service, masque les places sélectionnables,
  puis annule par l'API publique T03 les seules réservations non confirmées.
  Aucun accès à `_reservations` ni écriture directe des états logiques.
- `modules/adaptateur_service_t13.py` implémente le contrat
  `InterfaceServiceT13`. Il appelle les arrêts publics T11/T12, conserve l'arbitre
  partagé et distingue paiement en attente et paiement acquis.
- `application/raccordement_service_t13.py` installe **une seule**
  `GestionServiceT13` dans la `SupervisionT13` existante. Il relie l'autorisation
  du `RaccordementRetrait` à ce gestionnaire et accepte le crochet
  `ecran.evenements.etat_service` pour la notification graphique.
- `api/securite_service_t13.py` définit les observations et le résultat final
  du réarmement. Le producteur est obligatoire. Il est responsable des données
  réelles, des confirmations CAN et de leur corrélation ; cet incrément
  n'implémente pas un faux producteur de sécurité.

L'adaptateur et les journaux sont construits et appelés dans le fil propriétaire
T12/T04/T13, jamais dans un callback MQTT/CAN. La garde T03 sérialise ses appels
publics avec un verrou. Elle ne rend pas les API T04 utilisables depuis le GUI :
ce passage reste à assembler avec le propriétaire T04.

### Progression et fermeture

L'adaptateur n'appelle pas les mises à jour T11/T12 : T01 garde sa progression
T11, `RaccordementRetrait.actualiser()` garde celle de T12. T13 continue à
actualiser son service hors connexion MQTT. Aucun nouveau timer, bus, lecteur
RFID ou consommateur de résultats T02.

À la fermeture du service, les nouvelles admissions sont bloquées et une
séquence encore active reçoit un arrêt prioritaire. Ce chemin ne relit pas un
journal T12 que le travailleur aurait déjà fermé.

### Comportements vérifiés

- Sans paiement, mise hors service : annulation par T12/T04 et réservation T03
  libérée via son API. Aucun débit ni mouvement ajouté.
- Si T04 constate un paiement complet pendant l'annulation, T13 relit les
  conditions et passe en `MISE_HORS_SERVICE` ; il ne déclare pas une fausse fin.
- Après paiement : attendre mécanique, présence sur rampe, départ manuel puis
  clôture T04 unique avant `HORS_SERVICE`.
- Incertitude financière, observation absente/périmée, référence perdue :
  verrouillage sans reprise automatique. Une observation valide ultérieure
  n'efface pas le verrou ni une erreur contractuelle.
- Arrêt immédiat : T12 émet l'arrêt prioritaire CAN existant `0x004 [01 06 00]`,
  T11 est interrompu et les réservations annulables sont libérées. Si T12 est
  déjà interrompu, l'adaptateur réaffirme cet arrêt, notamment après un réarmement
  refusé ou muet. Aucun GPIO moteur.
- `TERMINEE / ARRET_VERROUILLE` confirme la décision logicielle et les demandes
  d'arrêt ; ce n'est pas une mesure d'immobilité des moteurs.
- Réarmement : résultat typé et corrélé ; `ACCEPTE`/`EN_COURS` ne terminent
  rien. À l'échéance de cinq secondes, ne plus appeler un résultat susceptible
  d'acquitter les verrous. Réponse tardive ignorée, arrêt réaffirmé.
- Après réarmement valide : `HORS_SERVICE`, pas d'autorisation de nouveau
  mouvement et aucune transaction interrompue rejouée.

## Limite T03 à conserver visible

`GestionReservation.confirmer_depot()` crée une transaction et rend ensuite
`annuler_reservation()` impossible. Cela ne constitue pas, à lui seul, la preuve
« billet reçu / numéro noté, chargement autorisé » exigée par T13.

Cet incrément ne modifie pas T03/T04/T05 ni la barrière pour combler ce contrat.
Une transaction T03 créée mais non portée par un T11 déjà en cours produit un
diagnostic explicite et verrouille le service, sans libérer sa réservation.
Un T11 **déjà lancé** continue normalement pendant une mise hors service différée.

Le passage billet/barrière/T11 doit donc être livré par ses propriétaires avant
activation globale. Il ne faut pas utiliser ce jalon pour activer le dépôt réel.

## Assemblage restant dans l'application

Les tests injectent le raccord dans la vraie fenêtre T01 et le vrai travailleur.
Aucun monkeypatch de test n'est installé par le lancement normal.

Quand les propriétaires auront livré les partenaires, leur assemblage devra :

1. Installer la garde T03 dans les services, avant de construire les pages.
2. Fournir un même T04, une même instance CAN, le modèle et le T11 existants.
3. Construire T12 et son `RaccordementRetrait` dans le travailleur.
4. Appeler `raccorder_service_t13` avec ce retrait, la garde T03 et le
   producteur réel de sécurité/réarmement, puis notifier le crochet T01.
5. Conserver un seul appel de progression par module et fermer proprement.

`integration_t04.py` et `creer_module_t12()` restent inchangés : sans ces
partenaires, le retrait normal refuse toujours avant paiement et mouvement.
La table IR, les confirmations mécaniques et la rampe doivent être validées.

## Essais reproductibles — PC

Depuis la racine de la branche :

```bash
~/.venvs/esa-t13/bin/python -B prog/rpi/outils/demo_service_t12.py --scenario nominal
~/.venvs/esa-t13/bin/python -B prog/rpi/outils/demo_service_t12.py --scenario coupure-mqtt
QT_QPA_PLATFORM=offscreen ~/.venvs/esa-t13/bin/python -B -m unittest discover -s prog/tests -p 'test_t12*.py' -q
```

Autres scénarios : `annulation`, `arret`, `rearmement`, `defaut`,
`blocage-depot`. Aucun ne se connecte au broker ni à `can0`.

Résultats exécutés le 1 décembre 2026, Python 3.12 / PyQt6 6.12.1 :
**182 tests T12 réussis, aucun ignoré**, dont **44 nouveaux** (28 intégration,
16 parcours Qt). Les **7 démonstrations** terminent avec leurs assertions valides.

Régression complémentaire : **121 tests réussis, aucun ignoré**.

```bash
PYTHONPATH=prog/tests:prog/rpi:prog QT_QPA_PLATFORM=offscreen \
~/.venvs/esa-t13/bin/python -B -m unittest \
  test_t13_service test_t13_service_mqtt test_t13_mqtt test_t11_depot \
  test_interface_graphique test_interface_t04 test_comptes_transactions -q
```

Aucune commande matérielle Raspberry Pi n'est requise pour ce jalon.

## Sources

- Document maître ESA T01–T13 v0.5, T12/T13 et frontières de responsabilité.
- Interface T13 v1.5, §12.2–12.4 : états de service, paiement intégral comme
  confirmation du retrait, absence de reprise automatique.
- Interface T12 v1.3 : sortie confirmée et clôture T04 après départ manuel.
- Protocole CAN ESA v1.6 : arrêt RPi et confirmation finale des opérations.
- Contrats du dépôt : [service T13](api/service_t13.py),
  [raccordement T12](RACCORDEMENT_T12.md), [modèle de réservation](modules/reservation.py),
  [T11](modules/depot.py).
