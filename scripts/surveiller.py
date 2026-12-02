"""Module surveillance de pilote-ecran — UNIQUEMENT quand l'utilisateur le demande.

`surveiller --texte "Terminé"` (ou --disparu, --fenetre, --sans-fenetre, --processus-fin,
--image, --change) attend la condition, puis prévient (notification + son/voix) et peut
lancer une macro ou une routine. Le processus SE TERMINE quand la condition est remplie :
lancé en arrière-plan par Claude, sa fin réveille Claude qui peut enchaîner.
"""
import os
import subprocess
import time


def ajouter_commandes(A):
    c = A("surveiller", help="attendre un évènement puis prévenir / agir (sur demande)")
    g = c.add_mutually_exclusive_group(required=True)
    g.add_argument("--texte", help="un texte apparaît à l'écran (OCR)")
    g.add_argument("--disparu", help="un texte disparaît (ex. « Chargement »)")
    g.add_argument("--fenetre", help="une fenêtre au titre contenant ceci apparaît")
    g.add_argument("--sans-fenetre", help="la fenêtre au titre contenant ceci se ferme")
    g.add_argument("--processus-fin", help="le processus (ex. MATLAB.exe) se termine")
    g.add_argument("--image", help="une image modèle apparaît")
    g.add_argument("--change", action="store_true", help="la zone --dans change visiblement")
    c.add_argument("--dans", help="limiter à une fenêtre (titre) — lue même si cachée")
    c.add_argument("--intervalle", type=float, default=3.0)
    c.add_argument("--duree-max", type=float, default=7200, help="secondes (défaut 2 h)")
    c.add_argument("--message", help="texte de la notification")
    c.add_argument("--voix", action="store_true", help="annoncer à voix haute")
    c.add_argument("--puis", help="macro à lancer ensuite (commandes séparées par ' ;; ')")
    c.add_argument("--routine", help="routine à lancer ensuite")


def executer(a, E):
    if a.cmd != "surveiller":
        return False
    surveiller(a, E)
    return True


def _processus_actif(nom):
    out = subprocess.run(["tasklist", "/fi", f"imagename eq {nom}", "/fo", "csv", "/nh"],
                         capture_output=True, text=True, encoding="mbcs", errors="replace").stdout
    return nom.lower() in out.lower()


def _image_zone(a, E):
    if a.dans:
        f = E.trouver_fenetre(a.dans)
        try:
            img, bbox = E.capture_fenetre_fond(f["hwnd"])
            return bbox, img
        except E.Erreur:
            return f["rect"], None
    return [0, 0, *E.taille_ecran()], None


def surveiller(a, E):
    import numpy as np
    quoi = (a.texte and f"apparition de « {a.texte} »") or (a.disparu and f"disparition de « {a.disparu} »") \
        or (a.fenetre and f"ouverture de la fenêtre « {a.fenetre} »") \
        or (a.sans_fenetre and f"fermeture de « {a.sans_fenetre} »") \
        or (a.processus_fin and f"fin de {a.processus_fin}") or (a.image and f"apparition de {a.image}") \
        or "un changement visible"
    if a.processus_fin and not _processus_actif(a.processus_fin):
        raise E.Erreur(f"{a.processus_fin} ne tourne pas actuellement.")
    print(f"surveillance : {quoi}" + (f" dans « {a.dans} »" if a.dans else "")
          + f" — toutes les {a.intervalle}s, {int(a.duree_max / 60)} min max", flush=True)
    E.journal(f"surveiller {quoi}")
    t0, ref = time.time(), None
    while time.time() - t0 < a.duree_max:
        ok, detail = False, ""
        try:
            if a.texte or a.disparu:
                bbox, img = _image_zone(a, E)
                res = E.chercher_texte(a.texte or a.disparu, bbox, img)
                ok = bool(res) if a.texte else not res
                if ok and res:
                    detail = E.montrer_rect(res[0]["rect"])
            elif a.fenetre:
                ok = any(E.normaliser(a.fenetre) in E.normaliser(f["titre"]) for f in E.lister_fenetres())
            elif a.sans_fenetre:
                ok = not any(E.normaliser(a.sans_fenetre) in E.normaliser(f["titre"]) for f in E.lister_fenetres())
            elif a.processus_fin:
                ok = not _processus_actif(a.processus_fin)
            elif a.image:
                bbox, _ = _image_zone(a, E)
                res = E.trouver_image(a.image, 0.88, bbox, 1)
                ok = bool(res)
                if ok:
                    detail = E.montrer_rect(res[0]["rect"])
            elif a.change:
                bbox, img = _image_zone(a, E)
                im = (img or E.grab(bbox)).convert("L").resize((160, 90))
                arr = np.asarray(im, dtype=np.float32)
                if ref is None:
                    ref = arr
                else:
                    ok = float(np.mean(np.abs(arr - ref) > 18)) > 0.02
        except E.Erreur as e:
            if a.sans_fenetre is None:
                detail = str(e)
        if ok:
            duree = round(time.time() - t0)
            msg = a.message or f"{quoi[0].upper()}{quoi[1:]} (après {duree // 60} min {duree % 60} s)"
            print(f"✓ DÉCLENCHÉ : {msg}" + (f" — {detail}" if detail else ""), flush=True)
            E.journal(f"surveiller DÉCLENCHÉ : {msg}")
            try:
                E.powershell("Add-Type -A System.Windows.Forms,System.Drawing;"
                             "[Media.SystemSounds]::Exclamation.Play();"
                             "$n=New-Object Windows.Forms.NotifyIcon;$n.Icon=[Drawing.SystemIcons]::Information;"
                             f"$n.Visible=$true;$n.ShowBalloonTip(8000,'pilote-ecran',{E.ps_str(msg)},'Info');"
                             "Start-Sleep 3;$n.Dispose()", timeout=20)
                if a.voix:
                    E.powershell("Add-Type -A System.Speech;$s=New-Object Speech.Synthesis.SpeechSynthesizer;"
                                 f"$s.Speak({E.ps_str(msg)})", timeout=60)
            except Exception:
                pass
            if a.puis or a.routine:
                import argparse
                if a.routine:
                    ns = argparse.Namespace(cmd="routine", action="lancer", nom=a.routine, continuer=False,
                                            param=[], apres=None, sans_controle=False, abs=False,
                                            grille=False, marques=False)
                else:
                    ns = argparse.Namespace(cmd="macro", source=a.puis, continuer=False, pause=0.2,
                                            apres=None, sans_controle=False, abs=False, grille=False,
                                            marques=False)
                E.executer(ns)
            return
        time.sleep(a.intervalle)
    raise E.Erreur(f"rien après {int(a.duree_max / 60)} min : surveillance arrêtée.")
