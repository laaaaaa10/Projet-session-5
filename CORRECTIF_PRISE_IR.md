# Retrait — valider la prise après la rétraction

Adaptation et intégration : **Sedrick Noiseux**, 3 décembre 2026.
Les auteurs des modules existants sont conservés.

## Diagnostic

La photo de l'essai place 2 montre un paiement accepté, puis :
« Véhicule à nouveau détecté dans la place libérée physiquement ».
Sedrick indique que la récupération n'est pas encore terminée.

Le défaut logiciel est reproduit avec le double CAN : après émission du
soulèvement, un événement IR « absent » suffisait à marquer la place libérée.
Un événement « présent » suivant arrêtait donc le retrait alors que le
soulèvement ou la rétraction pouvait encore être en cours.

Les transitions IR de la place 2 transmises pendant les essais montrent que la
détection peut osciller. Elles ne sont pas corrélées à elles seules au mouvement
du retrait arrêté : son journal CAN reste nécessaire pour confirmer le moment
exact. Une réapparition après une prise réellement terminée reste une anomalie.

## Correction

- Pendant le soulèvement et la rétraction, les transitions IR sont enregistrées
  comme observations provisoires.
- Le transport vers la sortie ne commence qu'après acceptation puis fin CAN de
  la rétraction, position du bras rétractée, et observation valide d'absence d'au
  plus 1,5 seconde. Une transition d'absence doit avoir été reçue pendant la
  prise ; un changement découvert seulement par resynchronisation reste refusé.
- Les trames d'un même lot sont toutes traitées avant la décision : une présence
  reçue juste après la fin de rétraction bloque aussi le transport.
- Si la voiture reste détectée, l'app attend dans la limite IR existante, puis
  se met en défaut. Après validation de la prise, une nouvelle présence arrête
  toujours le retrait.
- L'écran affiche « Retrait interrompu » et arrête la roue d'attente lors d'un
  défaut. Le badge de paiement reste affiché uniquement s'il était déjà accepté.

Les délais moteurs, heartbeats, arrêts, facturation et confirmations opérateur
de rampe sont conservés. Aucun firmware STM32 ni protocole CAN n'est modifié.
Les deux indicateurs de prise sont ajoutés aux détails du journal mécanique.

## Retrait déjà interrompu

Ce correctif ne reprend pas un mouvement interrompu et ne clôture pas un billet
déjà payé. La place reste logiquement occupée jusqu'à la clôture confirmée.
Le paiement et les journaux sont conservés.

Pour l'essai en cours : garder le même billet et relever le dernier retrait
dans `mecanique.sqlite3` ainsi que les commandes CAN précédant l'arrêt. Ne pas
recommencer un paiement ni demander un Home avec la voiture encore sur la fourche.
La remise en état de cet essai se traite selon la position réelle et son journal.
Sans option supplémentaire, `resoudre_sortie_operateur` traite uniquement l'ancien
délai de sortie. Son mode explicite de clôture après récupération manuelle est
décrit dans [RETRAIT_MANUEL_APRES_INTERRUPTION.md](RETRAIT_MANUEL_APRES_INTERRUPTION.md).
Il exige le véhicule retiré, la place et la fourche vides, et les preuves de paiement.

## PC — préparer la branche

Télécharger `ESA_correctif_prise_IR_Sedrick.zip` dans `~/Downloads`, puis :

```bash
unzip ~/Downloads/ESA_correctif_prise_IR_Sedrick.zip -d ~/Downloads &&
cd ~/Projects/Projet-session-5-essai-peripheriques &&
git switch integration-moteurs-reels &&
git bundle verify "$HOME/Downloads/ESA_correctif_prise_IR_Sedrick/correctif-prise-ir.bundle" &&
git fetch "$HOME/Downloads/ESA_correctif_prise_IR_Sedrick/correctif-prise-ir.bundle" integration-moteurs-reels &&
git merge --ff-only FETCH_HEAD &&
git push origin integration-moteurs-reels
```

Le bundle nécessite le commit `0a71b49` déjà présent sur cette branche. Si Git
refuse, conserver le message et les modifications locales ; ne pas forcer.
Le patch joint permet de consulter le changement : ne pas appliquer les deux.

## Pi — après traitement du retrait interrompu

Application fermée, récupérer le correctif :

```bash
cd ~/Projects/Projet-session-5-essai-peripheriques &&
git switch integration-moteurs-reels &&
git pull --ff-only &&
bash installer-pi.sh --moteurs-reels
```

L'installation ne résout pas le journal de l'essai interrompu. La procédure de
remise en service dépend de la résolution de cet essai et de la mécanique vide.

## Validation et sources

Le défaut est reproduit puis corrigé en simulation. Les tests couvrent les
transitions pendant les deux mouvements, l'absence périmée, la présence après
rétraction, les réponses moteur incomplètes et le maintien des arrêts légitimes.
L'interface Qt, les parcours intégrés, MQTT et la persistance sont également
vérifiés ; résultats dans [VALIDATION_MOTEURS.md](VALIDATION_MOTEURS.md).
**Le correctif n'a pas encore été testé sur la maquette.**

- Observations : photos et trames CAN fournies par Sedrick pour la place 2.
- Logique : `prog/rpi/modules/retrait.py`.
- Reproduction : `prog/tests/test_t12_prise_ir.py`.
- Écran : `prog/rpi/interface/src/views/ecran_recuperation.py` et
  `prog/rpi/interface/src/controllers/controleur_interface.py`.
