Télécharge **REKA.exe** et lance-le. Il faut Voicemeeter (Potato ou Banana) et, pour les
effets, REAPER, FL Studio ou Equalizer APO. REKA se met ensuite à jour toute seule (pill
« Mise à jour » du Master). Pour voir la console sans rien installer : `REKA.exe --demo`.

## 1.1.2

- **Corrigé : le message « Failed to remove temporary directory »** à la fermeture ou au
  redémarrage de REKA. Voicemeeter, REAPER, FL Studio, l'éditeur d'Equalizer APO et le moteur
  d'effets intégré ne verrouillent plus le dossier temporaire de REKA. Si autre chose le bloque
  (un antivirus, par exemple), REKA se ferme quand même, sans message.
- REKA supprime toute seule les anciens dossiers temporaires qu'elle avait laissés sur le PC.
- En installant cette mise à jour depuis une version plus ancienne, le message peut encore
  apparaître **une dernière fois** : clique sur OK.

## 1.1.1

- **Surnom et couleur par plugin** : clic droit sur un effet → **Surnom et couleur…**. « Pro-Q 4 »
  devient « Ma voix claire », en bleu si tu veux, et deux Pro-Q peuvent avoir chacun le leur. Ils
  suivent le plugin quand tu le déplaces ou le copies sur une autre entrée, et partent avec lui
  dans les fichiers `.rekafx` et `.reka`. Le vrai nom reste affiché au survol. Avec REAPER, le
  moteur REKA (intégré) et Equalizer APO, sur la console comme sur l'écran Pulse.
- Un effet coloré mis en bypass a maintenant une teinte plus légère : son nom reste lisible.

## 1.1.0

- **Chaînes d'effets à partager** : le bouton **⋯** à côté du badge FX enregistre les effets
  d'une seule entrée, réglages compris, dans un petit fichier `.rekafx` (« Voix radio », par
  exemple). Envoie-le à un ami : il le charge sur l'entrée de son choix, à la suite de ses
  effets ou à leur place. Les plugins qu'il n'a pas sont listés **avant** le chargement, et le
  reste se charge quand même. Avec REAPER, le moteur REKA (intégré) et Equalizer APO, sur la
  console comme sur l'écran Pulse.
- **Thème qui suit la musique** : ⚙ → Apparence → **Suivre la musique**. REKA prend les
  couleurs de la pochette en cours, toujours assez claires ou foncées pour rester lisibles.
  Ton thème n'est pas modifié : il revient quand la musique s'arrête.
- **Profil Discord vivant** : ton profil montre maintenant le **nombre de VST actifs**. Dans
  ⚙ → Discord → **Montrer**, tu peux préférer la **musique en cours** (titre, artiste et
  **pochette de l'album**, avec le logo de REKA en petit rond) ou garder un texte fixe. La
  pochette est cherchée sur Deezer, avec le titre et l'artiste. La musique n'est jamais affichée
  sans que tu l'aies choisi, et si tu avais écrit ton propre texte, il reste.
- **Mode léger en jeu** : quand un jeu en plein écran (ou en fenêtre sans bordure) est au
  premier plan, REKA coupe ses animations et redessine moins souvent ses niveaux. Le son, les
  effets et le Muet ne changent pas. Se désactive dans ⚙ → Interface → **En jeu**.
- **Conversion d'un projet REAPER** : la reprise des réglages des plugins VST3 d'un `.rpp` est
  corrigée. Si un effet VST3 converti avait perdu ses réglages, reconvertis le projet.
- **Renommer les envois** : double-clic sur Monitor, Mic Out, Discord ou Obs, sous son knob, pour
  lui donner le nom que tu veux. Il change sur toutes les strips, sur l'écran Pulse et dans les
  réglages, et part dans l'export `.reka`.
- **Knobs d'envoi** : le pourcentage s'affiche à la place du nom pendant le réglage, et un clic
  droit remet l'envoi à 0 dB.
- **Corrigé** : en renommant un canal, Échap annule vraiment (le nom tapé était gardé), et un clic
  n'importe où dans la fenêtre valide.

## 1.0.0

- **Projets REAPER → .reka** : ⚙ → Général → **Convertir un projet REAPER…** crée un `.reka`
  à partir d'un `.rpp`. Les effets VST2 / VST3 de chaque piste, avec leurs réglages et leur
  bypass, passent sur le **moteur intégré** : plus besoin de REAPER pour garder ton
  traitement. REKA propose de l'importer tout de suite ; ce qu'il ne peut pas reprendre (JS,
  CLAP, plugins pas installés) est listé.
- **Écran Pulse, au choix** : au lancement, REKA demande sur quel écran s'ouvrir, la console
  habituelle ou l'**écran Pulse**, repris de VoiceConnector. Une seule page : **routing**
  (entrées reliées à Monitor, Mic Out, Discord et Obs par des câbles à tirer ou couper),
  **effets par entrée**, **journal des actions**, **presets**, « Tout couper » et redémarrage
  du moteur audio. Pulse garde le style de REKA : même thème, même police, même fond, et tes
  couleurs de ⚙ → Couleurs (chaque câble et bouton d'envoi a la couleur de son knob, le
  fader, le VU, le Muet et le nom de chaque entrée aussi). On passe de l'un à l'autre à tout
  moment dans les réglages (⚙ → Interface → **Écran principal**, ou Réglages sur Pulse), avec
  la pill **Écran Pulse** du Master ou le bouton **Console REKA** de Pulse.
  Chaque entrée y tient sur une ligne, comme le style Cantabile : ses **VST juste à côté de son
  volume** (ouvrir, bypass, supprimer, glisser, ajouter), son fader et son **VU-mètre** stéréo ;
  la ligne du casque montre l'**égaliseur animé**. Au lancement, le **logo REKA en ASCII** s'anime
  en tête du journal.
  `REKA.exe --view pulse` saute la question.
- **Analyseur de spectre sur chaque strip** (de retour) : le son de chaque entrée, après ses
  effets, des graves aux aigus, en barres qui retombent doucement. ⚙ → Interface → Spectre.
  Avec **REAPER**, un petit effet « REKA Spectrum » se place en dernier sur la piste de chaque
  strip (invisible dans REKA, le son passe tel quel) ; avec le moteur **REKA (intégré)**, c'est
  lui qui calcule. Sur l'**écran Pulse**, le spectre s'affiche dans chaque ligne, entre les VST
  et le volume. Il se met en pause quand la fenêtre est réduite.
- **Styles d'interface** : nouvel onglet ⚙ → Interface. Toute la console change de forme, pas
  seulement de couleur : **Cantabile** (gris plats, angles nets, canaux en lignes façon rack),
  **Lecteur 2000** (métal en relief, afficheurs LCD verts, boutons chromés, égaliseur animé dans
  le Master), **Minimal** (aplats sans bordure, faders en simple barre) ou **REKA** d'origine.
  Un aperçu réel de chaque style avant de l'appliquer.
- **Onze styles de plus** (15 en tout) : **Console analogique** (métal vissé, capuchons de
  couleur, VU-mètre à aiguille), **Rack 19"** (modules vissés, anneaux de LED, afficheurs
  rouges, un canal par unité), **Windows 11** (Mica, curseurs Fluent), **Tactile** (gros
  boutons et knobs pour écran tactile), **Terminal** (vert monospace, pointillés, balayage),
  **Plan d'architecte** (tout au trait blanc sur calque quadrillé), **Pixel 8-bit** (gros
  pixels sans lissage), **Verre** (panneaux translucides sur aurore), **Hi-fi 70s** (façade
  argentée, coffret en noyer, VU à aiguille), **Brutaliste** et **HUD sci-fi**.
- **Disposition** : densité compacte, normale ou aérée ; strips verticales ou **horizontales**
  (une ligne par canal, fader et VU couchés) ; animations activées, réduites ou désactivées.
- **Mode mixte** : garde la forme d'un style avec ton thème et tes couleurs par-dessus.
- **43 thèmes prédéfinis** (au lieu de 12), rangés par catégorie dans ⚙ → Apparence : Sobres,
  Néon & rétro, Chauds, Froids, Nature, Pastel, Éditeurs de code (Nord, Dracula, Gruvbox,
  Solarized, Tokyo Night, Catppuccin, Monokai, One Dark) et **Clairs** (Papier, Neige, Aube).
  Beaucoup ont leur propre fond, pas seulement une couleur d'accent. Filtre par catégorie et
  bouton « Thème au hasard ».
- **Égalisation du casque** : ⚙ → Écoute, tape le modèle de ton casque, et REKA corrige sa
  courbe avec le profil mesuré par AutoEQ (des milliers de casques et d'écouteurs). La courbe
  s'affiche ; un fichier `ParametricEQ.txt` ou une config Equalizer APO s'importent aussi.
- **Son surround virtuel** : chaque canal (jusqu'au 7.1) devient une enceinte placée autour de
  toi, dans la pièce de ton choix (aucune, salon, cinéma), avec la taille de tête et l'intensité
  réglables. Pastilles **EQ** et **3D** sous le knob Casque pour les allumer d'un clic. Marche
  avec tous les moteurs d'effets.
- **Moteur d'effets intégré, sans REAPER** (optionnel) : choisis *REKA (intégré)* dans
  ⚙ → Général → Effets. REKA charge lui-même tes plugins **VST2 et VST3** (64 bits) : ajout,
  bypass, interface, déplacement et copie avec les réglages. Il se branche directement dans
  Voicemeeter : pas de pilote ASIO à choisir, pas de tampon ajouté. Si un plugin plante, le
  moteur redémarre tout seul avec tes chaînes.
- **Chaînes d'effets dans le `.reka`** : avec le moteur intégré, l'export emporte chaque
  chaîne et les réglages de chaque plugin. À l'import, REKA retrouve les plugins installés
  ailleurs sur le disque, et garde les réglages de ceux qui manquent.

## 0.8.0

- **Rich Presence Discord** : ton profil affiche « Joue à REKA », deux lignes de texte que tu
  choisis, depuis combien de temps, et un bouton pour la télécharger. Désactivable dans
  ⚙ → Discord.
- **Micro synchronisé avec Discord** : coupe ton micro dans REKA, le micro barré s'affiche dans
  Discord, et l'inverse. Tu choisis le canal et le sens dans ⚙ → Discord. Il faut ta propre
  application Discord (2 minutes, expliqué dans l'onglet) : Discord réserve ce réglage au
  propriétaire de l'application.
- **Export / import de toute la config** : ⚙ → Général → *Sauvegarde de la config* écrit un
  seul fichier `.reka` (thème, couleurs, image d'arrière-plan, noms des canaux, routing, état
  de la console, projet REAPER avec ses chaînes d'effets). Pour changer de PC, réinstaller
  Windows ou partager tes réglages. Les chemins des moteurs et les secrets Discord n'y sont pas.

## 0.7.0

- **Entrées et sorties au choix** : ⚙ → Audio → *Entrées et sorties* règle le micro ou la carte
  son de chaque entrée, et le périphérique de chaque sortie (A1, A2…), en WDM, KS, MME ou
  ASIO, sans ouvrir Voicemeeter.
- **Charge CPU et GPU des effets** : deux jauges dans le Master montrent ce que consomment le
  moteur d'effets et tous ses plugins. Pour un plugin précis : clic droit sur l'effet →
  *Mesurer sa charge CPU*.
- **Effets déplaçables à la souris** : glisse un plugin plus haut ou plus bas dans sa chaîne,
  ou sur une autre strip ; il garde ses réglages. Ctrl en déposant = le copier.
- **Thèmes prédéfinis** : douze thèmes complets dans ⚙ → Apparence (Synthwave, Braise, Glace,
  Matrix, Or noir, Sakura, Océan, Rubis, Arcade, Monochrome…).

## 0.6.0

- Volume par application, musique en cours dans le Master, mises à jour automatiques,
  moteurs d'effets au choix (REAPER, FL Studio, Equalizer APO ou aucun), couleurs par élément.

REKA est développé par Regrettable et Zerka. Merci à 206 pour sa contribution.
