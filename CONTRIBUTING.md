# Contribuer à REKA

## Branches

- `main` est la seule branche durable. Chaque push sur `main` construit `REKA.exe`
  et le publie dans la release **build-latest**, d'où **tous les exe se mettent à
  jour** : `main` doit toujours être prête à partir chez les utilisateurs.
- Une modification se fait sur une branche courte (`feat/…`, `fix/…`, ou celle
  d'une session Claude), puis passe par une pull request vers `main`, fusionnée en
  **squash**. La branche est supprimée après la fusion.
- Les branches lancent les tests et construisent l'exe (artefact du workflow),
  sans rien publier.
- Une release numérotée se fait en poussant un tag `vX.Y.Z` sur `main` : ses notes
  viennent de `reaper_mixer/NOUVEAUTES.md`.

## Messages de commit

Format [Conventional Commits](https://www.conventionalcommits.org/fr/), en français :

```
<type>(<portée>): <résumé à l'infinitif, sans point final>

Corps facultatif : le pourquoi, puis le quoi, lignes de 72 caractères au plus.
```

| Type | Pour |
|---|---|
| `feat` | une fonction nouvelle pour l'utilisateur |
| `fix` | une correction de bug |
| `docs` | README, NOUVEAUTES, captures de `docs/` |
| `style` | thèmes, styles d'interface, apparence sans nouvelle fonction |
| `refactor` | du code réorganisé sans changement visible |
| `test` | des tests seuls |
| `ci` | le workflow GitHub et ses scripts |
| `build` | PyInstaller, CMake, dépendances |
| `chore` | le reste (dépôt, configuration) |

Portées courantes : `console`, `pulse`, `moteur` (reka-host), `reaper`, `effets`,
`ecoute`, `discord`, `maj` (mises à jour), `assistant`, `themes`, `readme`.

Exemples :

```
feat(pulse): afficher le spectre de chaque entrée
fix(moteur): enregistrer chains.json même si Windows le verrouille
docs(readme): ajouter la capture de l'écran Pulse
```

Le titre d'une pull request suit le même format : c'est lui qui devient le commit
sur `main` lors du squash.

## Avant de pousser

```bash
cd reaper_mixer
QT_QPA_PLATFORM=offscreen python -m pytest -q tests
```

Sous Linux, il faut `lua5.4` pour les tests du pont REAPER ; les tests propres à
Windows sont ignorés et tournent dans la CI.

Toute nouveauté visible par l'utilisateur s'ajoute aussi à
`reaper_mixer/NOUVEAUTES.md`, section « Prochaine version » : c'est d'elle que
partent les notes de release et les annonces Discord.
