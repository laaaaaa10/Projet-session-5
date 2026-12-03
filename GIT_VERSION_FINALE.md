# Intégrer cette version dans Git

Le paquet contient le logiciel installable, un bundle Git et un patch de la
finalisation. Les commits d'Edwin, Will et des autres modules restent dans
l'historique; les ajouts d'intégration portent le commentaire Sedrick Noiseux.

Le bundle réunit les branches déjà présentes sur GitHub. Sur le **PC**, après
extraction dans `~/Downloads/ESA_finale_sans_moteurs_Sedrick` :

```bash
cd ~/Projects/Projet-session-5-essai-peripheriques &&
git fetch origin &&
git fetch "$HOME/Downloads/ESA_finale_sans_moteurs_Sedrick/ESA_version_finale.bundle" version-finale-sans-moteurs &&
git switch -c version-finale-sans-moteurs FETCH_HEAD &&
git push -u origin version-finale-sans-moteurs
```

Si Git signale des modifications locales, les conserver avant de changer de
branche. Si la branche existe déjà, ne pas forcer son remplacement : vérifier
son état. Cette procédure ne fusionne pas automatiquement dans `main`.

Le patch `0001-version-finale-sans-moteurs.patch` contient seulement la
finalisation : il s'applique après réunion de `main` et
`integration-t12-peripheriques`. Le bundle est préférable puisqu'il conserve
exactement cette base et son historique de fusion.

L'installation autonome sur le Pi n'exige pas de modifier son dépôt : suivre
`VERSION_SANS_MOTEURS.md` et lancer `bash installer-pi.sh`. Le code est copié
dans un emplacement stable; le dossier extrait peut ensuite être déplacé.
