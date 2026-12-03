"""Clôture explicite, borne fermée, après restitution ou retrait manuel du véhicule.

Adaptation et intégration : Sedrick Noiseux, 2026-12-03.
Ne charge aucun transport CAN/GPIO/MQTT. T04 reste propriétaire de la clôture.
Les preuves historiques IR ne sont pas réécrites comme des mesures réussies.
"""
import argparse
from contextlib import ExitStack, closing
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile

from api.mecanique_retrait import SortieCloturee
from application.persistance_borne import JournalEntrees
from modules.facturation import FacturationT04, NOM_BASE

ERREUR_ATTENDUE = 'Présence IR de sortie non confirmée'
RESOLUTION = 'SORTIE_CONFIRMEE_PAR_OPERATEUR'
RESOLUTION_MANUELLE = 'VEHICULE_RETIRE_MANUELLEMENT_APRES_INTERRUPTION'


def _ouvrir(chemin, mode='ro'):
    db = sqlite3.connect(chemin.resolve().as_uri() + '?mode=' + mode, uri=True)
    db.row_factory = sqlite3.Row
    return db


def _exiger(condition, message):
    if not condition:
        raise ValueError(message)


def _verifier(dossier, numero, place, *, retrait_manuel=False):
    with ExitStack() as pile:
        bases = {n: pile.enter_context(closing(_ouvrir(dossier / n))) for n in
                 ('mecanique.sqlite3', 'demandes.sqlite3', 'liberations.sqlite3', NOM_BASE)}
        mecanique, demandes, lib, finance = (bases[n] for n in bases)
        lignes = mecanique.execute('SELECT * FROM retraits WHERE transaction_id=?', (numero,)).fetchall()
        _exiger(len(lignes) == 1, 'Un seul retrait mécanique attendu pour ce billet')
        m = dict(lignes[0])
        _exiger(m['place'] == place, 'Place différente du journal mécanique')
        details = json.loads(m['details'])
        resolution = RESOLUTION_MANUELLE if retrait_manuel else RESOLUTION
        resolu = details.get('resolution_operateur', {}).get('type') == resolution
        _exiger(m['etape'] in ('DEFAUT', 'INTERROMPU') or (m['etape'] == 'TERMINE' and resolu),
                'Retrait non interrompu ou terminé par un autre parcours')
        if not retrait_manuel:
            _exiger(details.get('place_liberee') is True and details.get('erreur') == ERREUR_ATTENDUE,
                    'Cet outil traite uniquement le délai de sortie, après libération constatée de la place')
        # Intégration Sedrick Noiseux : le constat manuel remplace la preuve
        # physique manquante, jamais les preuves de paiement. Les anciens
        # indicateurs IR restent inchangés, même après un redémarrage.
        if mecanique.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='interventions_sortie'").fetchone():
            intervention = mecanique.execute('SELECT details FROM interventions_sortie WHERE id=?', (m['id'],)).fetchone()
            if intervention is not None:
                _exiger(json.loads(intervention['details']).get('type') == resolution,
                        'Une résolution différente a déjà commencé pour ce retrait')
        d = demandes.execute('SELECT * FROM demandes WHERE id=?', (m['id'],)).fetchone()
        t = finance.execute('SELECT * FROM transactions WHERE numero=?', (numero,)).fetchone()
        r = finance.execute('SELECT * FROM retraits WHERE id_retrait=?', (m['id'],)).fetchone()
        _exiger(d is not None and t is not None and r is not None, 'Journal T04/T12 incomplet')
        _exiger((d['numero'], d['place'], t['place'], r['numero']) == (numero, place, place, numero),
                'Journaux associés à des places ou billets différents')
        _exiger(d['etape'] in ('PAYE_ATTENTE_MECANIQUE', 'INTERROMPU', 'CLOTURE'),
                'Demande non payée ou paiement incertain')
        _exiger(t['etat'] in ('RETRAIT', 'CLOTUREE') and r['statut'] == 'PAYE'
                and t['id_retrait_paye'] == m['id'] and t['montant_paye'] == r['montant']
                and t['paye_utc'] is not None, 'Paiement intégral corrélé non confirmé par T04')
        preuve = json.loads(d['paiement'] or '{}')
        recu = json.loads(r['paiement'] or '{}')
        _exiger(recu.get('statut') == 'PAIE' and recu.get('type_operation') == 'PAIEMENT'
                and bool(recu.get('id_transaction'))
                and preuve.get('id_operation') == recu.get('id_transaction')
                and preuve.get('id_uart') == recu.get('id_uart')
                and preuve.get('montant_centimes') == recu.get('montant_centimes') == r['montant'],
                'Preuves de paiement T04/T12 absentes ou différentes')
        _exiger(t['id_retrait_cloture'] in (None, m['id']), 'Clôture attribuée à un autre retrait')
        if t['etat'] == 'CLOTUREE':
            _exiger(t['id_retrait_cloture'] == m['id'], 'Clôture T04 non corrélée')
        _exiger(not finance.execute("SELECT 1 FROM retraits WHERE statut IN ('ATTENTE', 'INCERTAIN')").fetchone(),
                'Un autre paiement est en attente ou incertain : intervention distincte nécessaire')
        ancienne = lib.execute('SELECT transaction_id, place FROM liberations WHERE retrait=?', (m['id'],)).fetchone()
        _exiger(ancienne is None or tuple(ancienne) == (numero, place), 'Libération logique conflictuelle')
        if m['etape'] == 'TERMINE':
            _exiger(t['etat'] == 'CLOTUREE' and d['etape'] == 'CLOTURE' and ancienne is not None,
                    'Résolution précédente incomplète ou incohérente')
        return m, details, r['montant']


def _sauvegarder(dossier, numero):
    destination = dossier / 'sauvegardes'
    destination.mkdir(exist_ok=True)
    sauvegarde = Path(tempfile.mkdtemp(prefix=f'retrait-{numero}-', dir=destination))
    for nom in (*JournalEntrees.REQUIS, 'borne.json'):
        source = dossier / nom
        if source.suffix == '.sqlite3':
            with closing(_ouvrir(source)) as db, closing(sqlite3.connect(sauvegarde / nom)) as copie:
                db.backup(copie)  # inclut les données validées d'un éventuel WAL
        else:
            shutil.copy2(source, sauvegarde / nom)
    return sauvegarde


class _PaiementsInterdits:
    def __getattr__(self, nom):
        raise RuntimeError('Aucun appel de paiement autorisé pendant la résolution : ' + nom)


def resoudre(dossier, numero, place, *, appliquer=False, sortie_manuelle_confirmee=False,
             retrait_manuel=False):
    """Diagnostic par défaut. Confirmation = voiture retirée, place et fourche vides.

    Une coupure après la clôture T04 laisse les autres journaux bloqués. Relancer
    explicitement la même commande reprend leur rapprochement avec le même reçu.
    Aucun réarmement, référence moteur ou état T13 n'est modifié.
    """
    dossier = Path(dossier).expanduser().resolve()
    _exiger(type(retrait_manuel) is bool, 'Mode retrait manuel booléen requis')
    _exiger(type(numero) is int and 100000 <= numero <= 999999, 'Billet à six chiffres requis')
    _exiger(type(place) is int and 1 <= place <= 14, 'Place 1 à 14 requise')
    for nom in (*JournalEntrees.REQUIS, 'borne.json', 'borne.lock'):
        _exiger((dossier / nom).is_file(), 'Stockage incomplet : ' + nom)
    with (dossier / 'borne.lock').open('r+') as verrou:
        try:
            fcntl.flock(verrou, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Fermer la borne avant le diagnostic ou la résolution') from None
        m, details, montant = _verifier(dossier, numero, place, retrait_manuel=retrait_manuel)
        resultat = dict(numero=numero, place=place, etape=m['etape'], montant_deja_paye_centimes=montant,
                        erreur=details['erreur'], applique=False)
        if not appliquer:
            return resultat
        _exiger(sortie_manuelle_confirmee is True,
                'Confirmer la voiture retirée, la place vide et la fourche vide avant application')
        if m['etape'] == 'TERMINE':
            return {**resultat, 'applique': True, 'deja_resolu': True}
        sauvegarde = _sauvegarder(dossier, numero)
        intention = dict(type=RESOLUTION_MANUELLE if retrait_manuel else RESOLUTION,
                         utc=datetime.now(timezone.utc).isoformat(),
                         voiture_retiree=True, place_vide=True, fourche_vide=True,
                         sauvegarde=str(sauvegarde), mouvement_rejoue=False, paiement_rejoue=False)
        with closing(_ouvrir(dossier / 'mecanique.sqlite3', 'rw')) as db:
            db.execute('PRAGMA synchronous=FULL')
            with db:
                db.execute('CREATE TABLE IF NOT EXISTS interventions_sortie '
                           '(id TEXT PRIMARY KEY, details TEXT NOT NULL, terminee INTEGER NOT NULL)')
                db.execute('INSERT OR IGNORE INTO interventions_sortie VALUES (?, ?, 0)',
                           (m['id'], json.dumps(intention)))
            # Conserve la confirmation et la sauvegarde initiales en cas de reprise.
            intention = json.loads(db.execute('SELECT details FROM interventions_sortie WHERE id=?',
                                             (m['id'],)).fetchone()[0])
            t04 = FacturationT04(_PaiementsInterdits(), dossier=dossier)
            try:
                recu = t04.cloturer_sortie(m['id'], numero, place)
                _exiger(recu == SortieCloturee(m['id'], numero, place), 'Reçu de clôture non corrélé')
            finally:
                t04.fermer()
            _terminer_journaux(db, dossier, m, details, intention)
        return {**resultat, 'etape': 'TERMINE', 'applique': True, 'sauvegarde': str(sauvegarde),
                'suite': 'Sortie clôturée. Référencement local puis réinitialisation T13 requis.'}


def _terminer_journaux(db, dossier, m, details, intention):
    db.execute('ATTACH DATABASE ? AS demandes', ((dossier / 'demandes.sqlite3').as_uri() + '?mode=rw',))
    db.execute('ATTACH DATABASE ? AS liberation', ((dossier / 'liberations.sqlite3').as_uri() + '?mode=rw',))
    # L'erreur et les confirmations manquantes restent dans l'historique :
    # l'intervention explicite n'est pas présentée comme une réussite des IR.
    details['resolution_operateur'] = intention
    with db:
        message = ('Véhicule retiré manuellement après interruption ; paiement conservé'
                   if intention['type'] == RESOLUTION_MANUELLE else
                   'Sortie constatée manuellement après interruption ; paiement conservé')
        db.execute("UPDATE demandes.demandes SET etape='CLOTURE', message=? WHERE id=?", (message, m['id']))
        db.execute('INSERT OR IGNORE INTO liberation.liberations VALUES (?, ?, ?)',
                   (m['id'], m['transaction_id'], m['place']))
        db.execute("UPDATE retraits SET etape='TERMINE', details=? WHERE id=?",
                   (json.dumps(details), m['id']))
        db.execute('UPDATE interventions_sortie SET terminee=1 WHERE id=?', (m['id'],))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--donnees', type=Path, default=Path.home() / '.local/share/esa/borne-sans-moteurs')
    p.add_argument('--transaction', required=True, type=int)
    p.add_argument('--place', required=True, type=int)
    p.add_argument('--appliquer', action='store_true')
    p.add_argument('--retrait-manuel', action='store_true',
                   help='Clôturer un retrait interrompu après récupération manuelle du véhicule')
    p.add_argument('--confirmer-sortie-manuelle', '--confirmer-vehicule-retire', action='store_true',
                   help='Atteste : véhicule retiré du stationnement, place et fourche vides')
    args = p.parse_args(argv)
    try:
        resultat = resoudre(args.donnees, args.transaction, args.place, appliquer=args.appliquer,
                            sortie_manuelle_confirmee=args.confirmer_sortie_manuelle,
                            retrait_manuel=args.retrait_manuel)
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as e:
        p.exit(1, f'Résolution refusée : {e}\n')
    print(json.dumps(resultat, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
