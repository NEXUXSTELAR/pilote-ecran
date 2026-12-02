"""Module « apprends en me regardant » + bibliothèque de routines.

`apprendre NOM` : enregistre ce que l'utilisateur fait (clics, saisie, raccourcis, molette,
glisser) et le traduit en routine rejouable, en visant les éléments PAR LEUR NOM
(robuste si la fenêtre bouge) avec repli sur les coordonnées.
Arrêt : Ctrl+Alt+F12, ou `apprendre --stop`, ou --max secondes.

Confidentialité : la saisie dans un champ MOT DE PASSE n'est jamais enregistrée
(remplacée par une étape `secret taper <compte>.mdp` à compléter).
Les routines sont dans ../routines/<nom>.json (liste de commandes pilote-ecran).
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import threading
import time
import unicodedata

ROUTINES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "routines")
DEAD = {"^": "̂", "¨": "̈", "`": "̀", "´": "́", "~": "̃"}
TYPES_NOMMES = {"ButtonControl", "MenuItemControl", "TabItemControl", "ListItemControl",
                "HyperlinkControl", "CheckBoxControl", "RadioButtonControl", "TreeItemControl",
                "SplitButtonControl", "ComboBoxControl", "DataItemControl", "EditControl",
                "DocumentControl"}
SPECIALES = {0x0D: "enter", 0x09: "tab", 0x1B: "esc", 0x08: "backspace", 0x2E: "suppr",
             0x25: "gauche", 0x26: "haut", 0x27: "droite", 0x28: "bas", 0x24: "debut",
             0x23: "fin", 0x21: "pageup", 0x22: "pagedown", 0x2D: "insert"}
SPECIALES.update({0x70 + i: f"f{i + 1}" for i in range(12)})
MODIFS = {0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C, 0x14}


def ajouter_commandes(A):
    c = A("apprendre", help="enregistrer une tâche faite par l'utilisateur → routine rejouable")
    c.add_argument("nom", nargs="?"); c.add_argument("--max", type=float, default=600)
    c.add_argument("--stop", action="store_true", help="arrêter un apprentissage en cours")
    c = A("routine", help="bibliothèque de routines : liste / voir / lancer / supprimer")
    c.add_argument("action", choices=["liste", "voir", "lancer", "supprimer"])
    c.add_argument("nom", nargs="?")
    c.add_argument("--continuer", action="store_true")
    c.add_argument("--param", nargs="*", default=[], help="cle=valeur remplace {cle} dans la routine")


def executer(a, E):
    if a.cmd == "apprendre":
        if a.stop:
            open(os.path.join(E.DOSSIER, "apprendre.stop"), "w").close()
            print("arrêt demandé")
        else:
            if not a.nom:
                raise E.Erreur("donner un nom : `apprendre ma-routine`")
            apprendre(a.nom, a.max, E)
        return True
    if a.cmd == "routine":
        routine(a, E)
        return True
    return False


# ------------------------------------------------------------------ hooks bas niveau
class KBD(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD), ("scanCode", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MSLL(ctypes.Structure):
    _fields_ = [("pt", wt.POINT), ("mouseData", wt.DWORD), ("flags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)


def _thread_hooks(q, arret):
    u32 = ctypes.windll.user32
    u32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
    u32.CallNextHookEx.restype = ctypes.c_ssize_t
    u32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wt.DWORD]
    u32.SetWindowsHookExW.restype = ctypes.c_void_p
    etat = {"ctrl": False, "alt": False, "shift": False, "win": False}

    def kb(n, w, l):
        if n == 0:
            k = ctypes.cast(l, ctypes.POINTER(KBD)).contents
            injecte = bool(k.flags & 0x10)
            bas = w in (0x100, 0x104)
            vk = k.vkCode
            for nom, codes in (("ctrl", (0x11, 0xA2, 0xA3)), ("alt", (0x12, 0xA4, 0xA5)),
                               ("shift", (0x10, 0xA0, 0xA1)), ("win", (0x5B, 0x5C))):
                if vk in codes:
                    etat[nom] = bas
            if bas and vk == 0x7B and etat["ctrl"] and etat["alt"]:
                arret.set()
            elif bas and not injecte:
                q.put(("touche", time.time(), vk, k.scanCode, dict(etat)))
        return u32.CallNextHookEx(None, n, w, l)

    def ms(n, w, l):
        if n == 0:
            m = ctypes.cast(l, ctypes.POINTER(MSLL)).contents
            if not (m.flags & 0x1):  # ignorer les évènements injectés (nos propres actions)
                if w in (0x201, 0x202, 0x204, 0x205, 0x207, 0x208):
                    q.put(("souris", time.time(), w, m.pt.x, m.pt.y, dict(etat)))
                elif w == 0x20A:
                    d = ctypes.c_short(m.mouseData >> 16).value
                    q.put(("molette", time.time(), d, m.pt.x, m.pt.y))
        return u32.CallNextHookEx(None, n, w, l)

    pk, pm = HOOKPROC(kb), HOOKPROC(ms)
    hk = u32.SetWindowsHookExW(13, pk, None, 0)
    hm = u32.SetWindowsHookExW(14, pm, None, 0)
    msg = wt.MSG()
    while not arret.is_set():
        while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))
        time.sleep(0.005)
    u32.UnhookWindowsHookEx(ctypes.c_void_p(hk))
    u32.UnhookWindowsHookEx(ctypes.c_void_p(hm))


def _caractere(vk, scan, etat, hkl):
    u32 = ctypes.windll.user32
    ks = (ctypes.c_ubyte * 256)()
    if etat["shift"]:
        ks[0x10] = 0x80
    if etat["ctrl"] and etat["alt"]:  # AltGr
        ks[0x11] = ks[0x12] = 0x80
    if u32.GetKeyState(0x14) & 1:
        ks[0x14] = 1
    buf = ctypes.create_unicode_buffer(8)
    n = u32.ToUnicodeEx(vk, scan, ks, buf, 8, 0x4, ctypes.c_void_p(hkl))
    if n < 0:
        return "DEAD:" + (buf.value[:1] or "")
    return buf.value[:n] if n > 0 else ""


def _titre_stable(t):
    t = t.lstrip("*●◐◑◒◓✳ ").strip()
    for sep in (" – ", " - ", " — "):
        if sep in t:
            parts = t.split(sep)
            return parts[-1].strip() if len(parts[-1].strip()) > 3 else t
    return t


# ------------------------------------------------------------------ apprentissage
def apprendre(nom, maxi, E):
    auto = E._uia()
    u32 = ctypes.windll.user32
    stop = os.path.join(E.DOSSIER, "apprendre.stop")
    if os.path.exists(stop):
        os.remove(stop)
    q, arret = queue.Queue(), threading.Event()
    th = threading.Thread(target=_thread_hooks, args=(q, arret), daemon=True)
    th.start()
    try:
        E.powershell("Add-Type -A System.Windows.Forms,System.Drawing;$n=New-Object Windows.Forms.NotifyIcon;"
                     "$n.Icon=[Drawing.SystemIcons]::Information;$n.Visible=$true;"
                     "$n.ShowBalloonTip(5000,'pilote-ecran apprend','Fais ta tâche. Ctrl+Alt+F12 pour terminer.','Info');"
                     "Start-Sleep 1;$n.Dispose()", timeout=15)
    except Exception:
        pass
    print(f"apprentissage « {nom} » : fais ta tâche, puis Ctrl+Alt+F12 (max {int(maxi)} s)", flush=True)
    etapes, texte, mdp_en_cours = [], [], False
    dernier_titre, dead = None, None
    enfonce = None  # (t, x, y, bouton, etat)
    dernier_clic = None  # (t, x, y, index étape)
    t0 = time.time()

    def vider_texte():
        nonlocal texte, mdp_en_cours
        if mdp_en_cours:
            etapes.append("secret taper COMPTE.mdp  # ← mot de passe NON enregistré : remplacer COMPTE")
            mdp_en_cours = False
        elif texte:
            s = "".join(texte)
            etapes.append(f"taper {json.dumps(s, ensure_ascii=False)}")
        texte = []

    def noter_fenetre():
        nonlocal dernier_titre
        h = u32.GetForegroundWindow()
        t = E.titre_de(h)
        stable = _titre_stable(t)
        if stable and stable != dernier_titre and "pilote-ecran" not in stable:
            vider_texte()
            etapes.append(f"activer {json.dumps(stable, ensure_ascii=False)}")
            dernier_titre = stable
        return stable

    def decrire_point(x, y):
        try:
            c = auto.ControlFromPoint(x, y)
            for _ in range(3):
                if c is None:
                    break
                if c.ControlTypeName in TYPES_NOMMES and (c.Name or "").strip():
                    return c.ControlTypeName.replace("Control", ""), c.Name.strip()
                c = c.GetParentControl()
        except Exception:
            pass
        return None, None

    while not arret.is_set() and time.time() - t0 < maxi:
        if os.path.exists(stop):
            break
        try:
            ev = q.get(timeout=0.2)
        except queue.Empty:
            continue
        if ev[0] == "touche":
            _, t, vk, scan, etat = ev
            if vk in MODIFS:
                continue
            fen = noter_fenetre()
            try:
                foc = auto.GetFocusedControl()
                est_mdp = bool(foc and foc.IsPassword)
            except Exception:
                est_mdp = False
            if est_mdp:
                if texte:
                    vider_texte()
                mdp_en_cours = True
                continue
            elif mdp_en_cours:
                vider_texte()
            mods = [m for m in ("ctrl", "alt", "shift", "win") if etat[m]]
            altgr = etat["ctrl"] and etat["alt"]
            if (mods and not altgr and mods != ["shift"]) or vk in SPECIALES:
                vider_texte()
                touche = SPECIALES.get(vk) or chr(vk).lower() if (0x30 <= vk <= 0x5A or vk in SPECIALES) else None
                if touche is None:
                    continue
                combo = "+".join([m for m in mods if not (m == "shift" and vk not in SPECIALES and not
                                                             (etat["ctrl"] or etat["alt"]))] + [touche])
                if etapes and etapes[-1].startswith("touches ") and etapes[-1].split(" ", 1)[1].split("*")[0] == combo:
                    base = etapes[-1].split(" ", 1)[1]
                    n = int(base.split("*")[1]) + 1 if "*" in base else 2
                    etapes[-1] = f"touches {combo}*{n}"
                else:
                    etapes.append(f"touches {combo}")
                continue
            hkl = u32.GetKeyboardLayout(u32.GetWindowThreadProcessId(u32.GetForegroundWindow(), None))
            ch = _caractere(vk, scan, etat, hkl)
            if ch.startswith("DEAD:"):
                dead = ch[5:]
                continue
            if dead:
                ch = unicodedata.normalize("NFC", ch + DEAD.get(dead, "")) if ch.strip() else dead
                dead = None
            if ch:
                texte.append(ch)
        elif ev[0] == "souris":
            _, t, w, x, y, etat = ev
            bouton = {0x201: "gauche", 0x202: "gauche", 0x204: "droit", 0x205: "droit",
                      0x207: "milieu", 0x208: "milieu"}[w]
            if w in (0x201, 0x204, 0x207):
                enfonce = (t, x, y, bouton, etat)
                continue
            if not enfonce:
                continue
            t1, x1, y1, b, etat1 = enfonce
            enfonce = None
            vider_texte()
            noter_fenetre()
            mods = "+".join(m for m in ("ctrl", "shift", "alt") if etat1[m])
            avec = f" --avec {mods}" if mods else ""
            if abs(x - x1) + abs(y - y1) > 12:
                etapes.append(f"glisser {x1} {y1} {x} {y} --abs" + (f" --bouton {b}" if b != "gauche" else "") + avec)
                dernier_clic = None
                continue
            if dernier_clic and t1 - dernier_clic[0] < 0.45 and abs(x1 - dernier_clic[1]) + abs(y1 - dernier_clic[2]) < 6:
                e = etapes[dernier_clic[3]]
                cmd_e, _, commentaire = e.partition("  # ")
                if " --double" not in cmd_e:
                    if cmd_e.startswith("clic "):
                        cmd_e += " --double"  # avant le commentaire, pas dedans
                    else:  # double-clic sur un élément nommé : rejouer aux coordonnées
                        cmd_e = f"clic {x1} {y1} --abs --double{avec}"
                    etapes[dernier_clic[3]] = cmd_e + (f"  # {commentaire}" if commentaire else "")
                dernier_clic = None
                continue
            typ, nom_el = decrire_point(x1, y1)
            if typ and b == "gauche" and not mods and typ not in ("Edit", "Document"):
                etapes.append(f"element clic {json.dumps(nom_el, ensure_ascii=False)} --type {typ} --physique"
                              f"  # repli : clic {x1} {y1} --abs")
            else:
                etapes.append(f"clic {x1} {y1} --abs" + (f" --bouton {b}" if b != "gauche" else "") + avec
                              + (f"  # {typ} « {nom_el} »" if typ else ""))
            dernier_clic = (t1, x1, y1, len(etapes) - 1)
        elif ev[0] == "molette":
            _, t, d, x, y = ev
            vider_texte()
            crans = -round(d / 120) or (-1 if d > 0 else 1)
            if etapes and etapes[-1].startswith("defiler ") and etapes[-1].endswith(f"--en {x} {y} --abs"):
                n = int(etapes[-1].split()[1]) + crans
                etapes[-1] = f"defiler {n} --en {x} {y} --abs"
            else:
                etapes.append(f"defiler {crans} --en {x} {y} --abs")
    arret.set()
    vider_texte()
    if os.path.exists(stop):
        os.remove(stop)
    os.makedirs(ROUTINES, exist_ok=True)
    chemin = os.path.join(ROUTINES, f"{nom}.json")
    with open(chemin, "w", encoding="utf-8") as f:
        json.dump({"nom": nom, "cree": time.strftime("%Y-%m-%d %H:%M"), "etapes": etapes},
                  f, ensure_ascii=False, indent=1)
    E.journal(f"apprendre « {nom} » : {len(etapes)} étapes")
    print(f"routine « {nom} » enregistrée : {len(etapes)} étape(s) → {chemin}")
    for i, e in enumerate(etapes, 1):
        print(f"  {i:>3}. {e}")


# ------------------------------------------------------------------ routines
def _charger(nom, E):
    chemin = os.path.join(ROUTINES, f"{nom}.json")
    if not os.path.exists(chemin):
        raise E.Erreur(f"routine « {nom} » inconnue (voir `routine liste`)")
    with open(chemin, encoding="utf-8") as f:
        return json.load(f), chemin


def routine(a, E):
    if a.action == "liste":
        os.makedirs(ROUTINES, exist_ok=True)
        fichiers = sorted(f for f in os.listdir(ROUTINES) if f.endswith(".json"))
        for f in fichiers:
            with open(os.path.join(ROUTINES, f), encoding="utf-8") as h:
                r = json.load(h)
            print(f"  {r.get('nom', f[:-5]):<25} {len(r.get('etapes', []))} étapes · {r.get('cree', '')}"
                  + (f" · {r['description']}" if r.get("description") else ""))
        print(f"{len(fichiers)} routine(s) dans {ROUTINES}")
        return
    if not a.nom:
        raise E.Erreur("nom de routine requis")
    r, chemin = _charger(a.nom, E)
    if a.action == "voir":
        print(f"{chemin}")
        for i, e in enumerate(r["etapes"], 1):
            print(f"  {i:>3}. {e}")
    elif a.action == "supprimer":
        os.remove(chemin)
        print(f"routine « {a.nom} » supprimée")
    elif a.action == "lancer":
        params = dict(p.split("=", 1) for p in a.param if "=" in p)
        etapes = []
        for e in r["etapes"]:
            e = e.split("  # ")[0].strip()
            for k, v in params.items():
                e = e.replace("{" + k + "}", v)
            if "COMPTE.mdp" in e:
                raise E.Erreur("routine incomplète : remplacer COMPTE par le nom du compte du coffre")
            etapes.append(e)
        import argparse
        ns = argparse.Namespace(cmd="macro", source=" ;; ".join(etapes), continuer=a.continuer,
                                pause=0.2, apres=None, sans_controle=False, abs=False,
                                grille=False, marques=False)
        print(f"lancement de « {a.nom} » ({len(etapes)} étapes)")
        E._executer(ns)
