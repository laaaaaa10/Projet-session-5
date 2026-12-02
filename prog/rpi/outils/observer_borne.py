"""Observation CAN Borne et heartbeat de banc.

Adaptation et intégration : Sedrick Noiseux, 2026-12-02.
Aucun mouvement ni billet généré. Réarmement seulement sur demande explicite,
sur banc isolé : 0x050 est diffusé à TOUS les contrôleurs connectés.
"""
import argparse
from queue import Empty, SimpleQueue
import time

from communications.can_bus import ServiceCAN
from modules.heartbeat import EmetteurHeartbeat

IDENTIFIANTS = [0x003, 0x012, 0x040, 0x043, 0x053, 0x230, 0x320, 0x342, 0x351]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--canal', default='can0')
    parser.add_argument('--duree', type=float, default=10, help='durée en secondes')
    parser.add_argument('--heartbeat', action='store_true', help='jouer le Pi sur le banc (application arrêtée)')
    parser.add_argument('--rearmer', type=int, metavar='SEQ', help='envoyer 0x050 [SEQ 01], séquence 0..255')
    parser.add_argument('--banc-isole', action='store_true', help='confirmer que seule la Borne est sur le banc')
    args = parser.parse_args(argv)
    if not 0 < args.duree <= 3600:
        parser.error('durée attendue : 0 < secondes <= 3600')
    if args.rearmer is not None and (not 0 <= args.rearmer <= 255 or not args.heartbeat or not args.banc_isole):
        parser.error('--rearmer requiert une séquence 0..255, --heartbeat et --banc-isole')
    file = SimpleQueue()
    service = ServiceCAN(channel=args.canal)
    service.abonner(IDENTIFIANTS, lambda ident, data: file.put((ident, bytes(data))))
    heartbeat = EmetteurHeartbeat(service)
    borne_vue, resultat_rearmement = False, None
    rearmement_envoye = False
    try:
        service.demarrer()
        debut = time.monotonic()
        # Écouter au moins deux périodes avant de prétendre être le Pi.
        depart_actif = debut + (1.1 if args.heartbeat else 0)
        while time.monotonic() < depart_actif + args.duree:
            maintenant = time.monotonic()
            while True:
                try:
                    ident, data = file.get_nowait()
                except Empty:
                    break
                print(f'{maintenant - debut:6.2f}s  {ident:03X}#{data.hex().upper()}', flush=True)
                if ident == 0x040 and args.heartbeat:
                    raise RuntimeError('Un autre Pi émet déjà 0x040 : arrêter son application avant cet essai.')
                if ident == 0x043 and len(data) == 2:
                    borne_vue = True
                if ident == 0x053 and len(data) == 3 and data[0] == args.rearmer:
                    resultat_rearmement = data[1] == 1 and data[2] == 0
            if args.heartbeat and maintenant >= depart_actif:
                heartbeat.mettre_a_jour()
                if heartbeat.derniere_erreur:
                    raise RuntimeError(heartbeat.derniere_erreur)
                if args.rearmer is not None and not rearmement_envoye:
                    service.envoyer(0x050, bytes([args.rearmer, 1]))
                    rearmement_envoye = True
            time.sleep(0.02)
        if not borne_vue:
            print('ÉCHEC : aucun heartbeat Borne 0x043 observé.')
            return 1
        if args.rearmer is not None and resultat_rearmement is not True:
            print('ÉCHEC : réarmement Borne refusé ou sans réponse corrélée.')
            return 1
        print('Heartbeat Borne observé. Cela ne prouve pas le fonctionnement du papier ou des DEL.')
        return 0
    except (OSError, RuntimeError) as erreur:
        print(f'ÉCHEC : {erreur}')
        return 1
    except KeyboardInterrupt:
        return 130
    finally:
        service.arreter()
        if args.heartbeat:
            print('Heartbeat de banc arrêté : la Borne se verrouillera après 1,5 s sans nouveau heartbeat Pi.')


if __name__ == '__main__':
    raise SystemExit(main())
