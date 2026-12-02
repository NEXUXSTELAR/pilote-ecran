# pilote-ecran

**Un skill pour [Claude Code](https://claude.com/claude-code) qui lui donne le contrôle complet d'un PC Windows depuis le terminal.**
Voir l'écran, cliquer, taper, remplir des formulaires, se connecter avec des identifiants qu'il ne voit jamais, piloter Excel, Word et Outlook, apprendre une tâche en vous regardant faire. Le tout sans l'application Claude Desktop.

> 🇬🇧 *English summary at the bottom.*

```
Vous :   « Remplis le formulaire d'inscription avec mes infos et connecte-toi à l'intranet »
Claude : formulaire : 5/5 champs remplis (en arrière-plan, votre fenêtre reste devant)
           ✓ Nom → rempli · ✓ Pays → choisi « France » · ✓ Accepter → coché …
         connexion : identifiant ut•••••• · mot de passe •••••• · validé « Se connecter »
```

---

## Sommaire
1. [Ce qu'il sait faire](#ce-quil-sait-faire)
2. [Installation](#installation)
3. [Premiers pas](#premiers-pas)
4. [Comment ça marche](#comment-ça-marche)
5. [Sécurité et vie privée](#sécurité-et-vie-privée)
6. [Référence des commandes](#référence-des-commandes)
7. [Tests](#tests)
8. [Limites](#limites)
9. [FAQ](#faq)

---

## Ce qu'il sait faire

| Domaine | Fonctions |
|---|---|
| 👀 **Voir** | captures (écran, zone zoomée ×4, fenêtre **même cachée**), grille de repérage, **éléments cliquables numérotés** sur l'image, **OCR** (moteur intégré à Windows, ~0,2 s), recherche de texte et d'image, couleur d'un pixel, enregistrement GIF |
| 🧠 **Comprendre l'interface** | lit l'**arbre d'accessibilité** des applications (boutons, champs, listes… par leur nom) et lit **tout le texte** d'une fenêtre sans faire défiler |
| 🫥 **Agir en arrière-plan** | clique, remplit, coche, choisit dans une liste **sans prendre la souris** ni la fenêtre active : vous continuez à travailler |
| 🖱️ **Souris et clavier** | clic simple, double, triple, droit, milieu, précédent/suivant, avec modificateurs ; glisser-déposer ; molette verticale et horizontale ; mouvement fluide ; saisie Unicode (accents, emoji) ; collage instantané ; séquences (`ctrl+s, tab*3, enter`) ; maintien de touches |
| 📝 **Formulaires** | remplit un formulaire entier à partir d'un JSON `{libellé: valeur}` et **vérifie** chaque valeur |
| 🔐 **Connexion** | identifiants dans un **coffre chiffré Windows**, jamais affichés à Claude, avec protection **anti-hameçonnage** |
| 📊 **Office** | Excel (lire, écrire, formules, CSV, PDF), Word (créer depuis du Markdown, lire, remplacer, PDF), Outlook (lire, **brouillons**), PowerPoint (lire, PDF), directement par COM, sans clics |
| 🎓 **Apprentissage** | vous faites une tâche une fois ; il l'enregistre en **routine rejouable** qui vise les boutons par leur nom |
| ⏰ **Surveillance** | sur demande : « préviens-moi quand le calcul est fini », puis notification et action automatique |
| 🛡️ **Garde-fous** | cadre rouge avant chaque clic, **détection des boîtes d'erreur** qui arrête les macros, arrêt d'urgence, journal |
| ⚡ **Rapidité** | mode serveur : **~0,3 s par commande** au lieu de ~1,1 s |
| 🧪 **Isolation** | Windows Sandbox : un bureau jetable pour travailler en vrai parallèle |
| 🔑 **Admin** | mode administrateur à la demande (via l'UAC) |

## Installation

**Prérequis :** Windows 10/11, [Python 3.10+](https://www.python.org/downloads/) avec le lanceur `py`, [Claude Code](https://claude.com/claude-code). Office est facultatif (seulement pour les commandes Office).

```powershell
git clone https://github.com/NEXUXSTELAR/pilote-ecran.git
cd pilote-ecran
powershell -ExecutionPolicy Bypass -File installer.ps1
```

Le script installe les dépendances (`requirements.txt`) et copie le skill dans `%USERPROFILE%\.claude\skills\pilote-ecran`. Redémarrez ensuite Claude Code.

<details><summary>Installation manuelle</summary>

```powershell
py -m pip install -r requirements.txt
xcopy /E /I . "%USERPROFILE%\.claude\skills\pilote-ecran"
py "%USERPROFILE%\.claude\skills\pilote-ecran\scripts\ecran.py" info
```
</details>

## Premiers pas

Parlez simplement à Claude Code. Le skill se déclenche tout seul :

- « Prends le contrôle de l'écran et ouvre les paramètres d'affichage »
- « Lis-moi les 10 derniers mails non lus »
- « Mets ces notes dans le classeur `notes.xlsx`, colonne B »
- « Remplis ce formulaire avec mon nom et mon adresse »
- « Connecte-toi à l'intranet » (après avoir enregistré le compte, voir plus bas)
- « Apprends ma-routine », faites la tâche, puis **Ctrl+Alt+F12**
- « Préviens-moi quand MATLAB a fini »

Vous pouvez aussi utiliser le script directement :

```powershell
$E = "$env:USERPROFILE\.claude\skills\pilote-ecran\scripts"
py "$E\ecran.py" serveur demarrer          # mode rapide
py -S "$E\ec.py" --marques capture        # capture + éléments numérotés
py -S "$E\ec.py" clic-marque 7            # cliquer l'élément n°7
py -S "$E\ec.py" excel lire C:\data\notes.xlsx
```

### Enregistrer un identifiant (vous seul le tapez)
```powershell
py "$E\ecran.py" secret ajouter intranet
```
Une petite fenêtre s'ouvre, où **vous** tapez l'identifiant, le mot de passe et le site attendu (par exemple `intranet.exemple.fr`). Le tout est chiffré dans le *Gestionnaire d'identification* Windows. Claude n'utilise ensuite que le **nom** du compte (`connexion intranet`) et ne voit jamais le mot de passe.

Pour plusieurs comptes à la fois, mettez une ligne par compte dans un fichier texte (`nom ; identifiant ; mot de passe ; site`), puis lancez `secret importer chemin\fichier.txt` : le fichier est importé, **écrasé puis supprimé**.

## Comment ça marche

```
Claude Code ──(Bash)──► ec.py (client léger, ~0,3 s) ──TCP local + jeton──► ecran.py serveur (déjà chargé)
                                         └─ sans serveur : exécute ecran.py directement
ecran.py
 ├─ Win32 / SendInput (ctypes) ...... souris, clavier, fenêtres, presse-papiers, aperçu
 ├─ UI Automation (uiautomation) .... arbre d'accessibilité → actions en arrière-plan
 ├─ Windows.Media.Ocr (WinRT) ....... OCR natif, hors ligne
 ├─ PrintWindow (GDI) ............... capture de fenêtres cachées
 ├─ Gestionnaire d'identification ... coffre à secrets (DPAPI)
 └─ modules : office.py (COM) · apprendre.py (hooks clavier/souris) · surveiller.py
              sandbox.py (Windows Sandbox) · autotest.py
```

**Trois façons d'agir, dans l'ordre de préférence :**
1. **Directe** : Office par COM. C'est le plus rapide et le plus fiable.
2. **Arrière-plan** : l'arbre d'accessibilité (*UI Automation*). Pas de souris, pas de vol de focus. Si une application se met d'elle-même au premier plan, le premier plan vous est rendu aussitôt.
3. **Physique** : vraie souris et vrai clavier, en dernier recours (jeux, 3D, applications sans accessibilité). Un cadre rouge annonce chaque clic.

Les coordonnées sont celles de la **dernière capture** (réduite à 1280 px, ou zoomée). Le script les convertit en pixels réels, avec prise en charge du DPI.

## Sécurité et vie privée

Ce skill donne beaucoup de pouvoir à une IA sur votre machine. Les garde-fous sont dans le code **et** dans les instructions du skill (`SKILL.md`), que Claude doit suivre :

- 🔐 **Mots de passe** : uniquement via le coffre chiffré. Jamais affichés, jamais écrits dans le journal, jamais demandés dans le chat. L'autotest vérifie qu'un mot de passe n'apparaît ni dans la sortie ni dans le journal.
- 🎣 **Anti-hameçonnage** : refus de se connecter si la fenêtre, ou l'**URL** de la barre d'adresse dans un navigateur, ne correspond pas au site enregistré.
- 🧾 **Actions irréversibles** (envoyer, supprimer, payer, publier, soumettre) : Claude décrit l'action et attend votre accord. Outlook ne crée que des **brouillons** par défaut.
- 💸 **Argent** : aucun paiement, virement ni commande.
- 🔗 **Liens** : pas de clic sur les liens des mails ou des PDF, et `lancer` refuse les URL.
- 🤖 **Pas de contournement anti-robot** : pas de CAPTCHA résolu, pas d'imitation d'humain pour tromper une détection.
- 🛑 **Arrêt d'urgence** : souris plaquée dans le **coin haut-gauche**, et toute action est refusée.
- ⚠️ **Boîtes d'alerte** détectées après chaque action ; une macro s'arrête net.
- 🎓 **Apprentissage** : ce que vous tapez dans un champ *mot de passe* n'est **jamais** enregistré. Les routines restent en local (`routines/` est exclu de git).
- 📒 **Journal** de toutes les actions : `%TEMP%\pilote-ecran\journal.log`.
- 🔑 **Mode admin** : uniquement à votre demande, via l'UAC que **vous** acceptez. Arrêté dès la tâche finie.

> ⚠️ Le coffre protège contre l'**affichage accidentel** des secrets. Il ne protège pas contre un programme malveillant qui tournerait sous votre propre compte Windows.

## Référence des commandes

La référence complète, celle que lit Claude, est dans **[SKILL.md](SKILL.md)**. Aperçu :

| Catégorie | Commandes |
|---|---|
| Infos | `info` `fenetres` `processus` `couleur` `inspecter` `reglage` |
| Vision | `capture [--zone/--fenetre/--fond/--ecran tous]` `--grille` `--marques` `ocr` `trouver-texte` `trouver-image` `decouper` `enregistrer` |
| Arbre UI | `elements` `element <clic/remplir/cocher/decocher/deplier/selectionner/lire…>` `lire-texte` `clic-marque` |
| Formulaires | `formulaire '{…}'` `connexion <compte>` `secret <ajouter/liste/supprimer/importer/taper>` |
| Souris | `clic` `deplacer` `glisser` `defiler` `clic-texte` `clic-image` `appuyer-bouton` `relacher-bouton` |
| Clavier | `taper` `coller` `touches` `maintenir` `relacher` |
| Fenêtres | `activer` `fenetre <agrandir/reduire/gauche/droite/centrer/dessus/fermer…>` `bureau` `lancer` `tuer` |
| Système | `pp` (presse-papiers) `volume` `media` `luminosite` `notifier` `parler` `verrouiller` |
| Attendre | `attendre` `attendre-texte` `attendre-disparu` `attendre-fenetre` `attendre-stable` `attendre-image` |
| Office | `excel` `word` `outlook` `powerpoint` |
| Automatiser | `macro` `apprendre` `routine` `surveiller` |
| Infrastructure | `serveur <demarrer [--admin]/arreter/etat>` `sandbox` `autotest` |

`py ecran.py -h` et `py ecran.py <commande> -h` donnent l'aide détaillée.

## Tests

```powershell
py "$env:USERPROFILE\.claude\skills\pilote-ecran\scripts\ecran.py" autotest
```
Le test ouvre une **fenêtre jetable** et vérifie **51 fonctions** en environ 2 minutes : fenêtres, vision, OCR, arbre UI, arrière-plan, coffre, anti-hameçonnage, souris, clavier, alertes, attentes, presse-papiers, serveur, surveillance, Excel, Word, Outlook. Il ne touche à aucun de vos fichiers. Ne touchez pas la souris pendant le test.
`--rapide` saute Office et la surveillance, `--complet` ajoute le son, la voix et les notifications, `--seul <mot>` filtre les tests.

`apprendre` ne peut pas être testé automatiquement, car il ignore volontairement les actions simulées. Essayez-le à la main.

## Limites
- Pas de temps réel (jeux, réflexes) : il agit par étapes.
- UAC, écran de verrouillage : inaccessibles (protection Windows). Fenêtres administrateur : seulement en mode `--admin`.
- Contenus protégés (DRM) : capturés en noir.
- Applications sans accessibilité (jeux, 3D, certains Java/Qt) : seulement OCR, image et clics physiques.
- `capture --fond` ne fonctionne pas sur une fenêtre **réduite**.
- Windows Sandbox doit être activé (Windows Pro/Entreprise : `sandbox activer` affiche la commande).
- OCR : langues installées dans Windows (français et anglais conseillés).

## FAQ

**Pourquoi pas le « computer use » officiel ?** Il passe par l'application Claude Desktop. pilote-ecran tourne dans **Claude Code**, dans le terminal, et ajoute l'arrière-plan, Office, le coffre, l'apprentissage et l'autotest.

**Claude peut-il voir mes mots de passe ?** Non, pas par le skill : le script les injecte directement dans le champ et n'affiche que des `••••`. Ne lui donnez jamais un mot de passe dans le chat.

**Puis-je continuer à travailler pendant qu'il agit ?** Oui pour les actions en arrière-plan (formulaires, `element`, Office, lecture). Non pour les actions physiques, qui utilisent la vraie souris. Pour un vrai parallèle, utilisez `sandbox`.

**Comment l'arrêter tout de suite ?** Plaquez la souris dans le coin haut-gauche de l'écran.

---

### 🇬🇧 English summary
**pilote-ecran** is a [Claude Code](https://claude.com/claude-code) skill (Windows, Python, French-language commands) that lets Claude see and control your desktop from the terminal: screenshots with numbered UI elements, native Windows OCR, UI Automation for **background** actions that don't steal your mouse, form filling, logins from an **encrypted Windows Credential Manager vault** whose secrets are never shown to the AI (with anti-phishing URL checks), direct Excel/Word/Outlook/PowerPoint automation via COM, a **learn-by-demonstration** recorder that produces replayable routines, on-demand watchers, a fast local server mode (~0.3 s per command), admin mode via UAC, Windows Sandbox support, red-frame click previews, automatic error-dialog detection, an emergency stop (mouse to the top-left corner), and a 51-check self-test. Install with `installer.ps1`. MIT licensed.

## Licence
[MIT](LICENSE) © 2026 NEXUXSTELAR. Utilisez-le à vos risques : relisez ce que fait Claude avant de valider une action importante.
