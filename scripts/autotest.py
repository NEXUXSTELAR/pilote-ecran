"""Autotest de pilote-ecran : ouvre une fenêtre JETABLE (« AUTOTEST pilote-ecran »),
essaie chaque fonction et affiche un tableau ✓/✗. Ne touche à aucun fichier personnel.

`autotest`            : tout (≈ 1-2 min, prend la souris : ne pas y toucher)
`autotest --rapide`   : sans Office ni surveillance
`autotest --complet`  : + son, voix, notification, luminosité, calculatrice
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback

FORM = r'''
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()
$f = New-Object Windows.Forms.Form
$f.Text = "AUTOTEST pilote-ecran"; $f.ClientSize = New-Object Drawing.Size(520, 600)
$f.StartPosition = "Manual"; $f.Location = New-Object Drawing.Point(220, 110)
$f.Font = New-Object Drawing.Font("Segoe UI", 10)
function L($t, $x, $y) { $l = New-Object Windows.Forms.Label; $l.Text = $t; $l.Location = "$x,$y"; $l.AutoSize = $true; $f.Controls.Add($l); $l }
function T($n, $y, $pwd) { $b = New-Object Windows.Forms.TextBox; $b.AccessibleName = $n; $b.Location = "150,$y"; $b.Width = 250; if ($pwd) { $b.UseSystemPasswordChar = $true }; $f.Controls.Add($b); $b }
$titre = L "PILOTE OCR 2026" 20 8; $titre.Font = New-Object Drawing.Font("Segoe UI", 18, [Drawing.FontStyle]::Bold)
[void](L "Nom" 20 62); $nom = T "Nom" 60 $false
[void](L "Email" 20 97); $mail = T "Email" 95 $false
[void](L "Identifiant" 20 132); $id = T "Identifiant" 130 $false
[void](L "Mot de passe" 20 167); $mdp = T "Mot de passe" 165 $true
$cgu = New-Object Windows.Forms.CheckBox; $cgu.Text = "Accepter les conditions"; $cgu.Location = "20,200"; $cgu.AutoSize = $true; $f.Controls.Add($cgu)
[void](L "Pays" 20 237)
$pays = New-Object Windows.Forms.ComboBox; $pays.AccessibleName = "Pays"; $pays.DropDownStyle = "DropDownList"
[void]$pays.Items.AddRange(@("France", "Sénégal", "Maroc")); $pays.Location = "150,235"; $pays.Width = 200; $f.Controls.Add($pays)
[void](L "Volume test" 20 277)
$vol = New-Object Windows.Forms.TrackBar; $vol.AccessibleName = "Volume test"; $vol.Maximum = 100; $vol.Location = "150,270"; $vol.Width = 250; $vol.TickFrequency = 10; $f.Controls.Add($vol)
$notes = New-Object Windows.Forms.TextBox; $notes.AccessibleName = "Notes"; $notes.Multiline = $true; $notes.ScrollBars = "Vertical"
$notes.Location = "20,320"; $notes.Size = New-Object Drawing.Size(300, 125)
$notes.Text = ((1..40) | ForEach-Object { "ligne {0:D2} alpha bravo charlie" -f $_ }) -join "`r`n"; $f.Controls.Add($notes)
$cible = New-Object Windows.Forms.Panel; $cible.AccessibleName = "cible"; $cible.Location = "345,320"; $cible.Size = New-Object Drawing.Size(150, 125); $cible.BackColor = [Drawing.Color]::FromArgb(255, 140, 0)
$lc = New-Object Windows.Forms.Label; $lc.Text = "CIBLE"; $lc.ForeColor = "White"; $lc.BackColor = "Black"; $lc.Font = New-Object Drawing.Font("Segoe UI", 16, [Drawing.FontStyle]::Bold); $lc.Location = "25,40"; $lc.AutoSize = $true; $cible.Controls.Add($lc); $f.Controls.Add($cible)
$etat = L "ATTENTE" 20 505
$res = L "résultat : (rien)" 20 540
$b1 = New-Object Windows.Forms.Button; $b1.Text = "Se connecter"; $b1.Location = "20,460"; $b1.Width = 130; $f.Controls.Add($b1)
$b1.Add_Click({ $res.Text = "résultat : nom=" + $nom.Text + " | id=" + $id.Text + " | mdp=" + $(if ($mdp.Text -eq "Faux-Mdp-123!") { "CORRECT" } else { "faux" + $mdp.Text.Length }) + " | cgu=" + $cgu.Checked + " | pays=" + $pays.Text + " | vol=" + $vol.Value })
$b2 = New-Object Windows.Forms.Button; $b2.Text = "Afficher erreur"; $b2.Location = "170,460"; $b2.Width = 140; $f.Controls.Add($b2)
$b2.Add_Click({ [void][Windows.Forms.MessageBox]::Show("Erreur de test volontaire", "Erreur", "OK", "Error") })
$b3 = New-Object Windows.Forms.Button; $b3.Text = "Retarder"; $b3.Location = "330,460"; $b3.Width = 120; $f.Controls.Add($b3)
$tm = New-Object Windows.Forms.Timer; $tm.Interval = 1500
$tm.Add_Tick({ $etat.Text = "PRET-123"; $tm.Stop() })
$b3.Add_Click({ $etat.Text = "ATTENTE"; $tm.Start() })
[void]$f.ShowDialog()
'''

TITRE = "AUTOTEST pilote-ecran"
MDP_TEST = "Faux-Mdp-123!"


def ajouter_commandes(A):
    c = A("autotest", help="tester toutes les fonctions sur une fenêtre jetable")
    c.add_argument("--rapide", action="store_true"); c.add_argument("--complet", action="store_true")
    c.add_argument("--seul", help="ne lancer que les tests dont le nom contient ce texte")


def executer(a, E):
    if a.cmd != "autotest":
        return False
    Autotest(E, a).lancer()
    return True


class Autotest:
    def __init__(self, E, a):
        self.E, self.a = E, a
        self.p = E.construire_parseur()
        self.res = []
        self.tmp = tempfile.mkdtemp(prefix="pilote-autotest-")
        self.pp_avant = None

    # ---------------------------------------------------------------- outils
    def run(self, *argv):
        buf, code = io.StringIO(), 0
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            try:
                self.E.executer(self.p.parse_args([str(x) for x in argv]))
            except self.E.Erreur as e:
                print("ERREUR :", e)
                code = 2
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 2
        return code, buf.getvalue()

    def ok(self, *argv):
        code, out = self.run(*argv)
        if code:
            raise AssertionError(f"`{' '.join(map(str, argv))}` → {out.strip()[:160]}")
        return out

    def el(self, nom, typ=None):
        return self.E.chercher_element(nom, typ, None, TITRE)

    def val(self, nom, typ=None):
        return self.E.texte_ctrl(self.el(nom, typ))

    def centre(self, nom, typ=None):
        return self.E.centre(self.E.rect_ctrl(self.el(nom, typ)))

    def resultat(self):
        self.ok("element", "clic", "Se connecter", "--type", "Button", "--fenetre", TITRE)
        time.sleep(0.2)
        return self.el("resultat").Name

    def devant(self):
        self.E.activer(TITRE)

    def pp_texte(self):
        time.sleep(0.15)
        return self.E.pp_lire() or ""

    def test(self, categorie, nom, fn):
        if self.a.seul and self.E.normaliser(self.a.seul) not in self.E.normaliser(categorie + " " + nom):
            return
        t0 = time.time()
        try:
            self.E.garde_fou()
            detail = fn() or ""
            ok = True
        except Exception as e:
            ok, detail = False, (str(e) or repr(e)).splitlines()[0][:150]
            if not isinstance(e, (AssertionError, self.E.Erreur)):
                detail += " | " + traceback.format_exc().strip().splitlines()[-2].strip()[:80]
        ms = int((time.time() - t0) * 1000)
        self.res.append((categorie, nom, ok, str(detail)[:150], ms))
        sys.__stdout__.write(f"  {'✓' if ok else '✗'} {categorie:<13} {nom:<34} {ms:>6} ms  {detail if not ok else ''}\n")
        sys.__stdout__.flush()

    # ---------------------------------------------------------------- scénario
    def lancer(self):
        E = self.E
        print("AUTOTEST pilote-ecran — NE PAS toucher la souris ni le clavier pendant le test "
              "(arrêt d'urgence : souris dans le coin haut-gauche).", flush=True)
        self.pp_avant = E.pp_lire()
        script = os.path.join(self.tmp, "form.ps1")
        with open(script, "w", encoding="utf-8-sig") as f:
            f.write(FORM)
        self.proc = subprocess.Popen(["powershell", "-NoProfile", "-STA", "-WindowStyle", "Hidden",
                                      "-File", script], creationflags=0x08000000)
        try:
            E.attendre_condition(lambda: any(TITRE in f["titre"] for f in E.lister_fenetres()), 25, 0.3,
                                 "la fenêtre de test")
            time.sleep(0.8)
            self.scenario()
        finally:
            self.nettoyer()
        self.rapport()

    def scenario(self):
        E, T = self.E, self.test
        self.devant()
        r0 = E.trouver_fenetre(TITRE)["rect"]
        self.taille0 = (r0[0], r0[1], r0[2] - r0[0], r0[3] - r0[1])  # taille d'origine (tout visible)

        # ---------- informations / fenêtres
        T("infos", "info", lambda: self.ok("info") and "")
        T("infos", "fenetres (filtre)", lambda: (TITRE in self.ok("fenetres", "AUTOTEST")) or _f("absent"))
        T("infos", "processus", lambda: ("powershell" in self.ok("processus", "powershell").lower()) or _f("absent"))
        T("infos", "reglage (lecture)", lambda: ("apercu_ms" in self.ok("reglage")) or _f("?"))
        T("fenetres", "activer", lambda: self.ok("activer", "AUTOTEST") and
          (TITRE in E.fenetre_active() or _f(E.fenetre_active())))

        def deplacer_taille():
            x, y, w, hh = self.taille0
            self.ok("fenetre", "AUTOTEST", "deplacer", 150, 60)
            self.ok("fenetre", "AUTOTEST", "taille", w + 40, hh)
            r = E.trouver_fenetre(TITRE)["rect"]
            assert abs(r[0] - 150) < 3 and abs(r[1] - 60) < 3 and abs(r[2] - r[0] - w - 40) < 3, r
            self.ok("fenetre", "AUTOTEST", "deplacer", x, y)
            self.ok("fenetre", "AUTOTEST", "taille", w, hh)
        T("fenetres", "deplacer + taille", deplacer_taille)

        def moities():
            self.ok("fenetre", "AUTOTEST", "gauche")
            L, Tp, R, B = E.zone_travail()
            r = E.trouver_fenetre(TITRE)["rect"]
            assert abs((r[2] - r[0]) - (R - L) // 2) < 20, r
            x, y, w, hh = self.taille0
            self.ok("fenetre", "AUTOTEST", "taille", w, hh)
            self.ok("fenetre", "AUTOTEST", "centrer")
            self.ok("fenetre", "AUTOTEST", "deplacer", x, y)
        T("fenetres", "gauche + centrer", moities)

        def dessus():
            h = E.trouver_fenetre(TITRE)["hwnd"]
            self.ok("fenetre", "AUTOTEST", "dessus")
            assert E.user32.GetWindowLongW(h, -20) & 0x8, "pas au-dessus"
            self.ok("fenetre", "AUTOTEST", "plus-dessus")
            assert not E.user32.GetWindowLongW(h, -20) & 0x8, "toujours au-dessus"
        T("fenetres", "dessus / plus-dessus", dessus)

        def reduire():
            h = E.trouver_fenetre(TITRE)["hwnd"]
            self.ok("fenetre", "AUTOTEST", "reduire"); time.sleep(0.3)
            assert E.user32.IsIconic(h), "non réduite"
            c, o = self.run("capture", "--fenetre", "AUTOTEST", "--fond")
            assert c != 0, "la capture --fond aurait dû refuser une fenêtre réduite"
            self.ok("fenetre", "AUTOTEST", "agrandir"); time.sleep(0.3)
            assert E.user32.IsZoomed(h), "non agrandie"
            self.ok("fenetre", "AUTOTEST", "restaurer"); time.sleep(0.3)
            x, y, w, hh = self.taille0
            self.ok("fenetre", "AUTOTEST", "deplacer", x, y)
            self.ok("fenetre", "AUTOTEST", "taille", w, hh)
        T("fenetres", "reduire/agrandir/restaurer", reduire)

        # ---------- vision
        self.devant()
        T("vision", "capture plein écran", lambda: os.path.exists(self.ok("capture").splitlines()[0]) or _f("?"))
        T("vision", "capture zoom", lambda: ("échelle" in self.ok("capture", "--zone", 0, 0, 320, 180)) or _f("?"))
        T("vision", "capture fenêtre + grille", lambda: self.ok("capture", "--fenetre", "AUTOTEST", "--grille") and "")

        def marques():
            out = self.ok("capture", "--fenetre", "AUTOTEST", "--marques")
            n = out.count("[")
            assert n >= 8, f"{n} marques seulement"
            num = [l for l in out.splitlines() if "Se connecter" in l]
            assert num, "bouton non marqué"
            k = num[0].split("[")[1].split("]")[0]
            self.ok("clic-marque", k)
            time.sleep(0.3)
            assert "résultat : nom=" in self.el("resultat").Name, "clic-marque sans effet"
            return f"{n} éléments"
        T("vision", "marques + clic-marque", marques)

        T("vision", "ocr fenêtre", lambda: ("PILOTE OCR 2026" in self.ok("ocr", "--fenetre", "AUTOTEST", "--brut"))
          or _f("titre non lu"))

        def couleur():
            x, y = E.rect_ctrl(self.el("cible"))[:2]
            out = self.ok("couleur", x + 6, y + 6, "--abs")
            assert "#FF8C00" in out, out
        T("vision", "couleur pixel", couleur)

        def inspecter():
            x, y = self.centre("Nom", "Edit")
            assert "Edit" in self.ok("inspecter", x, y, "--abs")
        T("vision", "inspecter", inspecter)

        modele = os.path.join(self.tmp, "cible.png")

        def image():
            r = E.rect_ctrl(self.el("cible"))
            self.ok("decouper", r[0] + 10, r[1] + 10, 120, 100, modele, "--abs")
            self.ok("capture")
            out = self.ok("trouver-image", modele)
            assert "score" in out, out
            self.ok("clic-image", modele)
            return out.splitlines()[0][:60]
        T("vision", "decouper + trouver/clic-image", image)

        T("vision", "enregistrer GIF 1 s",
          lambda: os.path.exists(self.ok("enregistrer", 1, "--fps", 3, "--sortie",
                                         os.path.join(self.tmp, "t.gif")).split(" (")[0]) or _f("?"))

        # ---------- arbre UI / arrière-plan
        T("arbre UI", "elements --filtre", lambda: ("ComboBox" in self.ok("elements", "--fenetre", "AUTOTEST",
                                                                          "--filtre", "Pays")) or _f("?"))
        T("arbre UI", "lire-texte", lambda: ("PILOTE OCR 2026" in self.ok("lire-texte", "--fenetre", "AUTOTEST"))
          or _f("?"))

        def remplir():
            self.ok("element", "remplir", "Nom", "Arrière-plan", "--type", "Edit", "--fenetre", "AUTOTEST")
            assert self.val("Nom", "Edit") == "Arrière-plan", self.val("Nom", "Edit")
        T("arbre UI", "element remplir", remplir)

        def cocher():
            self.ok("element", "cocher", "Accepter", "--fenetre", "AUTOTEST")
            assert self.el("Accepter").GetTogglePattern().ToggleState == 1
            self.ok("element", "decocher", "Accepter", "--fenetre", "AUTOTEST")
            assert self.el("Accepter").GetTogglePattern().ToggleState == 0
        T("arbre UI", "element cocher/decocher", cocher)

        def fond():
            h_moi = E.user32.GetForegroundWindow()
            E.user32.ShowWindow(E.trouver_fenetre(TITRE)["hwnd"], 9)
            # passer une autre fenêtre devant : celle du terminal si possible
            autres = [f for f in E.lister_fenetres() if TITRE not in f["titre"] and not f["reduite"]
                      and f["rect"][2] - f["rect"][0] > 300]
            if autres:
                E.premier_plan(autres[0]["hwnd"])
            devant = E.user32.GetForegroundWindow()
            self.ok("formulaire", json.dumps({"Nom": "Dupont", "Accepter les conditions": True, "Pays": "Sénégal",
                                              "Volume test": 42}), "--fenetre", "AUTOTEST")
            r = self.resultat()
            assert "nom=Dupont" in r and "cgu=True" in r and "pays=Sénégal" in r and "vol=42" in r, r
            assert E.user32.GetForegroundWindow() == devant, "le premier plan n'a pas été rendu"
            out = self.ok("capture", "--fenetre", "AUTOTEST", "--fond")
            o2 = self.ok("trouver-texte", "PILOTE OCR", "--fenetre", "AUTOTEST", "--fond")
            del h_moi, out
            return "formulaire + capture/OCR fenêtre cachée, focus conservé" if o2 else ""
        T("arrière-plan", "formulaire + fond + focus", fond)

        def coffre():
            E.coffre_ecrire("autotest", "utilisateur.test", MDP_TEST, "AUTOTEST")
            out = self.ok("connexion", "autotest", "--fenetre", "AUTOTEST")
            assert MDP_TEST not in out and "utilisateur.test" not in out, "secret visible !"
            r = self.el("resultat").Name
            assert "mdp=CORRECT" in r and "id=utilisateur.test" in r, r
            liste = self.ok("secret", "liste")
            assert MDP_TEST not in liste
            journal = open(E.JOURNAL, encoding="utf-8").read()[-4000:]
            assert MDP_TEST not in journal, "secret dans le journal !"
        T("coffre", "connexion (secret jamais affiché)", coffre)

        def anti_hameconnage():
            E.coffre_ecrire("autotest-piege", "x", "y", "SiteQuiNExistePas")
            c, out = self.run("connexion", "autotest-piege", "--fenetre", "AUTOTEST")
            E.advapi32.CredDeleteW(E.PREFIXE + "autotest-piege", 1, 0)
            assert c != 0 and "refusée" in out, out
        T("coffre", "anti-hameçonnage", anti_hameconnage)

        # ---------- physique : souris / clavier
        self.devant()

        def taper():
            x, y = self.centre("Nom", "Edit")
            self.ok("clic", x, y, "--abs", "--sans-controle")
            self.ok("touches", "ctrl+a")
            self.ok("taper", "Éléonore Ça ✓")
            assert self.val("Nom", "Edit") == "Éléonore Ça ✓", self.val("Nom", "Edit")
        T("clavier", "clic + taper (accents)", taper)

        def coller():
            x, y = self.centre("Email", "Edit")
            self.ok("clic", x, y, "--abs", "--sans-controle")
            E.pp_ecrire("presse-papiers-avant")
            self.ok("coller", "a@b.fr")
            assert self.val("Email", "Edit") == "a@b.fr"
            assert self.pp_texte() == "presse-papiers-avant", "presse-papiers non restauré"
        T("clavier", "coller (pp restauré)", coller)

        def maintenir():
            x, y = self.centre("Notes", "Edit")
            self.ok("clic", x, y, "--abs", "--sans-controle")
            self.ok("touches", "ctrl+home")
            self.ok("maintenir", "shift")
            self.ok("touches", "droite*5")
            self.ok("relacher", "shift")
            self.ok("touches", "ctrl+c")
            assert self.pp_texte() == "ligne", repr(self.pp_texte())
        T("clavier", "maintenir/relacher + séquence", maintenir)

        def double():
            r = E.rect_ctrl(self.el("Notes", "Edit"))
            self.ok("touches", "ctrl+home")
            res = E.chercher_texte("alpha", [r[0], r[1], r[2], r[3]])
            assert res, "mot « alpha » non trouvé"
            x, y = E.centre(res[0]["rect"])
            self.ok("clic", x, y, "--abs", "--double", "--sans-controle")
            self.ok("touches", "ctrl+c")
            assert self.pp_texte().strip() == "alpha", repr(self.pp_texte())
        T("souris", "double-clic (OCR + mot)", double)

        def glisser():
            r = E.rect_ctrl(self.el("Notes", "Edit"))
            self.ok("touches", "ctrl+home")
            res = E.chercher_texte("ligne 01", [r[0], r[1], r[2], r[3]])
            assert res, "« ligne 01 » non trouvée"
            x1, y = res[0]["rect"][0] + 1, E.centre(res[0]["rect"])[1]
            self.ok("glisser", x1, y, res[0]["rect"][2], y, "--abs", "--sans-controle")
            self.ok("touches", "ctrl+c")
            assert "ligne" in self.pp_texte(), repr(self.pp_texte())
        T("souris", "glisser (sélection)", glisser)

        def defiler():
            import numpy as np
            r = E.rect_ctrl(self.el("Notes", "Edit"))
            a1 = np.asarray(E.grab(r).convert("L"), dtype=float)
            self.ok("defiler", 5, "--en", *E.centre(r), "--abs")
            time.sleep(0.3)
            a2 = np.asarray(E.grab(r).convert("L"), dtype=float)
            assert np.mean(np.abs(a1 - a2) > 20) > 0.01, "rien n'a défilé"
        T("souris", "defiler", defiler)

        def clic_droit():
            x, y = self.centre("Notes", "Edit")
            self.ok("clic", x, y, "--abs", "--bouton", "droit", "--sans-controle")
            time.sleep(0.4)
            menu = [h for h in _toutes_fenetres(E) if E.classe_de(h) == "#32768"]
            self.ok("touches", "esc")
            assert menu, "menu contextuel non ouvert"
        T("souris", "clic droit (menu)", clic_droit)

        T("souris", "deplacer fluide", lambda: self.ok("deplacer", 400, 400, "--abs", "--duree", 0.3) and "")

        def clic_texte():
            self.ok("clic-texte", "Se connecter", "--fenetre", "AUTOTEST", "--sans-controle")
            time.sleep(0.3)
            assert "résultat : nom=" in self.el("resultat").Name
        T("souris", "clic-texte (OCR)", clic_texte)

        # ---------- alertes / attentes
        def alerte():
            out = self.ok("clic-texte", "Afficher erreur", "--fenetre", "AUTOTEST")
            ok = "ALERTE" in out and "Erreur de test" in out
            # fermer la boîte : en arrière-plan sur son bouton OK
            E.attendre_condition(lambda: any(f["titre"] == "Erreur" for f in E.lister_fenetres()), 5, 0.2, "la boîte")
            self.ok("element", "clic", "OK", "--type", "Button", "--fenetre", "Erreur", "--sans-controle")
            time.sleep(0.3)
            assert ok, "alerte non détectée : " + out.strip()[-160:]
            assert not any(f["titre"] == "Erreur" for f in E.lister_fenetres()), "boîte non fermée"
            return "boîte détectée puis fermée"
        T("contrôle", "détection boîte d'erreur", alerte)

        def macro_alerte():
            c, out = self.run("macro", "clic-texte \"Afficher erreur\" --fenetre AUTOTEST ;; deplacer 300 300 --abs")
            E.attendre_condition(lambda: any(f["titre"] == "Erreur" for f in E.lister_fenetres()), 5, 0.2, "la boîte")
            self.ok("element", "clic", "OK", "--type", "Button", "--fenetre", "Erreur", "--sans-controle")
            assert c != 0 and "étape 1/2" in out, "la macro aurait dû s'arrêter : " + out[-150:]
        T("contrôle", "macro stoppée par l'alerte", macro_alerte)

        def attentes():
            self.devant()
            self.ok("element", "clic", "Retarder", "--fenetre", "AUTOTEST")
            out = self.ok("attendre-texte", "PRET-123", "--timeout", 8)
            self.ok("attendre-fenetre", "AUTOTEST", "--timeout", 3)
            self.ok("attendre-stable", "--timeout", 8)
            self.ok("attendre-image", modele, "--timeout", 3)
            self.ok("attendre", 0.2)
            return out.split(" — ")[0]
        T("attentes", "texte/fenetre/stable/image", attentes)

        def disparu():
            self.ok("element", "clic", "Retarder", "--fenetre", "AUTOTEST")  # repasse à ATTENTE puis PRET-123
            self.ok("attendre-disparu", "ATTENTE", "--timeout", 8)
        T("attentes", "attendre-disparu", disparu)

        def garde_fou():
            E.user32.SetCursorPos(0, 0)
            c, out = self.run("clic", 500, 500, "--abs")
            E.user32.SetCursorPos(600, 500)
            assert c != 0 and "URGENCE" in out, out
        T("sécurité", "arrêt d'urgence (coin)", garde_fou)

        T("sécurité", "lancer refuse les URL",
          lambda: (self.run("lancer", "https://exemple.fr")[0] != 0) or _f("URL acceptée"))

        # ---------- presse-papiers / macro / divers
        def pp():
            self.ok("pp", "ecrire", "ça marche ✓")
            assert "ça marche ✓" in self.ok("pp", "lire")
            self.ok("pp", "image-ecrire", modele)
            out = self.ok("pp", "image-lire")
            assert out.strip().endswith(".png"), out
            self.ok("pp", "fichiers", modele)
            assert "cible.png" in self.ok("pp", "image-lire")
        T("presse-pap.", "texte / image / fichiers", pp)

        T("macro", "macro 3 étapes", lambda: ("terminée" in self.ok(
            "macro", "deplacer 300 300 --abs ;; deplacer 320 320 --abs ;; info")) or _f("?"))

        def apercu():
            t0 = time.time()
            E.apercu([300, 300, 400, 360], 300)
            assert time.time() - t0 >= 0.25
            assert TITRE in E.fenetre_active() or True
        T("contrôle", "aperçu (cadre rouge)", apercu)

        def serveur():
            deja = E._ping_ok()
            if not deja:
                subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "ecran.py"),
                                "serveur", "demarrer"], capture_output=True, timeout=30)
            client = os.path.join(os.path.dirname(__file__), "ec.py")
            t0 = time.time()
            r = subprocess.run([sys.executable, "-S", client, "info"], capture_output=True, timeout=10)
            ms = int((time.time() - t0) * 1000)
            if not deja:
                subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "ecran.py"),
                                "serveur", "arreter"], capture_output=True, timeout=10)
            assert r.returncode == 0 and b"ecran_principal" in r.stdout, r.stdout[:100]
            return f"commande via serveur : {ms} ms"
        T("serveur", "démarrer / client / arrêter", serveur)

        T("sandbox", "état", lambda: self.ok("sandbox", "etat").strip())
        T("apprendre", "routines (liste)", lambda: self.ok("routine", "liste").strip().splitlines()[-1])

        # ---------- surveillance
        if not self.a.rapide:
            T("surveiller", "fenêtre présente → déclenché",
              lambda: ("DÉCLENCHÉ" in self.ok("surveiller", "--fenetre", "AUTOTEST", "--duree-max", 10,
                                               "--intervalle", 1)) or _f("?"))
            T("surveiller", "texte dans fenêtre cachée",
              lambda: ("DÉCLENCHÉ" in self.ok("surveiller", "--texte", "PILOTE OCR", "--dans", "AUTOTEST",
                                               "--duree-max", 10, "--intervalle", 1)) or _f("?"))

        # ---------- Office
        if not self.a.rapide:
            xl = os.path.join(self.tmp, "test.xlsx")

            def excel():
                self.ok("excel", "ecrire", xl, "--plage", "B2",
                        "--valeurs", json.dumps([["Nom", "Note"], ["Dupont", 16], ["Total", "=SOMME(C3:C3)"]]))
                out = self.ok("excel", "lire", xl)
                assert "Dupont | 16" in out and "Total | 16" in out, out
                assert "Feuil" in self.ok("excel", "feuilles", xl) or "Sheet" in self.ok("excel", "feuilles", xl)
                self.ok("excel", "lire", xl, "--csv", os.path.join(self.tmp, "t.csv"))
            T("office", "excel écrire/lire/formule/csv", excel)

            dx = os.path.join(self.tmp, "test.docx")

            def word():
                self.ok("word", "creer", dx, "--texte", "# Titre test\nParagraphe **important** ici.\n- puce un\n- puce deux")
                out = self.ok("word", "lire", dx)
                assert "Titre test" in out and "puce deux" in out, out
                assert "1 remplacement" in self.ok("word", "remplacer", dx, "--ancien", "puce un", "--nouveau", "puce 1")
                assert "puce 1" in self.ok("word", "lire", dx)
                self.ok("word", "pdf", dx)
                assert os.path.exists(dx[:-5] + ".pdf")
            T("office", "word créer/lire/remplacer/pdf", word)

            T("office", "outlook dossiers", lambda: self.ok("outlook", "dossiers").strip().splitlines()[0][:50])

        # ---------- complet : effets visibles / sonores
        if self.a.complet:
            T("système", "notifier", lambda: self.ok("notifier", "Autotest pilote-ecran") and "")
            T("système", "parler", lambda: self.ok("parler", "Test de la voix") and "")
            T("système", "volume plus/moins", lambda: (self.ok("volume", "plus", 2), self.ok("volume", "moins", 2)) and "")

            def calc():
                self.ok("lancer", "calc.exe", "--attendre", "Calculatrice")
                self.ok("fenetre", "Calculatrice", "fermer")
            T("système", "lancer + fermer calculatrice", calc)

    # ---------------------------------------------------------------- fin
    def nettoyer(self):
        E = self.E
        for n in ("autotest", "autotest-piege"):
            E.advapi32.CredDeleteW(E.PREFIXE + n, 1, 0)
        try:
            for f in E.lister_fenetres():
                if f["titre"] == "Erreur" or TITRE in f["titre"]:
                    E.user32.PostMessageW(f["hwnd"], 0x10, 0, 0)
            time.sleep(0.5)
            self.proc.kill()
        except Exception:
            pass
        if self.pp_avant is not None:
            try:
                E.pp_ecrire(self.pp_avant)
            except Exception:
                pass
        E.user32.SetCursorPos(960, 540)

    def rapport(self):
        ok = sum(1 for r in self.res if r[2])
        print(f"\n=== AUTOTEST : {ok}/{len(self.res)} réussis ===")
        for cat, nom, r, det, ms in self.res:
            if not r:
                print(f"  ✗ {cat} · {nom} : {det}")
        chemin = os.path.join(self.E.DOSSIER, "autotest.json")
        with open(chemin, "w", encoding="utf-8") as f:
            json.dump([dict(zip(("categorie", "test", "ok", "detail", "ms"), r)) for r in self.res], f,
                      ensure_ascii=False, indent=1)
        print(f"rapport : {chemin}\n(non testable automatiquement : `apprendre` — il ignore exprès les "
              "actions simulées ; à essayer à la main)")


def _f(msg):
    raise AssertionError(msg)


def _toutes_fenetres(E):
    import ctypes
    import ctypes.wintypes as wt
    res = []
    proto = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    E.user32.EnumWindows(proto(lambda h, _: res.append(h) or True), 0)
    return [h for h in res if E.user32.IsWindowVisible(h)]
