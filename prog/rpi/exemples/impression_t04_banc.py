"""Raccord de banc T04 -> vrai GestionBillets T05 -> CAN limité à l'imprimante.

Aucune commande mécanique, lecture IR ou émission de heartbeat RPi ne traverse
ce port. Le reste du banc conserve son ServiceCAN virtuel, sans pont entre bus.
"""
from datetime import datetime
import struct

from modules.billets import creer_gestion_billets
from exemples.retrait_paiement_mqtt import SupervisionBancPaiement


class CanImpressionSeule:
    def __init__(self, service, *, simulation=False, publier=lambda e: None):
        self._service = service
        self.simulation = simulation
        self.publier = publier

    def demarrer(self):
        self._service.demarrer()

    def arreter(self):
        self._service.arreter()

    def abonner(self, identifiants, rappel):
        if identifiants != [0x230]:
            raise ValueError("Seules les réponses d'impression 0x230 sont admises")
        def recevoir(ident, donnees):
            if ident == 0x230 and len(donnees) == 3:
                self.publier({"type": "T05_REPONSE", "sequence": donnees[0],
                              "resultat": donnees[1], "erreur": donnees[2]})
            rappel(ident, donnees)
        self._service.abonner(identifiants, recevoir)

    def envoyer(self, ident, donnees):
        d = bytes(donnees)
        if ident == 0x360 and len(d) == 8:
            seq, type_, numero, place, reserve = struct.unpack("<BBIBB", d)
            if type_ != 1 or not 0 <= numero <= 999999 or not 1 <= place <= 14 or reserve != 0:
                raise ValueError("Commande d'impression invalide")
        elif ident == 0x361 and len(d) == 7:
            if d[1] > 99:
                raise ValueError("Année d'impression invalide")
            datetime(2000 + d[1], *d[2:])
        else:
            raise ValueError("CAN réel du banc réservé à 0x360/0x361 ; commande refusée")
        self._service.envoyer(ident, d)
        self.publier({"type": "T05_EMISSION", "ident": ident, "donnees": d.hex(" ")})


class BilletsT04Banc:
    """Adapte les données publiques T04 sans changer T04, T05 ou PageBillet."""
    def __init__(self, port, donnees_billet, autoriser, *, publier=lambda e: None):
        self._gestion = creer_gestion_billets(port)
        self._donnees, self._autoriser, self._publier = donnees_billet, autoriser, publier

    def demander_impression(self, transaction_id, place, horodatage):
        if not self._autoriser():
            raise ValueError("Impression du banc indisponible / borne hors service")
        donnees = self._donnees(transaction_id)
        if donnees is None or donnees["transaction_id"] != transaction_id or donnees["place"] != place:
            raise ValueError("Billet incompatible avec la transaction T04 du banc")
        # Le firmware livré imprime ce tarif en dur ; le protocole CAN T05 ne
        # transporte pas de tarif. Refuser un billet qui annoncerait un autre prix.
        if donnees["tarif_centimes_par_minute"] != 10:
            raise ValueError("Tarif T04 incompatible : le firmware T05 annonce 10 centimes/minute")
        sequence = self._gestion.demander_impression(transaction_id, place, donnees["cree_a"])
        self._publier({"type": "T05_DEMANDE", "sequence": sequence,
                       "numero": transaction_id, "place": place,
                       "cree_a": donnees["cree_a"].isoformat(), "tarif_centimes": 10})
        return sequence

    def mettre_a_jour(self):
        self._gestion.mettre_a_jour()

    def obtenir_etat(self, sequence):
        return self._gestion.obtenir_etat(sequence)

    def etat_brut(self, sequence):
        return self._gestion.etat_brut(sequence)


class SupervisionBancImprimante(SupervisionBancPaiement):
    def __init__(self, *args, imprimante_simulee, **kwargs):
        super().__init__(*args, **kwargs)
        self.imprimante_simulee = imprimante_simulee

    def instantane(self):
        etat = super().instantane()
        for anomalie in etat["anomalies"]:
            if anomalie["code"] == "BANC_MATERIEL_SIMULE":
                mode = "simulée" if self.imprimante_simulee else "réelle via CAN/UART"
                anomalie["message"] = (f"BANC : imprimante {mode}, T04 réel sur données de test. "
                    "Moteurs, IR, barrière et sécurité simulés. Dépôt désactivé.")
        return etat
