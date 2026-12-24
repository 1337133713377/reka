<div align="center">

<img src="reaper_mixer/assets/reka_mark.png" alt="REKA" width="340">

#  REKA

###  La console de mixage tout-en-un pour Windows
  
 Voicemeeter pour le son, tes plugins VST pour les effets, **une seule fenêtre**  pour tout piloter. 

<br>

[![Version](https://img.shields.io/github/v/release/1337133713377/reka?style=for-the-badge&label=version&color=22c55e)](https://github.com/1337133713377/reka/releases/latest)
[![Téléchargements](https://img.shields.io/github/downloads/1337133713377/reka/total?style=for-the-badge&label=t%C3%A9l%C3%A9chargements&color=3b82f6)](https://github.com/1337133713377/reka/releases)
[![Build](https://img.shields.io/github/actions/workflow/status/1337133713377/reka/build-windows.yml?branch=main&style=for-the-badge&label=build)](https://github.com/1337133713377/reka/actions)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?style=for-the-badge)
[![Licence](https://img.shields.io/badge/licence-tous%20droits%20r%C3%A9serv%C3%A9s-6b7280?style=for-the-badge)](LICENSE)

<br>

<a href="https://github.com/1337133713377/reka/releases/latest/download/REKA.exe">
  <img src="https://img.shields.io/badge/%E2%AC%87%20%20T%C3%A9l%C3%A9charger%20REKA.exe-ef4444?style=for-the-badge" alt="Télécharger REKA.exe" width="330">
</a>

<sub>Un seul fichier, rien à installer · mises à jour automatiques</sub>

<br><br>

[Aperçu](#apercu) · [Démarrer](#demarrer) · [Fonctions](#fonctions) · [Écoute](#ecoute) · [Écran Pulse](#pulse) · [Interface](#interface) · [Thèmes](#themes) · [Discord](#discord) · [Moteurs d'effets](#moteurs) · [Aide](#aide) · [Licence](#licence)

</div>

<a id="apercu"></a>

<p align="center">
  <img src="docs/console.png" alt="La console REKA : six strips, leurs effets, le routing, les faders et le Master" width="100%">
</p>

<br>

## ✨ En bref

<table>
<tr>
<td width="33%" valign="top">

### 🎚️ Une seule console

Faders, mutes, VU-mètres et routing de **Voicemeeter Potato ou Banana**, sans jamais ouvrir sa fenêtre.

</td>
<td width="33%" valign="top">

### 🎛️ Tes VST, strip par strip

Ajoute, coupe, règle et **déplace à la souris** tes plugins VST2, VST3 et CLAP sur chaque entrée. Donne-leur un **surnom et une couleur** : « Pro-Q 4 » devient « Ma voix claire ».

</td>
<td width="33%" valign="top">

### 🔀 Routing en un clic

Quatre knobs par strip : **Monitor, Mic Out, Discord, Obs**. Un clic pour envoyer, un glisser pour doser.

</td>
</tr>
<tr>
<td valign="top">

### 📊 Charge CPU et GPU

Deux jauges montrent ce que coûtent tes effets. Un clic droit **mesure un plugin précis**.

</td>
<td valign="top">

### 🎧 Volume par application

Discord, Spotify, ton jeu, ton navigateur : chacun son volume et son mute, **depuis la strip**.

</td>
<td valign="top">

### 🎨 43 thèmes, 15 styles

Dracula, Cyberpunk, Nord, thèmes clairs… quinze styles d'interface (console analogique, rack, terminal, pixel…), ou **ta couleur pour chaque élément** et ton image de fond.

</td>
</tr>
<tr>
<td valign="top">

### 🎮 « Joue à REKA »

Ton profil Discord montre que tu mixes avec REKA : **nombre de VST actifs**, musique en cours ou ton propre texte. **Désactivable** en un clic.

</td>
<td valign="top">

### 🎙️ Micro synchronisé

Coupe ton micro dans REKA : le **micro barré s'affiche dans Discord**, et l'inverse.

</td>
<td valign="top">

### 💾 Toute ta config dans un fichier

**Exporte et importe** thème, canaux, routing et chaînes d'effets : un seul fichier `.reka`. Ou **les effets d'une seule entrée**, à envoyer à un ami.

</td>
</tr>
</table>

<br>

<a id="demarrer"></a>

## 🚀 Démarrer en 3 étapes

| | Étape | Détail |
|:-:|---|---|
| **1** | **Installe les moteurs** | [Voicemeeter Potato](https://vb-audio.com/Voicemeeter/potato.htm) ou [Banana](https://vb-audio.com/Voicemeeter/banana.htm), et pour les effets [REAPER](https://www.reaper.fm/download.php) (ou FL Studio, ou Equalizer APO). |
| **2** | **Lance REKA** | [Télécharge `REKA.exe`](https://github.com/1337133713377/reka/releases/latest/download/REKA.exe) et ouvre-le. Au premier lancement, tu choisis ton édition de Voicemeeter, ton moteur d'effets, puis ton écran : la **console REKA** ou l'**écran Pulse**. |
| **3** | **Branche les effets** *(une seule fois, avec REAPER)* | ⚙ → **Ouvrir les préférences audio de REAPER** → *Audio system* : **ASIO** → pilote : **Voicemeeter Insert Virtual ASIO**. |

> [!TIP]
> Tu veux juste voir à quoi ça ressemble ? Lance `REKA.exe --demo` : la console s'ouvre avec des moteurs simulés, sans Voicemeeter ni REAPER.

> [!NOTE]
> Il manque un moteur ? REKA te donne le lien de téléchargement, ou te laisse indiquer où il est installé.

<br>

<a id="fonctions"></a>

## 🎛️ Ce que tu peux faire

<table>
<tr>
<td width="56%">
<img src="docs/effets.png" alt="Zone d'effets de trois strips, avec le trait d'insertion pendant un glisser">
</td>
<td valign="top">

### Des effets que tu ranges à la main

- **Clic sur « + »** : ajoute un plugin depuis la liste de tes VST.
- **Clic sur un effet** : ouvre son interface.
- **Glisser** : change son ordre, ou envoie-le sur une autre strip **avec ses réglages**. <kbd>Ctrl</kbd> = copier.
- **Clic droit** : bypass, mesure de sa charge CPU, suppression.
- **Badge FX** : coupe toute la chaîne d'un coup.
- **⋯** : enregistre la chaîne de cette entrée dans un fichier `.rekafx`, ou charge celle d'un ami. Les plugins qui te manquent sont signalés avant.
- **+2.5 ms** : le délai que les plugins ajoutent à ta voix. Un point ambre signale un plugin lent.

</td>
</tr>
</table>

<table>
<tr>
<td valign="top">

### Le spectre de chaque entrée

**⚙ → Interface → Spectre** : sous chaque Intellipan, le son de l'entrée **après ses effets**, des graves (à gauche) aux aigus, en barres qui retombent doucement avec un chapeau sur les crêtes. Pratique pour voir ce que fait ton égaliseur ou si ton micro capte trop de grave.

- **Avec REAPER** : REKA installe l'effet « **REKA Spectrum** » et le place tout seul en dernier sur la piste de chaque strip. Il laisse passer le son tel quel et n'apparaît pas dans tes effets.
- **Avec le moteur REKA (intégré)** : il calcule le spectre lui-même.
- Sur l'**écran Pulse**, il se place dans chaque ligne, entre les VST et le volume. C'est le même réglage pour les deux écrans.
- Il se met en pause quand la fenêtre est réduite.

</td>
<td width="44%">
<img src="docs/spectre.png" alt="Un analyseur de spectre sous l'Intellipan de trois strips">
</td>
</tr>
</table>

<table>
<tr>
<td valign="top">

### Un Master qui dit tout

- **Badge de connexion** : vert, tout répond ; rouge, un moteur a décroché.
- **Projet** : change de projet REAPER à chaud.
- **Voicemeeter / REAPER** : affiche leur fenêtre si tu en as besoin.
- **CPU et GPU** : la charge de tes effets, en ambre puis en rouge quand ça chauffe.
- **Casque** : le volume de ta sortie principale, et ses pastilles **EQ** et **3D**.
- **Musique en cours** : pochette, titre, précédent / pause / suivant.

</td>
<td width="26%">
<img src="docs/master.png" alt="Le haut du Master : connexion, projet, moteurs, jauges CPU et GPU, knob du casque">
</td>
</tr>
</table>

<table>
<tr>
<td width="52%">
<img src="docs/reglages-audio.png" alt="Réglages, onglet Audio : entrées et sorties">
</td>
<td valign="top">

### Tes entrées, tes sorties

Dans ⚙ → **Audio**, choisis sans ouvrir Voicemeeter :

- le **micro ou la carte son** de chaque entrée ;
- le **périphérique de chaque sortie** (A1 pour ton casque, A2 pour OBS…) ;
- le pilote : **WDM** (le plus rapide), **MME** (le plus compatible), **KS** ou **ASIO**.

Et juste en dessous, le **tampon audio** : plus il est petit, plus ta voix arrive vite.

</td>
</tr>
</table>

<details>
<summary><b>🖱️ Tous les gestes de la console</b></summary>

<br>

| Élément | Geste |
|---|---|
| **Fader** | glisser (<kbd>Maj</kbd> = précis) · molette · double-clic = 0 dB |
| **Knob d'envoi** | clic = on/off · glisser ou molette = niveau · clic droit = 0 dB |
| **Nom d'un envoi** (Monitor, Mic Out…) | double-clic = renommer, sur toutes les strips |
| **Intellipan** (carré au cube rouge) | glisser le cube · double-clic = neutre · clic sur le titre = changer de mode |
| **Muet** | coupe la strip |
| **Apps** (strips virtuelles) | volume et mute de chaque application |
| **Effet** | clic = interface · glisser = déplacer · <kbd>Ctrl</kbd> + glisser = copier · clic droit = options |
| **Emplacement « + »** | ajouter un effet |
| **Badge FX** | bypass de toute la chaîne |
| **⋯** (à côté du badge FX) | enregistrer la chaîne d'effets dans un fichier à partager · en charger une |
| **Nom de la strip** | double-clic = renommer |
| **Knob Casque** | volume du casque · double-clic = 0 dB |
| **Pastilles EQ / 3D** (sous le knob Casque) | allumer ou éteindre l'égalisation du casque / le surround virtuel |
| **⚙** | tous les réglages |
| **–** | réduire, dans la barre des tâches ou près de l'horloge |

</details>

<br>

<a id="ecoute"></a>

## 🎧 Écoute au casque

Deux traitements pour ce que **tu entends**, réglés dans ⚙ → **Écoute** et allumés d'un clic
par les pastilles **EQ** et **3D** sous le knob Casque.

<table>
<tr>
<td width="50%" valign="top">

### 🎚️ Ton casque, corrigé

Tape le modèle de ton casque (*HD 600*, *DT 770*, *Arctis Nova*…) : REKA trouve son profil
parmi **des milliers de casques et d'écouteurs mesurés** par la communauté
[AutoEQ](https://github.com/jaakkopasanen/AutoEq), et corrige sa courbe vers un son neutre.
La courbe de la correction s'affiche, et un fichier `ParametricEQ.txt` ou une config
Equalizer APO s'importent aussi.

</td>
<td width="50%" valign="top">

### 🌀 Son surround virtuel

Chaque canal du son devient une **enceinte placée autour de toi** : les pas derrière toi
s'entendent derrière, les dialogues devant. Choisis la **pièce** (aucune, salon, cinéma), la
**taille de tête** et l'**intensité**. En stéréo, le son sort de deux enceintes face à toi
au lieu du milieu de ta tête.

</td>
</tr>
</table>

Ça marche avec **n'importe quel moteur d'effets** et coûte moins de 1 % d'un cœur du
processeur. Pour le vrai 7.1 des jeux : *Paramètres son de Windows* → **Voicemeeter Input** →
*Configurer* → **7.1 Surround**.

<br>

<a id="pulse"></a>

## 🔌 Écran Pulse, au choix

Au lancement, REKA te demande sur quel écran s'ouvrir : la **console REKA** habituelle, ou l'**écran Pulse** (repris de VoiceConnector, notre autre logiciel). Tout tient sur une seule page, avec le style de REKA : même thème, mêmes couleurs, même fond.

<p align="center">
  <img src="docs/ecran-pulse.png" alt="L'écran Pulse : une ligne par entrée avec ses VST, son fader et son VU-mètre, reliée aux sorties par des câbles" width="100%">
</p>

- **Une ligne par entrée**, comme le style Cantabile de la console : nom, Muet et Solo, **ses VST** juste à côté (clic : ouvrir, clic droit : bypass ou supprimer, glisser : déplacer, « + » : ajouter), puis son **fader** et son **VU-mètre** stéréo. La ligne du casque montre l'égaliseur animé.
- **Spectre** (Réglages → Affichage, ou ⚙ → Interface sur la console) : l'analyseur de spectre de chaque entrée s'ajoute à sa ligne, entre ses VST et son volume.
- **Routing** : chaque entrée est reliée par un câble à ses sorties, Monitor, Mic Out, Discord et Obs. Glisse le rond d'une entrée vers une sortie pour l'y envoyer, clique sur un câble pour le couper. Trait plein : sortie physique (A), tirets : sortie virtuelle (B). Clique sur une ligne pour régler ses envois et sa position, à droite.
- **Tes couleurs** : chaque câble et chaque bouton d'envoi a la couleur du knob correspondant dans la console ; fader, VU-mètre, badge FX, Muet, nom et fond de chaque entrée reprennent les couleurs choisies dans **⚙ → Couleurs**.
- **Effets** : l'onglet du même nom liste toutes les chaînes de plugins, avec un filtre.
- **Journal des actions** : tout ce que tu fais, avec l'heure. Au lancement, le logo REKA s'y dessine en ASCII, avec une petite animation.
- **Presets** : enregistre l'état de la console et rappelle-le d'un clic. Aussi : **Tout couper**, **Redémarrer** le moteur audio et **Console REKA** pour revenir à la console.
- **Réglages** : une page avec recherche (moteurs, noms des entrées, thème et couleurs, fond d'écran, opacité des panneaux…).

Tu changes d'écran quand tu veux, dans les réglages : **⚙ → Interface → Écran principal** sur la console, **Réglages → Écran principal** sur Pulse. Le bouton **Écran Pulse** du Master y mène aussi en un clic. La case *Me demander à chaque démarrage* (même endroit) décide si la question revient à chaque lancement. `REKA.exe --view pulse` (ou `console`) ouvre directement l'écran voulu.

<br>

<a id="interface"></a>

## 🖥️ Quinze styles d'interface

⚙ → **Interface** : ce n'est plus seulement la couleur qui change, mais la forme de toute la console. Panneaux, knobs, faders, VU-mètres, police et fond. Chaque style a un aperçu réel avant de l'appliquer.

<table>
<tr>
<td width="33%" align="center"><img src="docs/interface-cantabile.png" alt="Style Cantabile : canaux en lignes, gris plats"><br><b>Cantabile</b><br><sub>logiciel de scène, canaux en lignes</sub></td>
<td width="33%" align="center"><img src="docs/interface-retro.png" alt="Style Lecteur 2000 : métal, LCD verts"><br><b>Lecteur 2000</b><br><sub>métal en relief, LCD, égaliseur animé</sub></td>
<td width="33%" align="center"><img src="docs/interface-minimal.png" alt="Style Minimal : aplats sans bordure"><br><b>Minimal</b><br><sub>DAW moderne, aplats, tout en finesse</sub></td>
</tr>
</table>

<p align="center">
  <img src="docs/interfaces-galerie.png" alt="Les quatorze autres styles d'interface" width="100%">
</p>

<p align="center">
  <sub><b>Console analogique</b> (capuchons de couleur, VU à aiguille) · <b>Rack 19"</b> (modules vissés, afficheurs rouges) ·
  <b>Windows 11</b> · <b>Tactile</b> (grosses cibles) · <b>Terminal</b> · <b>Plan d'architecte</b> · <b>Pixel 8-bit</b> ·
  <b>Verre</b> · <b>Hi-fi 70s</b> (noyer, VU à aiguille) · <b>Brutaliste</b> · <b>HUD sci-fi</b>. Et toujours le style <b>REKA</b> d'origine.</sub>
</p>

<details>
<summary><b>🧩 Régler la disposition</b></summary>

<br>

<img src="docs/reglages-interface.png" alt="Réglages, onglet Interface : les styles avec leur aperçu" width="420" align="right">

- **Densité** : compacte, normale ou aérée.
- **Strips** : verticales (console) ou horizontales (rack, une ligne par canal, fader et VU couchés).
- **Animations** : activées, réduites (sans pulsation ni fondu) ou désactivées.
- **En jeu** : quand un jeu en plein écran ou sans bordure est au premier plan, REKA coupe ses animations et redessine moins souvent les niveaux. Le son n'est pas touché.
- **Garder mes couleurs** : la forme du style, avec ton thème et tes couleurs par-dessus (mode mixte).

Choisir un style applique sa disposition conseillée (Cantabile passe en lignes, Minimal en aéré), que tu peux changer ensuite.

<br clear="right">

</details>

<br>

<a id="themes"></a>

## 🎨 43 thèmes, ou le tien

Un clic dans ⚙ → **Apparence** et toute la console change : couleurs, faders, VU-mètres.

<table>
<tr>
<td width="33%" align="center"><img src="docs/theme-synthwave.png" alt="Thème Synthwave"><br><b>Synthwave</b></td>
<td width="33%" align="center"><img src="docs/theme-braise.png" alt="Thème Braise"><br><b>Braise</b></td>
<td width="33%" align="center"><img src="docs/theme-glace.png" alt="Thème Glace"><br><b>Glace</b></td>
</tr>
<tr>
<td width="33%" align="center"><img src="docs/theme-matrix.png" alt="Thème Matrix"><br><b>Matrix</b></td>
<td width="33%" align="center"><img src="docs/theme-sakura.png" alt="Thème Sakura"><br><b>Sakura</b></td>
<td width="33%" align="center"><img src="docs/theme-arcade.png" alt="Thème Arcade"><br><b>Arcade</b><br><sub>une couleur par canal</sub></td>
</tr>
<tr>
<td width="33%" align="center"><img src="docs/theme-cyberpunk.png" alt="Thème Cyberpunk"><br><b>Cyberpunk</b></td>
<td width="33%" align="center"><img src="docs/theme-dracula.png" alt="Thème Dracula"><br><b>Dracula</b></td>
<td width="33%" align="center"><img src="docs/theme-neige.png" alt="Thème clair Neige"><br><b>Neige</b><br><sub>thème clair</sub></td>
</tr>
</table>

<p align="center">
  <sub>Rangés par catégorie : <b>Sobres</b> (Dark Studio Pro, Graphite, Minuit, Carbone…) ·
  <b>Néon & rétro</b> (Outrun, Vaporwave, Toxique…) · <b>Chauds</b> (Volcan, Crépuscule, Ambre, Café…) ·
  <b>Froids</b> (Aurore boréale, Abysse, Arctique…) · <b>Nature</b> (Forêt, Lavande, Désert, Menthe) ·
  <b>Pastel</b> (Sakura, Bonbon, Pêche) · <b>Éditeurs de code</b> (Nord, Gruvbox, Solarized, Tokyo Night,
  Catppuccin, Monokai, One Dark) · <b>Clairs</b> (Papier, Neige, Aube). Et un bouton « Thème au hasard ».</sub>
</p>

<details>
<summary><b>🖌️ Aller plus loin dans la personnalisation</b></summary>

<br>

<img src="docs/reglages-themes.png" alt="Réglages, onglet Apparence : les thèmes prédéfinis" width="420" align="right">

- **Couleur d'accent** : dix teintes, ou n'importe quelle couleur.
- **Suivre la musique** : REKA prend les couleurs de la pochette en cours. Ton thème revient quand la musique s'arrête.
- **Couleur de chaque élément** : chaque knob, fader, VU-mètre, bouton… pour toute la console, pour un seul canal ou pour le Master.
- **Image d'arrière-plan**, avec assombrissement et transparence des panneaux.
- **Style des faders** : console, rond, fin, vintage.
- **Style des VU-mètres** : LED fines, LED larges, continu.
- **Police** de toute l'interface.

<br clear="right">

</details>

<br>

<a id="discord"></a>

## 🎮 Discord et sauvegarde

| | Où | Ce que ça fait |
|---|---|---|
| **Rich Presence** | ⚙ → Discord | « Joue à REKA » sur ton profil, avec un bouton pour la télécharger. Au choix : le nombre de VST actifs, la musique en cours avec la pochette de l'album, ou un texte fixe. Une case pour le couper. |
| **Chaîne d'effets** | bouton **⋯** de chaque entrée | Les effets d'une seule entrée et leurs réglages dans un fichier `.rekafx`, à envoyer à un ami. Il doit avoir les mêmes plugins : REKA liste ceux qui manquent avant de charger. |
| **Micro synchronisé** | ⚙ → Discord | Le Muet d'un canal et le micro de Discord se suivent, dans le sens que tu choisis. |
| **Export / import** | ⚙ → Général | Toute ta config dans un fichier `.reka` : pour changer de PC, réinstaller Windows ou partager tes réglages. Avec le moteur intégré, tes chaînes d'effets et les réglages de chaque plugin voyagent aussi. **Convertir un projet REAPER…** transforme un `.rpp` en `.reka` pour le moteur intégré (effets VST2 / VST3 et leurs réglages). |

> [!NOTE]
> La Rich Presence marche sans rien régler. Le micro synchronisé demande une **application Discord** à ton nom (gratuite, 2 minutes) : Discord réserve ce réglage au propriétaire de l'application, chacun crée donc la sienne. L'onglet ⚙ → Discord explique les étapes.

<br>

<a id="moteurs"></a>

## 🔌 Cinq moteurs d'effets au choix

| Moteur | Ce que REKA pilote | Délai ajouté à la voix |
|---|---|---|
| **REAPER** *(conseillé)* | plugins VST2 / VST3 / CLAP : ajout, bypass, interface, déplacement, projets | 2 tampons ASIO + plugins |
| **REKA (intégré)** *(nouveau)* | plugins VST2 / VST3 chargés par REKA, sans REAPER : ajout, bypass, interface, déplacement ; chaînes et réglages partagés dans le `.reka` ; reprise des effets d'un projet REAPER | plugins seulement |
| **FL Studio** | lancement et envoi du son ; les effets se règlent dans FL Studio | 2 tampons ASIO + plugins |
| **Equalizer APO** | plugins VST2 64 bits, appliqués directement par Windows | plugins seulement |
| **Aucun** | Voicemeeter seul : volumes, routing, VU-mètres | aucun |

Tu changes de moteur quand tu veux dans ⚙ → **Général** ; REKA redémarre pour l'appliquer.

<br>

<a id="aide"></a>

## ❓ Un souci ?

<details>
<summary><b>Windows affiche « Windows a protégé votre ordinateur »</b></summary>

<br>

`REKA.exe` n'est pas signé numériquement, donc Windows SmartScreen prévient au premier lancement. Clique sur **Informations complémentaires**, puis **Exécuter quand même**.

</details>

<details>
<summary><b>Mes effets ne changent pas le son</b></summary>

<br>

Ouvre ⚙ → **Audio** : la carte son de REAPER doit indiquer **Voicemeeter Insert Virtual ASIO**. Si ce n'est pas le cas, refais l'étape 3 du démarrage. Tant que ce pilote n'est pas choisi, REKA laisse passer le son sans effets plutôt que de le couper.

</details>

<details>
<summary><b>« REAPER ne répond pas » au démarrage</b></summary>

<br>

Au tout premier lancement, REAPER analyse tes plugins et peut mettre une minute : clique sur **Réessayer**. Vérifie aussi qu'aucune fenêtre de REAPER (licence d'évaluation, message) n'attend une réponse.

</details>

<details>
<summary><b>Le son craque</b></summary>

<br>

Remonte le tampon d'un cran dans ⚙ → **Audio** → *Tampon de Voicemeeter*, et regarde les jauges CPU / GPU du Master : un clic droit sur un effet → **Mesurer sa charge CPU** te dit lequel pèse le plus.

</details>

<details>
<summary><b>Comment se font les mises à jour ?</b></summary>

<br>

Toutes seules. REKA vérifie au démarrage puis régulièrement ; quand une version est prête, une pill **Mise à jour** apparaît dans le Master. Un clic, et REKA se remplace puis redémarre en gardant tes réglages.

</details>

<details>
<summary><b>Où sont mes réglages et le journal ?</b></summary>

<br>

Dans `%APPDATA%\REKA` : `config.json` pour les réglages, `app.log` pour le journal. Raccourci : ⚙ → *Ouvrir le dossier des journaux*. Pour les emporter sur un autre PC : ⚙ → **Général** → *Exporter…*

</details>

<br>

📖 **Tout le détail** — Intellipan, projets REAPER, Equalizer APO, correspondance des canaux, fonctionnement interne — est dans la [documentation complète](reaper_mixer/README.md). Les changements de chaque version sont dans les [nouveautés](reaper_mixer/NOUVEAUTES.md).

<br>

## 🛠️ Pour les développeurs

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![PySide6](https://img.shields.io/badge/Qt-PySide6-41CD52?style=flat-square&logo=qt&logoColor=white)
![PyInstaller](https://img.shields.io/badge/build-PyInstaller-1f2430?style=flat-square)
![pytest](https://img.shields.io/badge/tests-pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white)

```bash
cd reaper_mixer
python -m pip install -r requirements.txt pytest
python main.py --demo        # la console avec des moteurs simulés
python -m pytest tests       # les tests
```

Chaque push construit et teste `REKA.exe` sur GitHub ; pousser un tag `v…` publie une release. L'architecture est décrite dans la [documentation complète](reaper_mixer/README.md#développement).

<a id="licence"></a>

## 📜 Licence

REKA est **gratuit à utiliser**, même pour un stream monétisé, mais il **n'est pas open source** : © 2026 Regrettable et Zerka, tous droits réservés.

- ✅ Télécharger `REKA.exe` depuis les [releases officielles](https://github.com/1337133713377/reka/releases), lire le code, proposer une pull request, partager tes `.reka` et tes `.rekafx`.
- ❌ Reprendre le code, l'interface, les thèmes ou le nom dans un autre logiciel, ou redistribuer REKA (modifié ou non) ailleurs.

Le texte complet est dans [LICENSE](LICENSE). Pour une autorisation, ouvre une [issue](https://github.com/1337133713377/reka/issues).

<br>

---

<div align="center">

<img src="reaper_mixer/assets/reka_mark.png" alt="" width="90">

**REKA** est développé par **Regrettable** et **Zerka**

</div>
 
