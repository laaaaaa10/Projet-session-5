# T06 côté RPi : états physiques IR

William MacDonald, 4 déc. 2026. Code : `modules/etats_ir.py` ; raccordé dans `interface/src/hardware/services.py` (`services.ir`). Tests : `prog/tests/test_t06_etats_ir.py` (30/30).

Document maître v0.5, T06 « Raspberry Pi — états physiques » : recevoir les états des détecteurs, distinguer présent, absent et inconnu ou non fiable, et les fournir à T03, T11 et T12 **sans décider de l'état logique des réservations**. Le module ne touche qu'à la présence physique (`ModeleStationnement.changer_presence`) et à l'état de la rampe ; il ne change jamais `libre / réservée / occupée`.

## Trames utilisées (protocole CAN v1.6, section 6)

| ID | Sens | Contenu | Effet sur le RPi |
|---|---|---|---|
| 0x301 IR_BAS_COMPLET | BAS → RPi | bits des places 0-7, bits 8-13, compteur, validité | validité 1 : les 14 places à présent / absent ; validité 0 : les 14 places à inconnu |
| 0x300 IR_BAS_CHANGEMENT | BAS → RPi | indice 0-13, état, compteur | une place change (**transition**) |
| 0x311 IR_ENTREE_COMPLET | HAUT → RPi | état, compteur, validité | rampe présente / absente, ou inconnue si validité 0 |
| 0x310 IR_ENTREE_CHANGEMENT | HAUT → RPi | 0, état, compteur | la rampe change (**transition**) |
| 0x302 IR_LECTURE_CMD | RPi → STM32 | cible 1 BAS, 2 HAUT, 0xFF tous | envoyée au démarrage et pour resynchroniser |
| 0x042 / 0x041 | BAS / HAUT → RPi | heartbeat | absent 1,5 s : places (ou rampe) inconnues |

Indice CAN = numéro de place − 1 : indice 0 = E1.1, indice 13 = E2.7.

## Règles

- **Compteur répété** : trame déjà traitée, ignorée. Avec un autre état, c'est incohérent : ignorée et état complet redemandé.
- **Compteur qui saute** (événement perdu) ou **qui recule** (STM32 redémarré) : le changement est appliqué et l'état complet est redemandé (0x302, au plus une fois par seconde et par groupe).
- **Heartbeat perdu** (1,5 s) : le groupe devient inconnu. Au retour du heartbeat, l'état complet est redemandé.
- **Trame mal formée** : ignorée et comptée dans `diagnostic()`. Aucun état n'est inventé.
- **Simulation** (`Services(simulation=True)`) : pas de STM32, donc pas de surveillance des heartbeats ; les places restent « absent » comme avant.

## Pour T03, T11, T12 et l'interface

```python
ir = services.ir
ir.presence(numero)        # Presence.PRESENT / ABSENT / INCONNU, place 1-14
ir.rampe()                 # même chose pour le détecteur commun entrée / sortie
ir.etats()                 # {'places': {...}, 'rampe': ..., 'valide': {'bas': bool, 'rampe': bool}}
ir.abonner(rappel)         # rappel(EvenementIR(groupe, numero, presence, transition)), fil CAN
ir.demander_lecture(0x02)  # 0x302 : 0x01 BAS, 0x02 HAUT, 0xFF tous
```

- `transition=True` seulement pour 0x300 / 0x310 : un vrai passage de véhicule. Une resynchronisation ou une perte de fiabilité donne `transition=False`. Comme dans `entree.py`, seule une transition doit faire avancer une séquence.
- Les présences des places sont aussi dans `services.modele` (`modele.presence(numero)`), que T03 lit déjà pour choisir une place.
- T03 (`entree.py`), T11 (`depot.py`) et T12 (`retrait.py`) décodent encore eux-mêmes les trames qui les concernent. Ça reste compatible : T06 réécrit le modèle à chaque état complet, même si un autre module l'a changé entre-temps. S'ils le veulent, ils peuvent passer par `services.ir` ; je n'ai pas modifié leur code.

## Démonstration sur le vrai bus

```
python3 outils/observer_ir_t06.py
```

L'outil demande les états complets, affiche chaque changement (TRANSITION ou synchronisation), le tableau des 14 places et de la rampe toutes les 10 s, et les anomalies (heartbeat perdu, compteur qui saute...).
