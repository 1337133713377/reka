# Instructions pour Claude

Lis `CONTRIBUTING.md` avant de committer. En bref :

- Messages de commit au format Conventional Commits, en français :
  `feat(pulse): afficher le spectre de chaque entrée`. Pas de `Update README.md`.
- Un push sur `main` publie l'exe chez tous les utilisateurs (mise à jour
  automatique) : ne pousse jamais sur `main` sans que les tests passent.
- Ne crée pas de release ni de tag : seul le workflow publie `build-latest`, et
  les tags `v*` sont posés à la main.
- Toute nouveauté visible s'ajoute à `reaper_mixer/NOUVEAUTES.md`, section
  « Prochaine version ».
