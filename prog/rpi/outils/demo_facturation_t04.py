#!/usr/bin/env python3
"""Démonstration individuelle T04 sur PC, sans carte, sans CAN ni GPIO.

Vrai T02 (comptes CSV) et vrai T04 (SQLite) dans un dossier temporaire ;
seuls les badges RFID et le passage du temps sont simulés. Étapes :
création unique, début de facturation, durée connue, paiement insuffisant puis
deuxième carte, expiration et recalcul, absence de double débit, redémarrage
et clôture unique.

Lancement, depuis la racine du dépôt :
    python3 -B prog/rpi/outils/demo_facturation_t04.py
"""

from datetime import datetime
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.retrait import RetraitRefuse
from application.borne import Borne
from modeles.comptes import afficher_montant
from modules.facturation import FacturationT04
from modules.gestion_comptes import ServiceComptes
from modules.lecteur_nfc_rfid import EvenementRFID
from stockage.comptes_csv import DepotComptesCSV

JASON, LUCIA = "11008827F9", "1100823734"      # 20,00 $ chacun (comptes modèles)


class Temps:
    """Horloges monotone et murale simulées, avancées ensemble."""
    def __init__(self):
        self.mono, self.mur = 0.0, datetime(2026, 12, 2, 9, 0).timestamp()

    def avancer(self, secondes):
        self.mono += secondes
        self.mur += secondes


def etape(texte):
    print(f"\nT04 | {texte}", flush=True)


def main():
    temps = Temps()
    with TemporaryDirectory(prefix="esa-demo-t04-") as dossier:
        comptes = ServiceComptes(DepotComptesCSV(dossier))
        borne = Borne(comptes, Mock())

        def nouveau_t04():
            return FacturationT04(borne, dossier=dossier,
                                  horloge=lambda: temps.mono, maintenant=lambda: temps.mur)

        def badge(t04, carte):
            if t04.avant_presentation():
                try:
                    borne.traiter_evenement(EvenementRFID("ACCEPTE", "badge simulé", carte))
                finally:
                    t04.apres_presentation()
                admis = "admis"
            else:
                admis = "refusé par le garde (aucune fenêtre ouverte)"
            t04.actualiser()
            return admis

        def soldes():
            c = comptes.lister_comptes()
            return f"Jason {c[JASON].solde_affiche}, Lucia {c[LUCIA].solde_affiche}"

        t04 = nouveau_t04()
        print(f"T04 | Tarif : {afficher_montant(t04.tarif_centimes_par_minute)} par minute commencée")

        etape("1. Création unique (confirmation T03)")
        n = t04.creer_transaction(10, JASON)
        print(f"     Transaction {n} pour la place 10 : {t04.etat_transaction(n).value}")
        print(f"     Deuxième transaction sur la place 10 : {t04.creer_transaction(10, LUCIA)} (refusée)")

        etape("2. Début de facturation (confirmation IR par T11), une seule fois")
        print(f"     Premier appel : {t04.demarrer_facturation(n, datetime.fromtimestamp(temps.mur))}")
        temps.avancer(30)
        print(f"     Deuxième appel : {t04.demarrer_facturation(n, datetime.fromtimestamp(temps.mur))} (ignoré)")

        etape("3. Durée connue : 1 h 30 min 10 s après le dépôt")
        temps.avancer(3600 + 30 * 60 + 10 - 30)
        print(f"     Montant courant : {afficher_montant(t04.montant_courant(n))} (91 minutes commencées)")

        etape("4. Gel du montant et fenêtre de 60 s ; aucune carte présentée")
        suivi = t04.figer_montant(n, "retrait-1")
        print(f"     {suivi.statut.value} : {afficher_montant(suivi.fenetre.montant_centimes)}")
        temps.avancer(60)
        t04.actualiser()
        print(f"     Après 60 s : {t04.consulter_retrait('retrait-1').statut.value}, "
              f"transaction {t04.etat_transaction(n).value}")
        print(f"     Badge après l'échéance : {badge(t04, JASON)} ; soldes : {soldes()}")

        etape("5. Nouvelle demande : recalcul depuis le dépôt initial (sans minute gratuite)")
        temps.avancer(15 * 60)
        suivi = t04.figer_montant(n, "retrait-2")
        print(f"     {suivi.statut.value} : {afficher_montant(suivi.fenetre.montant_centimes)}")

        etape("6. Paiement : Lucia insuffisante après un premier achat, puis Jason paie tout")
        borne.comptes.payer("achat-anterieur-lucia", LUCIA, 1900)      # Lucia n'a plus que 1,00 $
        print(f"     Badge Lucia : {badge(t04, LUCIA)} → {t04.consulter_retrait('retrait-2').statut.value} ; {soldes()}")
        print(f"     Badge Jason : {badge(t04, JASON)} → {t04.consulter_retrait('retrait-2').statut.value} ; {soldes()}")

        etape("7. Absence de double débit")
        print(f"     Même demande répétée : {t04.figer_montant(n, 'retrait-2').statut.value}")
        print(f"     Badge de plus : {badge(t04, JASON)} ; {soldes()}")
        try:
            t04.figer_montant(n, "retrait-3")
        except RetraitRefuse as refus:
            print(f"     Nouvelle demande refusée : {refus}")

        etape("8. Redémarrage de T04 : rien n'est perdu ni rejoué")
        t04.fermer()
        t04 = nouveau_t04()
        print(f"     Transaction {n} : {t04.etat_transaction(n).value} ; "
              f"retrait-2 : {t04.consulter_retrait('retrait-2').statut.value} ; {soldes()}")

        etape("9. Clôture unique après la sortie confirmée par T12")
        print(f"     Clôture : {t04.cloturer_sortie('retrait-2', n, 10)}")
        print(f"     Répétée : {t04.cloturer_sortie('retrait-2', n, 10)} (même reçu)")
        print(f"     État final : {t04.etat_transaction(n).value} ; place 10 libre pour une nouvelle "
              f"transaction : {t04.creer_transaction(10, LUCIA) is not None}")

        etape("Journal des événements")
        for e in t04.lire_evenements():
            if e["numero"] == n:
                print(f"     {e['type']:<20} {e['details']}")
        t04.fermer()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
