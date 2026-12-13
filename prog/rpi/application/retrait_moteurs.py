"""T12 réel avec confirmations opérateur limitées à la rampe.
Adaptation et intégration : Sedrick Noiseux, 2026-12-03.
"""
from exemples.retrait_peripheriques import RetraitPeripheriques, SupervisionPeripheriques


class SupervisionMoteurs(SupervisionPeripheriques):
    def instantane(self):
        etat = super().instantane()
        for a in etat['anomalies']:
            if a['code'] == 'BANC_MATERIEL_SIMULE':
                rampe_reelle = self.profil.get('IR_rampe') == 'REEL'
                a.update(code='POSITIONS_MOTEURS_ESTIMEES' if rampe_reelle else 'RAMPE_OPERATEUR',
                         message=('Moteurs et IR de rampe sur CAN réel. ' if rampe_reelle else
                                  'Moteurs sur CAN réel ; entrée et sortie confirmées par opérateur. ') +
                         'Rotation par comptage de pas, bras par durée : positions estimées.')
        return etat


class RetraitMoteurs(RetraitPeripheriques):
    def __init__(self, *a, securite, **kw):
        self.securite_moteurs = securite
        self.message_operateur = ''
        super().__init__(*a, simulateur=None, **kw)

    def _actualiser_partenaire(self):
        self.securite_moteurs.battement_travailleur()

    def _injecter(self, action):
        g, can = self.gestion, self.gestion.can
        try:
            # Integration rampe de William dans la borne : Sedrick Noiseux.
            if self.rampe_reelle and action in ('rampe-libre', 'entree', 'avance', 'arrivee-sortie', 'sortie'):
                raise ValueError('Rampe réelle : confirmation opérateur désactivée, attendre la mesure IR')
            if action == 'referencer':
                if (self.etat_service() not in ('ARRET_VERROUILLE', 'HORS_SERVICE')
                        or self.entree.active or self.entree.incident or g.occupe
                        or self.entree.depot.occupe or self.reservations.instantane_service()):
                    raise ValueError('Référencement : hors service, sans transaction en cours/incertaine')
                self.securite_moteurs.referencer()
            elif action == 'rampe-libre':
                if self.etat_service() not in ('ARRET_VERROUILLE', 'HORS_SERVICE') or self.entree.active or g.occupe:
                    raise ValueError('Rampe libre initiale : hors service, sans séquence')
                can.confirmer_rampe(False)
            elif action == 'entree':
                if self.etat_service() != 'EN_SERVICE' or self.entree.active or g.occupe:
                    raise ValueError('Attendre EN_SERVICE sans séquence')
                can.confirmer_rampe(True)
            elif action == 'avance':
                if not self.entree.active or self.entree.barriere.est_ouverte() is not True:
                    raise ValueError('Attendre la barrière ouverte avant de confirmer le franchissement')
                can.confirmer_rampe(False)
            elif action == 'arrivee-sortie':
                if not g._sortie_ouverte or g.etape.value not in (
                        'RESTITUTION', 'RETOUR_NIVEAU_0', 'ATTENTE_PRESENCE_SORTIE', 'ATTENTE_RETRAIT_MANUEL'):
                    raise ValueError('Attendre la restitution réelle avant de confirmer la présence')
                can.confirmer_rampe(True)
            elif action == 'sortie':
                if g.etape.value != 'ATTENTE_RETRAIT_MANUEL':
                    raise ValueError('Attendre le retour mécanique et la confirmation de présence en sortie')
                can.confirmer_rampe(False)
            elif action == 'arret':
                self.supervision.service.adaptateur.arreter()
            elif action == 'fin':
                self.noter('FERMER')
            else:
                raise ValueError('Action non disponible dans le profil moteurs réels')
            self.message_operateur = 'Action prise en compte : ' + action
            self.noter('ACTION_OPERATEUR', action=action, simulation=False)
        except (ValueError, RuntimeError) as e:
            self.message_operateur = str(e)
            self.noter('REFUS', action=action, raison=str(e))
