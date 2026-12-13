#!/usr/bin/env python3
"""Préparer can0 sans transmettre de trame. Intégration : Sedrick Noiseux."""
import json
import subprocess
import time


def preparer(executer=subprocess.run, attendre=time.sleep):
    for _ in range(15):
        resultat = executer(['ip', '-details', '-json', 'link', 'show', 'can0'],
                            capture_output=True, text=True)
        if resultat.returncode == 0:
            break
        attendre(1)
    else:
        raise RuntimeError('can0 absent : vérifier le pilote MCP2515 et le câblage/configuration du Pi')
    lien = json.loads(resultat.stdout)[0]
    info = lien.get('linkinfo', {})
    if info.get('info_kind') != 'can':
        raise RuntimeError('can0 ne correspond pas à une interface CAN')
    if 'UP' in lien['flags']:
        debit = info.get('info_data', {}).get('bittiming', {}).get('bitrate')
        if debit != 500000:
            raise RuntimeError(f'can0 actif à {debit} bit/s : configuration conservée, intervention requise')
        print('can0 déjà actif à 500000 bit/s ; aucune reconfiguration')
        return
    executer(['ip', 'link', 'set', 'can0', 'type', 'can', 'bitrate', '500000',
              'restart-ms', '100'], check=True)
    executer(['ip', 'link', 'set', 'can0', 'up'], check=True)


if __name__ == '__main__':
    preparer()
