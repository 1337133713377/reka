<p align="center"><img src="assets/reka_logo.png" alt="REKA" width="420"></p>

# REKA

Console de mixage unique pour Windows : elle pilote **Voicemeeter Potato ou Banana**
(routing, volumes, mutes, VU-mètres) et **REAPER** (effets VST par strip), qui tournent
tous les deux cachés en arrière-plan. L'utilisateur ne voit que la console.

Développé par **Regrettable** et **Zerka**. Merci à **206** pour sa contribution.

![console](https://github.com/1337133713377/reka/releases/download/build-latest/console.png)

## Télécharger l'exécutable

Chaque push construit automatiquement `REKA.exe` sur une machine Windows de GitHub
(onglet **Actions**, workflow *Build Windows*) et le publie dans une release
**build-&lt;branche&gt;** (onglet **Releases**). Rien à installer pour le compiler.

## Prérequis

- Windows 10/11 64 bits
- [Voicemeeter Potato](https://vb-audio.com/Voicemeeter/potato.htm) ou
  [Voicemeeter Banana](https://vb-audio.com/Voicemeeter/banana.htm)
- [REAPER](https://www.reaper.fm/download.php) (6.37 ou plus récent conseillé)

Si l'un des deux manque, l'app affiche un lien de téléchargement, ou permet de
localiser l'exécutable s'il est installé ailleurs.

## Premier lancement : faire passer le son par les effets

Les effets s'appliquent grâce à l'**insert** de Voicemeeter : chaque strip envoie son son
à REAPER, qui le renvoie traité. Une seule chose à régler, une fois :

1. Lance REKA.
2. Clique sur ⚙ (panneau Master) → **Ouvrir les préférences audio de REAPER**.
3. Dans REAPER : *Audio system* = **ASIO**, pilote = **Voicemeeter Insert Virtual ASIO**
   (« Voicemeeter Potato Insert Virtual ASIO » selon la version). Valide, puis ferme les
   réglages : la fenêtre de REAPER se cache de nouveau.

L'app active alors l'insert des strips qui ont une piste REAPER (et le remet comme avant
en partant). Tant que REAPER n'est pas sur ce pilote, l'insert n'est pas activé : le son
passe sans effets plutôt que d'être coupé.

## Projet REAPER

Au premier lancement, REKA ouvre un **projet vierge** : une piste câblée par strip,
aucun effet. Pour ouvrir ton propre projet (ton traitement, tes VST) :

- clique sur le bouton **Projet** du panneau Master (ou ⚙ → *Changer de projet…*) ;
- choisis un projet récent ou **Parcourir…** un `.rpp` ;
- coche **Ouvrir ce projet automatiquement au démarrage** pour qu'il devienne le projet
  par défaut ; coche **Me demander quel projet ouvrir à chaque démarrage** si tu veux
  choisir à chaque lancement.

Le projet s'ouvre tout de suite dans REAPER, sans redémarrer. **Son câblage n'est jamais
modifié** : chaque strip affiche la piste du projet qui écoute ses canaux Voicemeeter
(par exemple une piste dont l'entrée est « Input 1 » ou « Input 1 / Input 2 » va sur
Microphone). Si une strip n'a pas de piste, ajouter un effet dessus en crée une, câblée
sur son insert (désactivable dans ⚙ → Options).

## Utilisation

| Élément | Action |
|---|---|
| Fader | glisser (Maj = fin), molette, double-clic = 0 dB ; de -60 à +12 dB, comme Voicemeeter |
| Knobs Monitor / Mic Out / Discord / Obs | clic = envoi on/off vers A1 / B1 / B2 / A2, glisser ou molette = niveau d'envoi, par pas de 0,5 dB (le nom affiche le pourcentage de la course pendant le réglage), clic droit = 0 dB |
| Nom d'un envoi (sous son knob) | double-clic ou clic droit pour renommer, 16 caractères au plus ; Entrée ou clic ailleurs valide, Échap annule. Le nom désigne le bus : il change sur toutes les strips, l'écran Pulse et les réglages (`voicemeeter.routing`) |
| Intellipan (carré au petit cube rouge) | glisser le cube = régler, double-clic = neutre, clic sur le titre ou clic droit = mode |
| Bouton Apps (strips virtuelles) | volume, mute et niveau de chaque application qui joue sur la strip |
| Pill « Mise à jour » (Master) | apparaît quand une nouvelle version est en ligne ; clic pour l'installer |
| Muet | coupe la strip |
| Pill d'effet | clic = ouvrir/fermer l'interface du plugin, clic droit = bypass / surnom et couleur / mesurer sa charge CPU / supprimer ; **glisser** = le déplacer dans la chaîne ou vers une autre strip (Ctrl = copier) ; point ambre = plugin qui retarde la voix ; survol = vrai nom du plugin, latence, charge |
| Jauges CPU / GPU (Master) | charge du moteur d'effets et de tous ses plugins ; ambre puis rouge quand elle monte ; survol = détail (cœur, mémoire) |
| Emplacement vide (« + ») | ajouter un effet (REAPER, Equalizer APO) ; FL Studio : l'afficher |
| Badge FX ⏻ | bypass de toute la chaîne d'effets de la strip (FL Studio : envoi à l'insert) |
| Bouton ⋯ (à côté du badge FX) | enregistrer la chaîne d'effets dans un fichier à partager, ou en charger une (aussi au clic droit sur le badge FX) |
| Nom de la strip | double-clic ou clic droit pour renommer (renomme aussi la piste REAPER) ; tous les noms : ⚙ → Canaux |
| Knob Casque | volume du bus A1, par pas de 0,5 dB (molette : un cran = 0,5 dB ; double-clic = 0 dB) |
| Pastilles EQ / 3D (sous le knob Casque) | égalisation du casque / son surround virtuel, on/off ; réglages dans ⚙ → Écoute (profil AutoEQ de ton casque, pièce, taille de tête, intensité). Traité par reka-host.exe sur le bus du casque (`voicemeeter.headphone_bus`), quel que soit le moteur d'effets |
| Boutons Voicemeeter / REAPER (Master) | affichent la fenêtre du moteur au premier plan ; re-clic = la recacher (ne la ferme pas avec la croix : le son ou les effets s'arrêteraient) |
| Musique en cours (Master) | pochette, titre et artiste de ce qui joue (Spotify, Deezer, navigateur…), boutons précédent / lecture-pause / suivant |
| Badge de connexion | vert = tout répond ; rouge = le moteur d'effets ou Voicemeeter ne répond plus |
| Bouton Projet | projet REAPER ouvert, clic pour en changer ; FL Studio / Equalizer APO : l'ouvrir |
| Bouton – (Master) | réduire REKA (barre des tâches, ou zone de notification si activé) |
| Bouton ⚙ (Master) | réglages : Général, Canaux, Audio, Apparence, Couleurs, Discord, À propos |

`REKA.exe --demo` ouvre la console avec des moteurs simulés (sans Voicemeeter ni REAPER)
pour la découvrir ; `--demo --host flstudio` (ou `apo`, `none`) montre les autres moteurs
d'effets.

## Moteurs d'effets : REAPER, REKA (intégré), FL Studio, Equalizer APO ou aucun

Au premier lancement, REKA affiche un **menu de sélection** : l'édition de Voicemeeter
(Potato ou Banana) et l'application qui applique les effets aux strips. Chaque choix
indique s'il est installé sur le PC et le délai qu'il ajoute à la voix. On le retrouve dans
⚙ → **Général** (*Voicemeeter* / *Effets*, puis **Redémarrer REKA**), ou en lançant
`REKA.exe --setup`.

| Moteur | Effets | Délai ajouté |
|---|---|---|
| **REAPER** | VST2/VST3/CLAP gérés depuis REKA : ajout, bypass, interface, projets | 2 tampons ASIO (insert) + plugins |
| **REKA (intégré)** | VST2/VST3 64 bits chargés par REKA (reka-host.exe) : ajout, bypass, interface, déplacement | plugins seulement |
| **FL Studio** | réglés dans FL Studio (le « + » d'une strip l'affiche) | 2 tampons ASIO (insert) + plugins |
| **Equalizer APO** | plugins VST2 64 bits gérés depuis REKA, appliqués par Windows | plugins seulement |
| **Aucun** | Voicemeeter seul : volumes, routing, VU | aucun |

- **REKA (intégré)** : rien à installer ni à régler. REKA lance `reka-host.exe` (livré dans
  REKA.exe), qui charge les plugins et se branche dans Voicemeeter par son *audio callback* :
  le son de chaque entrée passe par sa chaîne d'effets dans le même bloc, sans pilote ASIO.
  Un seul programme peut utiliser cet audio callback à la fois. Les plugins proposés sont
  ceux des dossiers VST3 et VST standards (et ceux de `vst.extra_dirs`), « Parcourir… » pour
  un autre. Les chaînes et les réglages de chaque plugin sont enregistrés dans
  `%APPDATA%\REKA\chains.json` et partent dans les `.reka`. Si un plugin plante, REKA
  relance le moteur avec les dernières chaînes ; après plusieurs plantages rapprochés, il
  s'arrête et le signale (retire le plugin fautif). Journal : `reka-host.log`.
- **FL Studio** : REKA le lance (masqué) sur le projet choisi dans ⚙ → Général et le ferme
  en partant. Dans FL Studio, choisis *Voicemeeter Insert Virtual ASIO* (Options → Audio
  settings), puis une piste du mixer par strip, entrée et sortie sur les canaux d'insert de
  la strip (rappelés dans ⚙ → Audio). Le **badge FX** d'une strip envoie alors son son à
  FL Studio : laisse-le éteint tant que la piste n'est pas câblée, sinon la strip est muette.
- **Equalizer APO** : installe-le sur les périphériques Windows des strips (son
  *Configurator*). Les entrées virtuelles ont leur périphérique (*Voicemeeter Input*, *AUX*,
  *VAIO3*) ; pour le micro, choisis-le au premier ajout d'effet ou dans ⚙ → Audio, et coche
  *Entrées WDM en mode partagé* (sinon Windows, donc APO, ne voit pas le son du micro).
  REKA écrit `reka.txt` dans le dossier `config` d'Equalizer APO et ajoute une seule ligne
  `Include: reka.txt` à `config.txt` : le reste de ta configuration n'est pas touché. Les
  réglages des plugins faits dans l'éditeur d'Equalizer APO sont conservés.

## Discord : Rich Presence et micro synchronisé

⚙ → **Discord**. REKA parle au client Discord installé sur le PC (son canal local) : rien ne
passe par un serveur de REKA.

- **Rich Presence** : ton profil affiche « Joue à REKA », deux lignes de texte, depuis combien de
  temps, et un bouton *Télécharger REKA*. Décoche la case pour le couper ; l'activité disparaît
  tout de suite. *Montrer* choisit ce que disent les deux lignes :
  - **Le nombre de VST actifs** (par défaut) : « 4 VST actifs », puis la *Ligne 2*. Un effet
    compte s'il n'est pas en bypass, ni sa chaîne.
  - **La musique en cours** : le titre et l'artiste du morceau qui joue sur le PC, quelle que
    soit l'application (navigateur compris). En pause, le nombre de VST actifs revient. À
    choisir soi-même : la musique n'est jamais envoyée sans ça, et ce choix ne part pas dans
    un `.reka`. L'image devient la **pochette de l'album**, avec le logo de REKA en petit rond en
    bas à droite (au survol : le nombre de VST actifs). Discord veut une adresse web, pas l'image
    de Windows : REKA cherche donc le titre et l'artiste dans le catalogue public de **Deezer**
    (sans compte, et seulement quand un morceau est montré et Discord ouvert). Morceau inconnu : le
    logo de REKA reste.
  - **Un texte fixe** : *Ligne 1* et *Ligne 2* (« Vst » et « talking » au départ ; une ligne 2
    vide montre les moteurs utilisés, « Voicemeeter Potato · REAPER »). C'est le choix gardé
    si tu avais déjà écrit ton propre texte.

  Rien d'autre n'est envoyé : ni tes canaux, ni le nom de tes plugins. Discord limite le nombre
  de changements : si tu passes plusieurs morceaux à la suite, seul le dernier s'affiche.
- **Micro synchronisé** : le **Muet** d'un canal (le micro par défaut) et le micro barré de
  Discord se suivent. *Sens* : dans les deux sens, REKA → Discord seulement, ou Discord → REKA
  seulement. Au lancement, c'est l'état de REKA qui est repris (sauf dans le dernier sens).

La **Rich Presence marche sans rien régler** : REKA utilise son application Discord (celle
dont le nom s'affiche après « Joue à », et qui porte l'image `reka`). Le **micro synchronisé**
demande la tienne :

1. [discord.com/developers](https://discord.com/developers/applications) → **New Application**,
   nomme-la « REKA ». Copie son **Application ID** dans ⚙ → Discord. Pour l'image du profil,
   ajoute une image nommée `reka` dans *Rich Presence → Art Assets*.
2. Onglet **OAuth2** → ajoute la redirection `http://localhost`, puis **Reset Secret** et
   copie le **Client Secret** dans ⚙ → Discord.
3. Coche *Synchroniser le Muet…* : Discord ouvre une fenêtre pour autoriser REKA, une seule
   fois (le jeton est gardé dans `config.json`, et renouvelé tout seul).

Pourquoi sa propre application ? Discord réserve la lecture et le réglage du micro aux
applications qu'il a approuvées, et au propriétaire d'une application (plus les testeurs
qu'il y inscrit, dans *App Testers*). Le Client Secret reste sur le PC : il n'est jamais
exporté avec la config. Un refus ou un réglage manquant est expliqué dans l'onglet, avec le
bouton **Autoriser dans Discord** pour réessayer.

## Export et import de la config

⚙ → **Général** → *Sauvegarde de la config*.

- **Exporter…** écrit un seul fichier `.reka` : thème et couleurs, image d'arrière-plan, noms
  des canaux, routing, état de la console (faders, Muets, envois, Intellipan), options, et le
  **projet REAPER** ouvert, enregistré juste avant (donc les chaînes d'effets et les réglages
  des plugins).
- **Importer…** montre ce que contient le fichier, demande confirmation, remplace les
  réglages puis redémarre REKA. Les réglages d'avant sont gardés dans
  `%APPDATA%\REKA\avant-import.reka`, réimportable pour revenir en arrière.
- **Convertir un projet REAPER…** transforme un `.rpp` en `.reka` pour le **moteur intégré**
  (REKA, sans REAPER) : la config actuelle, le moteur « REKA (intégré) » et les effets du
  projet, piste par piste. Chaque strip reçoit les effets de la piste qui écoute ses canaux
  Voicemeeter (comme avec le moteur REAPER), sinon ceux de la piste qui porte son nom. Sont
  repris : les effets **VST2 et VST3** (FX d'entrée puis FX de la piste, conteneurs mis à
  plat), leurs **réglages**, leur bypass et celui de toute la chaîne. Les effets JS, CLAP, AU
  et les instruments ne sont pas gérés par le moteur intégré : ils sont listés, pas convertis.
  Les plugins sont retrouvés par nom de fichier dans les dossiers VST et dans celui de REAPER
  (ReaEQ, ReaComp…). REKA propose ensuite d'importer le `.reka` tout de suite ; il se partage
  aussi comme n'importe quelle sauvegarde.

Ce qui est propre au PC n'est ni exporté, ni touché par un import : chemins de Voicemeeter,
REAPER et FL Studio, taille de la fenêtre, et les secrets Discord. Un fichier `.reka` peut
donc être partagé. À l'import :

- le projet REAPER est copié dans le dossier de REKA sous le nom « … (importé) » et devient
  le projet par défaut ; ses plugins doivent être installés sur le PC ;
- si l'édition de Voicemeeter de la sauvegarde (Potato / Banana) n'est pas installée, REKA
  garde l'édition actuelle, et n'importe pas le projet REAPER (câblé pour l'autre édition) ;
- le projet FL Studio n'est pas dans la sauvegarde : il reste géré par FL Studio.

## Partager la chaîne d'effets d'une entrée

Le `.reka` emporte toute la config. Pour n'envoyer que les effets d'une entrée (« Voix
radio »), bouton **⋯** à côté du badge FX (sur l'écran Pulse : ce bouton, le menu de l'entrée ou
l'onglet *Effets*) :

- **Enregistrer la chaîne d'effets…** écrit un petit fichier `.rekafx` : les effets dans
  l'ordre, leurs réglages, leur bypass, leur surnom et leur couleur. Le nom du fichier devient celui de la chaîne. Aucun
  chemin de ton PC n'y est écrit.
- **Charger une chaîne d'effets…** montre d'abord la liste des effets du fichier. Ceux qui ne
  sont **pas installés** sur ce PC sont signalés, et le reste se charge quand même. On choisit
  de les ajouter à la suite des effets en place ou de les remplacer ; dans ce cas, les effets
  d'avant sont gardés dans `%APPDATA%\REKA\avant-chargement.rekafx`, à recharger pour revenir
  en arrière.

Les plugins eux-mêmes ne sont pas dans le fichier : ton ami doit les avoir installés. Une chaîne
passe d'un moteur à l'autre quand le plugin s'y charge :

| Moteur | Ce qu'il charge |
|---|---|
| **REAPER** | tous les effets d'une chaîne venue de REAPER (VST2, VST3, CLAP, JS), réglages compris ; VST2 et VST3 venus d'un autre moteur, réglages convertis (vérifie-les à l'oreille) |
| **REKA (intégré)** | VST2 et VST3 |
| **Equalizer APO** | VST2 |

FL Studio range ses effets lui-même : le bouton n'y apparaît pas.

## Entrées et sorties

⚙ → **Audio** → *Entrées et sorties* : le périphérique de chaque entrée matérielle (micro,
carte son, entrée ligne) et de chaque sortie (bus A1, A2…), sans ouvrir Voicemeeter. Chaque
périphérique est proposé par pilote : **WDM** (le plus rapide), **MME** (le plus
compatible), **KS** et **ASIO** (ASIO en sortie : sur A1 seulement). *Aucun périphérique*
libère l'entrée ou la sortie ; *Actualiser la liste* après avoir branché un appareil. Le
changement est immédiat et Voicemeeter le retient.

## Donner un surnom et une couleur à un plugin

Clic droit sur la pill d'un plugin → **Surnom et couleur…** (sur l'écran Pulse aussi, y compris
dans l'onglet *Effets*). « Pro-Q 4 (FabFilter) » devient « Ma voix claire », 40 caractères au plus,
avec une des huit couleurs proposées ou la tienne. Ça ne concerne que ce plugin-là, pas les autres
du même nom, et rien ne change dans le son. Le vrai nom reste dans l'info-bulle, en tête du menu
de Pulse et dans la fenêtre *Surnom et couleur* ; **Tout effacer** le remet.

Le surnom et la couleur suivent le plugin quand il est déplacé, copié (chaque copie peut ensuite
avoir les siens), partagé dans un `.rekafx` ou exporté dans un `.reka`. Une version de REKA plus
ancienne ouvre ces fichiers sans les montrer. Ils sont rangés avec le plugin :

| Moteur | Où |
|---|---|
| **REAPER** | dans le projet `.rpp`, sous l'identifiant du plugin (section `REKA_FX`) ; REAPER lui-même affiche toujours le vrai nom |
| **REKA (intégré)** | dans `%APPDATA%\REKA\chains.json` |
| **Equalizer APO** | dans la config de REKA (`apo.strips`) |

La couleur d'un plugin passe avant celle des plugins de la console ou du canal
(⚙ → Couleurs). FL Studio gère ses effets lui-même : pas de surnom.

## Déplacer un effet à la souris

Attrape la pill d'un plugin et dépose-la où tu veux : plus haut ou plus bas dans sa chaîne
(l'ordre des effets change le son), ou sur la liste d'effets d'une **autre strip**. Un trait
montre où il sera inséré. Le plugin est déplacé **avec ses réglages** ; maintiens **Ctrl** en
déposant pour le copier au lieu de le déplacer.

- **REAPER** : si la strip d'arrivée n'a pas encore de piste, elle est créée comme à l'ajout
  d'un effet (désactivable dans ⚙ → Options).
- **Equalizer APO** : la strip d'arrivée doit avoir son périphérique Windows (⚙ → Audio) ; les
  réglages faits dans l'éditeur d'Equalizer APO suivent le plugin.
- **FL Studio** : les effets se rangent dans FL Studio lui-même.

## Charge CPU et GPU des effets

Le Master affiche deux jauges : le **CPU** et le **GPU** utilisés par le moteur d'effets et
tous ses plugins (REAPER et ses plugins pontés, FL Studio, ou le moteur audio de Windows pour
Equalizer APO). Elles passent à l'ambre puis au rouge quand la charge monte ; au survol :
part d'un seul cœur, mémoire, nombre de processus. Le GPU est celui que montre le
Gestionnaire des tâches (interfaces de plugins accélérées, analyseurs…) ; la jauge n'apparaît
que si Windows le fournit. On les masque dans ⚙ → Apparence → *Afficher la charge CPU / GPU*.

REAPER ne donne pas la charge plugin par plugin à ses scripts. Pour un plugin précis : **clic
droit sur l'effet → Mesurer sa charge CPU**. REKA mesure le moteur avec le plugin, puis sans
(il est désactivé environ 3 secondes, puis réactivé) et affiche la différence, rappelée
ensuite au survol de la pill. Fais passer du son pendant la mesure : beaucoup de plugins ne
consomment presque rien en silence. C'est une estimation, à ± 1 % près.

## Délai de la voix

- Chaque strip affiche à côté de *Effets* le délai ajouté par ses plugins actifs
  (**+2.5 ms**, en ambre au-delà de 3 ms). Un **point ambre** sur un plugin signale un
  plugin à anticipation (limiteur, égaliseur en phase linéaire…) : sur le micro, préfère
  son mode « zéro latence ».
- ⚙ → **Audio** → *Délai de la voix* : délai total du moteur d'effets (tampons + plugins),
  et **Tampon de Voicemeeter** : 512, 256 ou 128 échantillons (WDM et Kernel Streaming).
  Plus petit = voix plus rapide (≈ 2,7 ms de moins par tranche de 128 à 48 kHz), mais plus
  de CPU : si le son craque, remonte d'un cran.
- Le moteur le plus rapide avec effets est **Equalizer APO** (pas d'aller-retour par
  l'insert) ; sans effets, **Aucun**.

## Intellipan

Comme dans Voicemeeter, chaque strip a son **Intellipan** : un carré où l'on déplace un
petit cube rouge.

- **Entrées matérielles** (Microphone, Musique, Autres 1) : 3 modes, choisis en cliquant
  sur le titre du carré (ou clic droit) — **VOIX** (couleur du son, le « Color Panel » de
  Voicemeeter), **POSITION** (panoramique) et **EFFETS** (écho / modulation).
- **Entrées virtuelles** (Appels, Bureau, Autres 2) : **POSITION** (panoramique 5.1).

Le mode choisi est retenu pour chaque strip. Double-clic = retour au neutre.

## Analyseur de spectre

⚙ → **Interface** → *Spectre* : sous chaque Intellipan (ou à côté du fader quand les strips
sont en lignes), le son de la strip après ses effets, des graves (à gauche) aux aigus, en
barres qui retombent doucement avec un chapeau sur les crêtes (FFT de 2048 points, 24 bandes
de 30 Hz à 16 kHz). Il ne change rien au son et ne travaille que quand la fenêtre est
affichée. Sur l'écran Pulse, il prend place dans chaque ligne, entre les VST et le volume
(même réglage, aussi dans **Réglages** → *Affichage* de Pulse). Il marche avec deux moteurs
d'effets :

- **REKA (intégré)** : le moteur calcule lui-même le spectre de chaque strip.
- **REAPER** : REKA installe l'effet JSFX « REKA Spectrum » (`Effects/REKA` de REAPER) et le
  place **en dernier** sur la piste de chaque strip, après tous ses effets. Il laisse passer le
  son tel quel, sans latence, et n'apparaît pas dans la liste des effets de REKA. Il est retiré
  quand l'analyseur s'éteint et avant l'enregistrement du projet à la fermeture. Si la chaîne
  d'une strip est en bypass (badge FX), sa strip n'est plus analysée.

Avec FL Studio, Equalizer APO ou sans moteur d'effets, la case est grisée.

## Volume par application

Sur les strips virtuelles (Appels, Bureau, Autres 2 — les entrées « Voicemeeter Input »,
« Voicemeeter AUX Input », « Voicemeeter VAIO3 Input » de Windows), le bouton **Apps** à
côté de **Muet** affiche le nombre d'applications qui y jouent. Un clic ouvre la liste :
pour chaque application (Discord, Spotify, navigateur, jeu…), son volume, son niveau en
direct et un bouton pour la couper. Ce sont les réglages Windows de l'application (les
mêmes que dans le mélangeur de volume de Windows) : ils sont conservés par Windows.

Pour qu'une application apparaisse sur une strip, choisis la sortie Voicemeeter
correspondante dans l'application ou dans Windows (Paramètres › Son › Mélangeur de volume).
Si tes périphériques ont d'autres noms, indique-les dans `config.json`
(`voicemeeter.app_devices`, un morceau de nom par entrée virtuelle).

## Mises à jour

REKA vérifie au démarrage (puis toutes les 6 heures) si une nouvelle version est en ligne.
Si oui, une pill **Mise à jour** apparaît dans le panneau Master :

- **Mettre à jour** : REKA télécharge le nouvel exe, vérifie qu'il est complet (empreinte
  SHA-256), le met à la place de l'ancien puis redémarre dessus. Réglages et projet REAPER
  sont conservés.
- **Navigateur** : télécharge REKA.exe à la main ; **Plus tard** ; **Ignorer cette
  version** (REKA ne la propose plus, sauf recherche manuelle).

⚙ → **À propos** : version et numéro de build, **Rechercher une mise à jour**, et l'option
**Vérifier les mises à jour au démarrage**. Chaque build GitHub publie, à côté de
`REKA.exe`, un `version.json` (numéro de build, taille, empreinte) que REKA consulte.

## Musique en cours

Le Master affiche la **pochette** de la musique qui joue, son titre et son artiste, avec
les boutons **précédent**, **lecture / pause** et **suivant**. Ce sont les contrôles
média de Windows (ceux de l'écran de verrouillage et de la fenêtre du volume) : ça
marche avec Spotify, Deezer, les navigateurs (YouTube…), le Lecteur multimédia, sans
rien régler. S'il y a plusieurs lecteurs, c'est celui que Windows considère comme
« en cours » qui s'affiche. On peut le masquer : ⚙ → Apparence → *Afficher la musique
en cours dans le Master*.

## Mode léger en jeu

Quand un jeu est au premier plan, REKA coupe ses animations et redessine ses niveaux cinq fois
par seconde au lieu de trente, pour laisser le processeur et la carte graphique au jeu. Le son,
les effets, le Muet et le micro synchronisé avec Discord ne sont pas concernés. L'affichage
normal revient dans les deux secondes quand tu quittes le jeu.

Un jeu, pour REKA, c'est une fenêtre qui couvre tout l'écran (plein écran, ou fenêtre sans
bordure). Un jeu dans une fenêtre ordinaire n'est pas reconnu ; les navigateurs, lecteurs vidéo
et logiciels de présentation en plein écran ne sont pas pris pour des jeux. REKA ne lit rien dans
le jeu : seulement la place de sa fenêtre et le nom de son programme, demandés à Windows toutes
les deux secondes. Activé par défaut : ⚙ → **Interface** → *En jeu* (Pulse : **Réglages** →
*Mode léger en jeu*).

## Écran Pulse

Au premier lancement (après le choix des moteurs), REKA demande l'écran principal :

- **Console REKA** : les strips côte à côte et le Master, avec les styles et les thèmes.
- **Écran Pulse** (repris de VoiceConnector) : tout sur une page, dans le style de REKA
  (thème, couleurs personnalisées, police, arrondis et fond d'écran de la console).
  - **Une ligne par entrée**, comme le style Cantabile : nom, Muet et Solo, ses VST (les pills
    de la console : clic = fenêtre, clic droit = bypass / supprimer / mesurer, glisser =
    déplacer ou copier, « + » = ajouter, badge FX = toute la chaîne), puis le fader et le
    VU-mètre stéréo couchés. La ligne du casque montre l'égaliseur animé (il suit le réglage
    des animations). Avec l'**analyseur de spectre** (voir plus haut), chaque ligne montre
    aussi le spectre de l'entrée, entre ses VST et son volume.
  - **Routing** : les entrées à gauche, les sorties à droite (Monitor, Mic Out, Discord, Obs),
    reliées par des câbles. Tirer un câble envoie l'entrée, cliquer
    dessus le coupe ; trait plein = bus A, tirets = bus B, pointillés ambre = entrée
    virtuelle vers un bus B (risque de boucle). Chaque câble a la couleur du knob d'envoi
    de la console (⚙ → Couleurs, par canal ou pour toute la console) ; le fader, le VU, le
    Muet, le nom et le fond de chaque entrée aussi.
  - À droite : **Entrée sélectionnée** (envois et position de la ligne cliquée) et
    **journal des actions** (au lancement, le logo REKA s'y dessine en ASCII : reflet, onde qui
    défile, devise ; l'image finale seulement si les animations sont coupées). L'onglet **Effets** liste toutes les chaînes, avec un filtre.
  - En haut : **Presets** (enregistrer / rappeler l'état de la console), **Redémarrer**
    (le moteur audio de Voicemeeter), **Tout couper** et **Console REKA**.
  - **Réglages** : une page avec recherche (moteurs, noms des entrées, thème et couleurs,
    fond d'écran, opacité, zone de notification…). *Thème et couleurs* ouvre les onglets
    Apparence et Couleurs de la console : un seul réglage pour les deux écrans.

On change d'écran à chaud dans les réglages : ⚙ → **Interface** → *Écran principal* sur la
console, **Réglages** → *Écran principal* sur Pulse. La pill **Écran Pulse** du Master y
mène aussi en un clic. L'écran choisi est mémorisé (`ui.view` dans `config.json`).
*Me demander à chaque démarrage* (dans la question ou dans ces deux réglages) repose la
question à chaque lancement. `REKA.exe --view pulse` ou `--view console` saute la
question.

La console reste chargée derrière l'écran Pulse : les deux suivent le même Voicemeeter, en
direct. Le Solo de Pulse coupe les autres entrées et rétablit leur état d'avant en
sortant. Pas de compresseur ni de gate dans REKA : Pulse ne les affiche pas.

## Personnaliser l'interface

⚙ → onglet **Apparence** :

- **Thèmes prédéfinis** : 43 thèmes complets à appliquer d'un clic, rangés par catégorie
  (Sobres, Néon & rétro, Chauds, Froids, Nature, Pastel, Éditeurs de code, Clairs), avec un
  filtre et un bouton « Thème au hasard » — Dark Studio Pro, Synthwave, Cyberpunk, Outrun,
  Volcan, Aurore boréale, Forêt, Nord, Dracula, Gruvbox, Catppuccin, Papier, Neige… Beaucoup
  ont leur propre fond (sombre ou clair), pas seulement une couleur d'accent. Un thème règle la couleur d'accent, les couleurs de chaque élément et
  le style des faders et des VU-mètres ; l'arrière-plan et la police sont conservés. Tu peux
  ensuite tout retoucher ; si tu avais choisi des couleurs à la main, REKA demande
  confirmation avant de les remplacer.
- **Thème de couleur** : vert néon, cyan, bleu, violet, rose, rouge, orange, or, blanc, ou
  la pastille arc-en-ciel pour n'importe quelle couleur. Toute l'interface change tout de
  suite (knobs, VU-mètres, boutons, fonds teintés) ; le rouge du Muet et du petit cube
  reste rouge.
- **Suivre la musique** : REKA prend la couleur dominante de la pochette en cours, ajustée pour
  rester lisible. Ton thème n'est pas modifié : il revient quand la musique s'arrête, ou sur une
  pochette en noir et blanc. Les couleurs choisies élément par élément ne bougent pas ; avec un
  style d'interface qui a ses propres couleurs, coche aussi *Garder mes couleurs* (⚙ →
  Interface).
- **Arrière-plan** : *Choisir une image…* (PNG, JPG, WebP…). L'image est copiée dans
  `%APPDATA%\REKA`, cadrée pour remplir la fenêtre, et peut être assombrie (curseur
  *Assombrir l'image*). *Fond d'origine* revient au fond REKA.
- **Opacité des panneaux** : baisse-la pour voir l'image à travers les strips.
- **Fenêtre** : REKA s'ouvre en fenêtre compacte, comme Voicemeeter (juste les strips et
  le Master) ; sa taille et sa position sont mémorisées. *Taille compacte* la remet à sa
  taille d'origine, centrée. Coche *Réduire dans la zone de notification* pour que le
  bouton **–** l'envoie à côté de l'horloge (le son continue ; clic sur l'icône REKA pour
  la rouvrir, clic droit → *Quitter REKA*).

⚙ → onglet **Couleurs** : la couleur de **chaque élément**, indépendamment du thème —
chaque knob d'envoi (Monitor, Mic Out, Discord, Obs), fader, VU-mètres, bouton Muet,
badge FX, pills d'effets, petit cube de l'Intellipan, bouton Apps, nom et fond du canal,
knob Casque, boutons Voicemeeter / REAPER, lecteur de musique. *Appliquer à* : toute la
console, **un seul canal** (prioritaire sur toute la console) ou le Master. *Défaut* revient à
la couleur du thème, *Tout réinitialiser* efface toutes les couleurs choisies (enregistrées
dans `config.json`, `ui.colors`).

## Voicemeeter Potato ou Banana

⚙ → onglet **Général** → *Voicemeeter* : choisis **Potato** (8 entrées, 6 strips) ou
**Banana** (5 entrées, 5 strips), puis **Redémarrer REKA**. REKA lance alors la bonne
édition et ouvre un projet vierge adapté (`session-banana.rpp` pour Banana). Ferme l'autre
édition de Voicemeeter si elle tourne encore. Sur Banana, les knobs d'envoi sont de simples
interrupteurs on/off (Banana n'a pas de niveaux d'envoi par bus).

## Correspondance

| Strip | Potato | Banana |
|---|---|---|
| Microphone | Strip 0 (entrée matérielle 1) — canaux 1/2 | Strip 0 — canaux 1/2 |
| Musique | Strip 1 (entrée matérielle 2) — canaux 3/4 | Strip 1 — canaux 3/4 |
| Appels | Strip 5 (entrée virtuelle 1) — canaux 11/12 | Strip 3 (VAIO) — canaux 7/8 |
| Bureau | Strip 6 (entrée virtuelle 2) — canaux 19/20 | Strip 4 (AUX) — canaux 15/16 |
| Autres 1 | Strip 2 (entrée matérielle 3) — canaux 5/6 | Strip 2 — canaux 5/6 |
| Autres 2 | Strip 7 (entrée virtuelle 3) — canaux 27/28 | — |

Les canaux sont ceux de l'insert Voicemeeter (entrée de la piste REAPER). Modifiable dans
`config.json` (`voicemeeter.strip_maps.potato` / `.banana`, `voicemeeter.routing`).

## Fonctionnement

- **Voicemeeter** : API Remote via `voicemeeterlib`. Un thread lit paramètres et niveaux
  à 30 Hz ; les réglages de l'UI sont envoyés sans bloquer l'interface.
- **REAPER** : un petit script Lua (`assets/reka_bridge.lua`) tourne dans REAPER et
  échange avec l'app par fichiers texte dans `%APPDATA%\REKA\bridge`. Il utilise
  directement l'API de REAPER (ajout d'un plugin par son nom, suppression, bypass,
  ouverture des interfaces, ouverture de projet, sauvegarde). L'OSC natif de REAPER ne
  sait pas faire tout ça et demanderait un réglage manuel.
- Analyseur de spectre avec REAPER : l'effet `assets/reka_spectrum.jsfx` est copié dans
  `Effects\REKA` de REAPER ; le pont l'ajoute en dernier sur les pistes des strips et écrit
  les bandes dans `spectrum.txt` (~15 fois par seconde), via la mémoire partagée de REAPER.
- Le pont est chargé par un bloc ajouté en tête de `Scripts\__startup.lua` de REAPER. Ce
  bloc ne fait rien quand tu lances REAPER toi-même : il ne s'active que si REAPER est
  lancé par REKA.
- Le projet ouvert est sauvegardé à chaque changement d'effet, toutes les 30 s s'il a
  été modifié, et à la fermeture.
- Fenêtres : Voicemeeter et REAPER sont masqués (et re-masqués s'ils réapparaissent).
  Les interfaces des plugins restent visibles et passent au premier plan.
- À la fermeture : sauvegarde du projet, inserts rendus, arrêt de REAPER, puis extinction
  propre de Voicemeeter (`Command.Shutdown`). Un Voicemeeter déjà ouvert avant l'app
  n'est pas fermé : il est simplement ré-affiché.

Relancer `REKA.exe` alors que REKA tourne déjà (par exemple cachée près de l'horloge)
ré-affiche simplement la fenêtre.

Si une autre édition de Voicemeeter est ouverte au démarrage, ou si seule l'autre édition
est installée, REKA propose de l'utiliser directement.

## Fichiers

```
%APPDATA%\REKA\
  config.json      réglages (copie modifiable du config.json livré)
  app.log          journal (3 × 2 Mo)
  session.rpp      projet vierge de REKA (session-banana.rpp pour Banana)
  background.*     image d'arrière-plan choisie
  avant-chargement.rekafx  effets remplacés par la dernière chaîne chargée
  processes.json   processus lancés par l'app (reprise après plantage)
  bridge\          échanges avec le pont Lua
  apo-demo\        configuration Equalizer APO simulée (--demo --host apo)
```

Les données de l'ancien dossier `%APPDATA%\REAPER Mixer` sont reprises automatiquement.

## Dépannage

- **Journal** : ⚙ → *Ouvrir le dossier des journaux* (`app.log`). Mets `"log_level": "DEBUG"`
  dans `config.json` pour plus de détails.
- **« REAPER ne répond pas » au démarrage** : au tout premier lancement, REAPER analyse tes
  plugins, ce qui peut prendre une minute : clique sur *Réessayer*. Vérifie aussi qu'aucune
  fenêtre de REAPER (licence d'évaluation…) n'attend une réponse.
- **Pas d'effet sur le son** : vérifie la carte son de REAPER dans ⚙ (doit indiquer
  « Voicemeeter Insert Virtual ASIO »), et que la piste de la strip est armée en écoute
  (sinon le badge FX l'indique au survol). Si REAPER affiche « [audio device closed] »,
  décoche dans ses préférences *Audio → Close audio device when stopped and application
  is inactive*.
- **Voir Voicemeeter ou REAPER** : ⚙ → cases *Afficher la fenêtre…* (re-masquées à la
  fermeture des réglages).

## Développement

Python 3.11+ (testé en 3.12 et 3.13).

```
cd reaper_mixer
python -m pip install -r requirements.txt pytest
python main.py            # la vraie console
python main.py --demo     # moteurs simulés
python main.py --demo --view pulse   # moteurs simulés, sur l'écran Pulse
python -m pytest tests    # tests (le pont Lua est testé si lua5.4 est installé)
python -m PyInstaller --noconfirm --clean build.spec   # → dist\REKA.exe
```

Moteur intégré (Visual Studio 2022 ou MinGW, CMake 3.21+) : `build.spec` l'embarque s'il
est dans `engine\reka-host.exe`.

```
cd reaper_mixer\native\reka-host
cmake -S . -B build -A x64
cmake --build build --config Release
copy build\Release\reka-host.exe ..\..\engine\
```

Les tests `tests/test_reka_host_native.py` pilotent le vrai `reka-host.exe` avec un vrai
plugin VST2 (`reka-test-gain.dll`) et un faux Voicemeeter qui envoie un signal connu : ils
tournent sous Windows, ou sous Linux avec Wine (variables `REKA_HOST_EXE`,
`REKA_TEST_PLUGIN`, `REKA_FAKE_VOICEMEETER`). `python main.py --demo --host reka` montre la
console avec un moteur intégré simulé.

Avec le Python du Microsoft Store, `pip` peut échouer sur des chemins trop longs : active
les chemins longs (PowerShell administrateur, puis rouvre le terminal) :

```
New-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" -Name LongPathsEnabled -Value 1 -PropertyType DWORD -Force
```

Arborescence :

```
reaper_mixer/
├── main.py                 démarrage, écran de chargement, popups, arrêt
├── core/
│   ├── config.py           config.json (défauts + %APPDATA%\REKA), chemins
│   ├── process_manager.py  moteurs (recherche, lancement, masquage, arrêt), projet REAPER
│   ├── voicemeeter_ctrl.py faders, mutes, routing, envois, insert, VU (30 Hz)
│   ├── reaper_ctrl.py      liaison avec le pont Lua (effets, pistes, projet, carte son)
│   ├── reka_host.py        moteur intégré : lancement de reka-host.exe, protocole, chains.json
│   ├── launch.py           programmes lancés hors du dossier temporaire de l'exe, ménage de ces dossiers
│   ├── reka_engine_fake.py faux reka-host (démo, tests) : référence lisible du protocole
│   ├── chain_file.py       chaîne d'effets d'une entrée : fichier .rekafx
│   ├── reaper_chain.py     conversion entre cette chaîne et les blocs d'effets de REAPER
│   ├── fx_label.py         surnom et couleur d'un plugin
│   ├── game_mode.py        jeu au premier plan (mode léger)
│   ├── vst_scanner.py      liste des plugins (REAPER, cache, dossiers VST3)
│   ├── engine_load.py      charge CPU / GPU / mémoire du moteur d'effets
│   ├── media.py            musique en cours (contrôles média de Windows, WinRT)
│   ├── pulse_model.py      écran Pulse : onglets, presets, journal, géométrie des câbles
│   ├── wallpaper.py        fond d'écran de Pulse (copie dans %APPDATA%\REKA)
│   └── demo.py             moteurs simulés (--demo, --selftest)
├── ui/                     fenêtre, strips, master, knob/fader/VU dessinés, dialogues ;
│                           pulse_*.py : l'écran Pulse ; view_dialog.py : choix de l'écran
├── assets/                 logo et icône REKA, police Inter, pont Lua
├── native/reka-host/       moteur intégré en C++ (VST2, VST3, audio callback de Voicemeeter)
├── tests/                  tests (logique, pont Lua, interface, Win32, vrai reka-host)
├── config.json
├── requirements.txt
└── build.spec
```
