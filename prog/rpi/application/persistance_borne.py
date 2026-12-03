"""Reprise locale sans rejouer d'action. Adaptation et intégration : Sedrick Noiseux.

T02 et T04 restent les références des comptes et transactions. MQTT publie
leurs états, conformément à l'énoncé ESA §2 et à l'interface T13 §12.1.
Ce journal supplémentaire mémorise l'entrée AVANT toute ouverture de barrière.
"""
from pathlib import Path
import fcntl
import json
import sqlite3
from threading import RLock

from modules.stationnement import EtatPlace, Presence


class JournalEntrees:
    REQUIS = ('comptes.csv', 'operations.csv', 'transactions_t04.sqlite3',
              'demandes.sqlite3', 'mecanique.sqlite3', 'service.sqlite3',
              'liberations.sqlite3', 'entrees.sqlite3')

    def __init__(self, dossier):
        self.dossier = Path(dossier)
        self.dossier.mkdir(parents=True, exist_ok=True)
        if (self.dossier / 'borne.json').exists():
            manquants = [n for n in self.REQUIS if not (self.dossier / n).is_file()]
            if manquants:
                raise ValueError('Stockage incomplet ; restauration nécessaire : ' + ', '.join(manquants))
        self.fichier_verrou = (self.dossier / 'borne.lock').open('a')
        try:
            fcntl.flock(self.fichier_verrou, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.fichier_verrou.close()
            raise RuntimeError('Une borne utilise déjà ces données') from None
        self.verrou = RLock()
        self.db = sqlite3.connect(Path(dossier) / 'entrees.sqlite3', check_same_thread=False)
        self.db.execute('PRAGMA synchronous=FULL')
        with self.db:
            self.db.execute('CREATE TABLE IF NOT EXISTS entrees '
                            '(numero INTEGER PRIMARY KEY, place INTEGER NOT NULL, terminee INTEGER NOT NULL)')

    def noter(self, evenement):
        if evenement['type'] not in ('DEPOT_PREPARE', 'DEPOT_TERMINE'):
            return
        with self.verrou, self.db:
            numero, place = evenement['numero'], evenement['place']
            if evenement['type'] == 'DEPOT_PREPARE':
                self.db.execute('INSERT OR IGNORE INTO entrees VALUES (?, ?, 0)', (numero, place))
                if self.db.execute('SELECT place FROM entrees WHERE numero=?', (numero,)).fetchone()[0] != place:
                    raise ValueError('Numéro de dépôt déjà associé à une autre place')
            else:
                resultat = self.db.execute('UPDATE entrees SET terminee=1 WHERE numero=? AND place=?',
                                           (numero, place))
                if resultat.rowcount != 1:
                    raise RuntimeError('Fin de dépôt sans entrée durable correspondante')

    def restaurer(self, modele, transactions):
        """Ne restaure jamais une ancienne observation IR comme une mesure fraîche."""
        with self.verrou:
            incompletes = {n: p for n, p in self.db.execute(
                'SELECT numero, place FROM entrees WHERE terminee=0')}
        actifs, incidents = {}, []
        for t in transactions:
            if t['etat'] in ('CLOTUREE', 'ANNULEE'):
                continue
            p, n = t['place'], t['numero']
            if type(p) is not int or not 1 <= p <= 14 or p in actifs:
                raise ValueError('Transactions incompatibles : place invalide ou occupée deux fois')
            actifs[p] = t
            if t['etat'] != 'STATIONNEMENT' or n in incompletes:
                incidents.append(f"Billet {n:06d}, place {p} : opération interrompue ({t['etat']})")
        numeros = {t['numero'] for t in transactions}
        if set(incompletes) - numeros:
            raise ValueError('Journal d’entrée sans transaction T04 : restauration nécessaire')
        with modele.verrou:
            for p in range(1, 15):
                t = actifs.get(p)
                etat = EtatPlace.LIBRE if t is None else (
                    EtatPlace.OCCUPEE if t['etat'] == 'STATIONNEMENT'
                    and t['numero'] not in incompletes else EtatPlace.DEFAUT)
                modele.changer_etat(p, etat)
                modele.changer_presence(p, Presence.INCONNU)
        return incidents

    def initialisation_terminee(self):
        # Ce témoin évite de recréer des comptes à zéro historique lorsqu'un
        # fichier d'une installation déjà utilisée a disparu.
        # Les fichiers financiers ont été initialisés par leurs propriétaires.
        manquants = [n for n in self.REQUIS if not (self.dossier / n).is_file()]
        if manquants:
            raise ValueError('Initialisation incomplète : ' + ', '.join(manquants))
        fichier = self.dossier / 'borne.json'
        if not fichier.exists():
            import os
            temporaire = self.dossier / 'borne.json.tmp'
            with temporaire.open('w', encoding='utf-8') as f:
                json.dump({'version': 1, 'fichiers': self.REQUIS}, f)
                f.flush()
                os.fsync(f.fileno())
            temporaire.replace(fichier)
            descripteur = os.open(self.dossier, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(descripteur)
            finally:
                os.close(descripteur)

    def fermer(self):
        with self.verrou:
            self.db.close()
            self.fichier_verrou.close()
