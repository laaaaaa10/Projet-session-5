"""
ecran_recuperation.py

 Created on: 25 nov. 2026
      Author: Javier Bolduc
"""

from PyQt6.QtWidgets import QLabel

from interface.src.views.composants import CarteInfo
from interface.src.views.ecran_base import EcranBase
from modeles.comptes import afficher_montant


class EcranRecuperation(EcranBase):
    """Confirmation du retrait (T12), paiement (T04 / T02), puis arrivée du véhicule (T12)."""

    def __init__(self):
        super().__init__()
        self.info_montant = CarteInfo("Montant à payer", "montant")
        self.ajouter_contenu(self.info_montant)
        self.pastille = QLabel("✓  Paiement accepté")
        self.pastille.setObjectName("pastille")
        self.pastille.setProperty("ton", "succes")
        self.ajouter_contenu(self.pastille, espace=0)       # à la place du montant
        self.pastille.hide()                                # jamais affichés ensemble
        self.bouton_annuler = self.ajouter_bouton("Annuler", "annuler")
        politique = self.bouton_annuler.sizePolicy()
        politique.setRetainSizeWhenHidden(True)             # la page ne saute pas au paiement
        self.bouton_annuler.setSizePolicy(politique)
        self.barre.addStretch(1)
        self.bouton_confirmer = self.ajouter_bouton("Confirmer le retrait", "primaire")
        self.bouton_confirmer.hide()

    def afficher(self):
        """Billet trouvé (T12) : l'usager confirme avant d'ouvrir le paiement."""
        self.embleme.afficher("retrait", "action")
        self.titre.setText("Billet trouvé")
        self.texte.setText("Confirmez pour ouvrir le paiement de 60 secondes.")
        self.info_montant.hide()
        self.pastille.hide()
        self.bouton_annuler.show()
        self.bouton_annuler.setEnabled(True)
        self.bouton_confirmer.show()
        self.bouton_confirmer.setEnabled(True)

    def afficher_paiement(self, montant_centimes):
        """Demande de paiement reçue du pont T02."""
        self.bouton_confirmer.hide()
        self.embleme.afficher("carte", "action")
        self.titre.setText("Présentez votre carte")
        self.texte.setText("Approchez votre carte du lecteur pour payer.")
        self.info_montant.valeur.setText(afficher_montant(montant_centimes))
        self.info_montant.show()

    def afficher_paiement_accepte(self):
        self.bouton_confirmer.hide()
        self.embleme.attendre()
        self.titre.setText("Votre véhicule arrive")
        self.texte.setText("Veuillez patienter quelques instants.")
        self.info_montant.hide()
        self.pastille.show()
        self.bouton_annuler.hide()

    def afficher_etat(self, message):
        """Progression de la récupération (T12)."""
        self.bouton_confirmer.hide()
        self.texte.setText(message)

    def afficher_arret(self, message):
        """Intégration Sedrick Noiseux : un retrait arrêté n'annonce plus son arrivée."""
        self.embleme.afficher("echec", "echec")
        self.titre.setText("Retrait interrompu")
        self.afficher_etat(message)
