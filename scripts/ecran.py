"""pilote-ecran v2 : contrôle complet de Windows depuis le terminal.

Lancer :  py "<chemin>/ecran.py" [options globales] <commande> [...]
Aide   :  py ecran.py -h   /   py ecran.py <commande> -h

Coordonnées : par défaut celles de la DERNIÈRE capture (réduite / zoomée) ;
--abs pour des pixels écran réels.
Dépendances : PIL, numpy, uiautomation, winrt-Windows.Media.Ocr (installées).
"""
import argparse
import asyncio
import ctypes
import ctypes.wintypes as wt
import json
import os
import shlex
import subprocess
import sys
import time
import unicodedata

# ============================================================ initialisation
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    ctypes.windll.user32.SetProcessDPIAware()

for _f in (sys.stdout, sys.stderr):
    try:
        _f.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
DOSSIER = os.path.join(os.environ.get("TEMP", "."), "pilote-ecran")
os.makedirs(DOSSIER, exist_ok=True)
ETAT = os.path.join(DOSSIER, "etat.json")
JOURNAL = os.path.join(DOSSIER, "journal.log")
LARGEUR_MAX = 1280


class Erreur(Exception):
    pass


def lire_etat():
    try:
        with open(ETAT, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"ox": 0, "oy": 0, "echelle": 1.0, "bbox": None, "marques": []}


def ecrire_etat(**maj):
    e = lire_etat()
    e.update(maj)
    with open(ETAT, "w", encoding="utf-8") as f:
        json.dump(e, f, ensure_ascii=False)


def journal(msg):
    with open(JOURNAL, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


def vers_reel(x, y, absolu=False):
    if absolu:
        return int(round(x)), int(round(y))
    e = lire_etat()
    return int(round(e["ox"] + x / e["echelle"])), int(round(e["oy"] + y / e["echelle"]))


def vers_image(rx, ry):
    e = lire_etat()
    return round((rx - e["ox"]) * e["echelle"]), round((ry - e["oy"]) * e["echelle"])


def taille_ecran():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def ecran_virtuel():
    x, y = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    return x, y, x + user32.GetSystemMetrics(78), y + user32.GetSystemMetrics(79)


def curseur():
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def garde_fou():
    x, y = curseur()
    vx, vy, _, _ = ecran_virtuel()
    if x <= vx + 2 and y <= vy + 2:
        journal("ARRET D'URGENCE")
        raise Erreur("ARRÊT D'URGENCE : souris dans le coin haut-gauche. Action annulée.")


def normaliser(t):
    t = unicodedata.normalize("NFKD", t.casefold())
    return "".join(c for c in t if not unicodedata.combining(c)).replace("’", "'")


# ============================================================ SendInput
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _U)]


def envoyer(*entrees):
    arr = (INPUT * len(entrees))(*entrees)
    user32.SendInput(len(entrees), arr, ctypes.sizeof(INPUT))


def ev_souris(flags, data=0):
    i = INPUT(type=0)
    i.u.mi = MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0)
    return i


def ev_touche(vk=0, scan=0, flags=0):
    i = INPUT(type=1)
    i.u.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    return i


KEYUP, UNICODE, EXTENDED = 0x2, 0x4, 0x1
BOUTONS = {"gauche": (0x2, 0x4, 0), "droit": (0x8, 0x10, 0), "milieu": (0x20, 0x40, 0),
           "precedent": (0x80, 0x100, 1), "suivant": (0x80, 0x100, 2)}

VK = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "maj": 0x10, "win": 0x5B,
      "enter": 0x0D, "entree": 0x0D, "tab": 0x09, "esc": 0x1B, "echap": 0x1B,
      "backspace": 0x08, "retour": 0x08, "delete": 0x2E, "suppr": 0x2E,
      "space": 0x20, "espace": 0x20, "up": 0x26, "down": 0x28, "left": 0x25,
      "right": 0x27, "haut": 0x26, "bas": 0x28, "gauche": 0x25, "droite": 0x27,
      "home": 0x24, "debut": 0x24, "end": 0x23, "fin": 0x23, "pageup": 0x21,
      "pagedown": 0x22, "insert": 0x2D, "capslock": 0x14, "printscreen": 0x2C,
      "impr": 0x2C, "menu": 0x5D, "pause": 0x13, "numlock": 0x90,
      "volup": 0xAF, "voldown": 0xAE, "mute": 0xAD, "playpause": 0xB3,
      "mediasuivant": 0xB0, "mediaprecedent": 0xB1, "mediastop": 0xB2,
      "plus": 0xBB, "moins": 0xBD}
VK.update({f"f{n}": 0x6F + n for n in range(1, 25)})
ETENDUES = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5D,
            0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3}


def vk_de(nom):
    n = nom.lower()
    if n in VK:
        return VK[n]
    if len(n) == 1:
        r = user32.VkKeyScanW(ord(n))
        if r != -1 and r != 0xFFFF:
            return r & 0xFF
    raise Erreur(f"Touche inconnue : {nom}")


def flags_vk(vk, haut=False):
    return (EXTENDED if vk in ETENDUES else 0) | (KEYUP if haut else 0)


# ============================================================ fenêtres (Win32)
def lister_fenetres():
    res = []
    proto = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(h, _):
        if user32.IsWindowVisible(h):
            n = user32.GetWindowTextLengthW(h)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(h, buf, n + 1)
                r = wt.RECT()
                user32.GetWindowRect(h, ctypes.byref(r))
                pid = wt.DWORD()
                user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
                res.append({"hwnd": h, "titre": buf.value, "pid": pid.value,
                            "rect": [r.left, r.top, r.right, r.bottom],
                            "reduite": bool(user32.IsIconic(h)),
                            "agrandie": bool(user32.IsZoomed(h))})
        return True

    user32.EnumWindows(proto(cb), 0)
    return res


def titre_de(h):
    n = user32.GetWindowTextLengthW(h)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(h, buf, n + 1)
    return buf.value


def fenetre_active():
    return titre_de(user32.GetForegroundWindow())


def trouver_fenetre(titre):
    t = normaliser(titre)
    c = [f for f in lister_fenetres() if t in normaliser(f["titre"])]
    if not c:
        raise Erreur(f"Aucune fenêtre ne contient « {titre} ». Voir `fenetres`.")
    return c[0]


def premier_plan(h):
    """Met h au premier plan SANS taper Alt (qui ouvrait les menus)."""
    if user32.IsIconic(h):
        user32.ShowWindow(h, 9)
    fg = user32.GetForegroundWindow()
    if fg == h:
        return True
    t_fg = user32.GetWindowThreadProcessId(fg, None)
    t_moi = kernel32.GetCurrentThreadId()
    lie = t_fg and t_fg != t_moi and user32.AttachThreadInput(t_moi, t_fg, True)
    user32.BringWindowToTop(h)
    user32.SetForegroundWindow(h)
    if lie:
        user32.AttachThreadInput(t_moi, t_fg, False)
    if user32.GetForegroundWindow() != h:
        envoyer(ev_touche(0x87), ev_touche(0x87, flags=KEYUP))  # F24 : touche neutre
        user32.SetForegroundWindow(h)
    time.sleep(0.25)
    return user32.GetForegroundWindow() == h


def activer(titre):
    f = trouver_fenetre(titre)
    ok = premier_plan(f["hwnd"])
    journal(f"active {f['titre']} ok={ok}")
    if not ok:
        raise Erreur(f"Windows a refusé de mettre « {f['titre']} » au premier plan.")
    return fenetre_active()


def verifier_cible(attendu):
    """Refuse d'agir si la fenêtre active n'est pas celle attendue."""
    if attendu and normaliser(attendu) not in normaliser(fenetre_active()):
        raise Erreur(f"Fenêtre active « {fenetre_active()} » ≠ cible « {attendu} ». Action annulée.")


# ============================================================ capture d'une fenêtre en arrière-plan
gdi32 = ctypes.windll.gdi32
for _fn, _res in (("GetWindowDC", ctypes.c_void_p), ("CreateCompatibleDC", ctypes.c_void_p),
                  ("CreateCompatibleBitmap", ctypes.c_void_p), ("SelectObject", ctypes.c_void_p)):
    getattr(user32 if _fn == "GetWindowDC" else gdi32, _fn).restype = _res
user32.GetWindowDC.argtypes = [wt.HWND]
gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
user32.ReleaseDC.argtypes = [wt.HWND, ctypes.c_void_p]
user32.PrintWindow.argtypes = [wt.HWND, ctypes.c_void_p, wt.UINT]
gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.UINT, wt.UINT,
                            ctypes.c_void_p, ctypes.c_void_p, wt.UINT]


def capture_fenetre_fond(h):
    """Image d'une fenêtre même cachée derrière d'autres (pas si réduite)."""
    from PIL import Image
    if user32.IsIconic(h):
        raise Erreur("Fenêtre réduite : impossible de la capturer en arrière-plan. "
                     "`fenetre <titre> restaurer` (elle peut rester derrière les autres).")
    r = wt.RECT()
    user32.GetWindowRect(h, ctypes.byref(r))
    w, hh = r.right - r.left, r.bottom - r.top
    hdc = user32.GetWindowDC(h)
    mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, hh)
    gdi32.SelectObject(mdc, bmp)
    user32.PrintWindow(h, mdc, 2)
    bmi = (ctypes.c_uint32 * 10)(40, w, (-hh) & 0xFFFFFFFF, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * hh * 4)
    gdi32.GetDIBits(mdc, bmp, 0, hh, buf, bmi, 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mdc)
    user32.ReleaseDC(h, hdc)
    return Image.frombuffer("RGB", (w, hh), buf, "raw", "BGRX", 0, 1), [r.left, r.top, r.right, r.bottom]


user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                wt.UINT]
HWND_TOPMOST, HWND_NOTOPMOST = wt.HWND(-1), wt.HWND(-2)


def zone_travail():
    r = wt.RECT()
    user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)
    return r.left, r.top, r.right, r.bottom


# ============================================================ capture
def grab(bbox):
    from PIL import ImageGrab
    return ImageGrab.grab(bbox=tuple(bbox), all_screens=True)


def bbox_demandee(zone=None, fenetre=None, ecran=None, absolu=False):
    w, h = taille_ecran()
    if fenetre:
        x1, y1, x2, y2 = trouver_fenetre(fenetre)["rect"]
        vx1, vy1, vx2, vy2 = ecran_virtuel()
        return [max(vx1, x1), max(vy1, y1), min(vx2, x2), min(vy2, y2)]
    if zone:
        x, y, l, hh = zone
        a, b = vers_reel(x, y, absolu)
        c, d = vers_reel(x + l, y + hh, absolu)
        vx1, vy1, vx2, vy2 = ecran_virtuel()
        return [max(vx1, a), max(vy1, b), min(vx2, c), min(vy2, d)]
    if ecran == "tous":
        return list(ecran_virtuel())
    return [0, 0, w, h]


INTERACTIFS = {"ButtonControl", "EditControl", "CheckBoxControl", "RadioButtonControl",
               "ComboBoxControl", "HyperlinkControl", "ListItemControl", "MenuItemControl",
               "TabItemControl", "TreeItemControl", "SliderControl", "SplitButtonControl",
               "DataItemControl", "SpinnerControl", "DocumentControl", "MenuBarControl"}


def capturer(zone=None, fenetre=None, ecran=None, grille=False, marques=False,
             absolu=False, quiet=False, fond=False):
    from PIL import ImageDraw
    if fond and fenetre:
        img, bbox = capture_fenetre_fond(trouver_fenetre(fenetre)["hwnd"])
    else:
        bbox = bbox_demandee(zone, fenetre, ecran, absolu)
        if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
            raise Erreur(f"Zone vide : {bbox}")
        img = grab(bbox)
    larg = bbox[2] - bbox[0]
    plafond = 4.0 if zone else 1.0
    echelle = min(plafond, LARGEUR_MAX / larg)
    if abs(echelle - 1.0) > 1e-3:
        img = img.resize((round(img.width * echelle), round(img.height * echelle)))
    ecrire_etat(ox=bbox[0], oy=bbox[1], echelle=echelle, bbox=bbox, marques=[])
    d = ImageDraw.Draw(img)
    if grille:
        for gx in range(0, img.width, 100):
            d.line([(gx, 0), (gx, img.height)], fill=(255, 0, 255), width=1)
            d.text((gx + 2, 2), str(gx), fill=(255, 0, 255))
        for gy in range(0, img.height, 100):
            d.line([(0, gy), (img.width, gy)], fill=(255, 0, 255), width=1)
            d.text((2, gy + 2), str(gy), fill=(255, 0, 255))
    liste = []
    if marques:
        liste = elements_interactifs(fenetre, bbox)
        for i, m in enumerate(liste, 1):
            m["n"] = i
            x1, y1 = vers_image(m["rect"][0], m["rect"][1])
            x2, y2 = vers_image(m["rect"][2], m["rect"][3])
            d.rectangle([x1, y1, x2, y2], outline=(255, 40, 40), width=2)
            tw = 7 * len(str(i)) + 4
            d.rectangle([x1, y1, x1 + tw, y1 + 12], fill=(255, 40, 40))
            d.text((x1 + 2, y1), str(i), fill=(255, 255, 255))
        ecrire_etat(marques=liste)
    chemin = os.path.join(DOSSIER, "capture.png")
    img.save(chemin, compress_level=1)
    journal(f"capture bbox={bbox} echelle={echelle:.3f} marques={len(liste)}")
    if not quiet:
        print(f"{chemin}\nimage {img.width}x{img.height} | zone réelle {tuple(bbox)} | "
              f"échelle {echelle:.3f} | fenêtre active : {fenetre_active()}")
        for m in liste:
            print(f"  [{m['n']}] {m['type']} « {m['nom'][:60]} »")
    return chemin


# ============================================================ OCR (Windows)
def _ocr_moteur():
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.globalization import Language
    for tag in ("fr-FR", "en-US"):
        try:
            e = OcrEngine.try_create_from_language(Language(tag))
            if e:
                return e
        except Exception:
            pass
    return OcrEngine.try_create_from_user_profile_languages()


def source_ocr(fenetre=None, fond=False, zone=None, absolu=False):
    """(bbox, image) à lire : fenêtre cachée (fond), fenêtre visible, zone, ou dernière capture."""
    if fenetre and fond:
        img, bbox = capture_fenetre_fond(trouver_fenetre(fenetre)["hwnd"])
        return bbox, img
    if fenetre or zone:
        return bbox_demandee(zone=zone, fenetre=fenetre, absolu=absolu), None
    return None, None


def ocr(bbox=None, image=None):
    """Retourne une liste de lignes {texte, mots:[{t, rect réel}]}.
    image fournie (ex. fenêtre cachée) : bbox = sa position réelle à l'écran."""
    from PIL import Image
    from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat
    from winrt.windows.storage.streams import DataWriter
    bbox = bbox or lire_etat().get("bbox") or [0, 0, *taille_ecran()]
    img = (image if image is not None else grab(bbox)).convert("RGBA")
    f = 2 if img.width < 900 else 1
    if f > 1:
        img = img.resize((img.width * f, img.height * f), Image.LANCZOS)
    r, g, b, a = img.split()
    brut = Image.merge("RGBA", (b, g, r, a)).tobytes()

    async def go():
        w = DataWriter()
        w.write_bytes(brut)
        sb = SoftwareBitmap.create_copy_from_buffer(w.detach_buffer(), BitmapPixelFormat.BGRA8,
                                                    img.width, img.height)
        return await _ocr_moteur().recognize_async(sb)

    res = asyncio.run(go())
    lignes = []
    for ln in res.lines:
        mots = []
        for m in ln.words:
            br = m.bounding_rect
            x1 = bbox[0] + br.x / f
            y1 = bbox[1] + br.y / f
            mots.append({"t": m.text, "rect": [round(x1), round(y1),
                                               round(x1 + br.width / f), round(y1 + br.height / f)]})
        lignes.append({"texte": ln.text, "mots": mots})
    return lignes


def chercher_texte(requete, bbox=None, image=None):
    """Occurrences (rect réel) du texte cherché, insensible casse/accents."""
    q = normaliser(requete).strip()
    trouves = []
    for ln in ocr(bbox, image):
        mots = ln["mots"]
        for i in range(len(mots)):
            for j in range(i, len(mots)):
                bloc = normaliser(" ".join(m["t"] for m in mots[i:j + 1]))
                if q in bloc:
                    # le mot i est-il vraiment nécessaire ? sinon une fenêtre plus serrée suivra
                    if j > i and q in normaliser(" ".join(m["t"] for m in mots[i + 1:j + 1])):
                        break
                    rs = [m["rect"] for m in mots[i:j + 1]]
                    trouves.append({"texte": " ".join(m["t"] for m in mots[i:j + 1]),
                                    "ligne": ln["texte"],
                                    "rect": [min(r[0] for r in rs), min(r[1] for r in rs),
                                             max(r[2] for r in rs), max(r[3] for r in rs)]})
                    break
                if len(bloc) > len(q) + 40:
                    break
    # le plus court d'abord à égalité de position = correspondance la plus précise
    trouves.sort(key=lambda t: (t["rect"][1] // 8, t["rect"][0]))
    return trouves


def centre(rect):
    return (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2


# ============================================================ recherche d'image
def trouver_image(modele, seuil=0.88, bbox=None, maxi=5):
    import numpy as np
    from PIL import Image
    bbox = bbox or lire_etat().get("bbox") or [0, 0, *taille_ecran()]
    I = np.asarray(grab(bbox).convert("L"), dtype=np.float64)
    T = np.asarray(Image.open(modele).convert("L"), dtype=np.float64)
    th, tw = T.shape
    H, W = I.shape
    if th > H or tw > W:
        raise Erreur("Le modèle est plus grand que la zone.")
    T0 = T - T.mean()
    tn = np.sqrt((T0 ** 2).sum()) or 1.0
    s = (H + th - 1, W + tw - 1)
    corr = np.fft.irfft2(np.fft.rfft2(I, s) * np.fft.rfft2(T0[::-1, ::-1], s), s)
    corr = corr[th - 1:H, tw - 1:W]
    ii = np.pad(I.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    ii2 = np.pad((I ** 2).cumsum(0).cumsum(1), ((1, 0), (1, 0)))

    def boite(a):
        return a[th:, tw:] - a[:-th, tw:] - a[th:, :-tw] + a[:-th, :-tw]

    var = boite(ii2) - boite(ii) ** 2 / (th * tw)
    score = np.where(var > 1e-3, corr / (np.sqrt(np.maximum(var, 1e-9)) * tn), 0)
    res = []
    for _ in range(maxi):
        k = int(np.argmax(score))
        y, x = divmod(k, score.shape[1])
        v = float(score[y, x])
        if v < seuil:
            break
        res.append({"score": round(v, 3), "rect": [bbox[0] + x, bbox[1] + y,
                                                  bbox[0] + x + tw, bbox[1] + y + th]})
        score[max(0, y - th // 2):y + th // 2 + 1, max(0, x - tw // 2):x + tw // 2 + 1] = -1
    return res


# ============================================================ UI Automation
def _uia():
    import uiautomation as auto
    auto.SetGlobalSearchTimeout(2)
    return auto


def racine_uia(fenetre=None):
    auto = _uia()
    h = trouver_fenetre(fenetre)["hwnd"] if fenetre else user32.GetForegroundWindow()
    return auto.ControlFromHandle(h)


def rect_ctrl(c):
    r = c.BoundingRectangle
    return [r.left, r.top, r.right, r.bottom]


def parcourir(fenetre=None, profondeur=30, limite_s=8.0, maxi=4000):
    auto = _uia()
    t0 = time.time()
    n = 0
    for c, d in auto.WalkControl(racine_uia(fenetre), includeTop=False, maxDepth=profondeur):
        yield c, d
        n += 1
        if n >= maxi or time.time() - t0 > limite_s:
            break


def elements_interactifs(fenetre=None, bbox=None):
    out = []
    for c, _ in parcourir(fenetre):
        try:
            if c.ControlTypeName not in INTERACTIFS or c.IsOffscreen:
                continue
            r = rect_ctrl(c)
            if r[2] - r[0] < 4 or r[3] - r[1] < 4:
                continue
            if bbox and (r[2] < bbox[0] or r[0] > bbox[2] or r[3] < bbox[1] or r[1] > bbox[3]):
                continue
            out.append({"type": c.ControlTypeName.replace("Control", ""),
                        "nom": c.Name or c.AutomationId or "", "rect": r})
        except Exception:
            continue
        if len(out) >= 250:
            break
    return out


def chercher_element(nom=None, type_=None, ident=None, fenetre=None, index=1):
    qn = normaliser(nom) if nom else None
    qt = type_.lower().replace("control", "") if type_ else None
    k = 0
    for c, _ in parcourir(fenetre):
        try:
            if qt and c.ControlTypeName.lower().replace("control", "") != qt:
                continue
            if ident and c.AutomationId != ident:
                continue
            if qn and qn not in normaliser(c.Name or ""):
                continue
        except Exception:
            continue
        k += 1
        if k == index:
            return c
    raise Erreur(f"Élément introuvable (nom={nom}, type={type_}, id={ident}). Voir `elements`.")


def texte_ctrl(c):
    for essai in (lambda: c.GetValuePattern().Value,
                  lambda: c.GetTextPattern().DocumentRange.GetText(-1),
                  lambda: c.GetLegacyIAccessiblePattern().Value):
        try:
            v = essai()
            if v:
                return v
        except Exception:
            pass
    return c.Name or ""


def clic_physique_ctrl(c):
    r = rect_ctrl(c)
    if c.IsOffscreen or r[2] <= r[0] or r[3] <= r[1]:
        raise Erreur("Élément invisible : clic physique impossible.")
    hwnd = c.GetTopLevelControl().NativeWindowHandle if c.GetTopLevelControl() else None
    if hwnd:
        premier_plan(hwnd)
    cliquer(*centre(r), absolu=True, rect_apercu=r)
    return f"clic physique en {centre(r)}"


def agir_element(c, action="clic", valeur=None, physique=False, secret=False):
    """Par défaut : ARRIÈRE-PLAN (patterns UIA, sans souris ni focus).
    physique=True : vraie souris / vrai clavier (repli si l'app ne réagit pas)."""
    if action == "clic":
        if physique:
            return clic_physique_ctrl(c)
        for nom_p, fn in (("Invoke", lambda: c.GetInvokePattern().Invoke()),
                          ("Toggle", lambda: c.GetTogglePattern().Toggle()),
                          ("Select", lambda: c.GetSelectionItemPattern().Select()),
                          ("ExpandCollapse", lambda: c.GetExpandCollapsePattern().Expand()),
                          ("LegacyDefault", lambda: c.GetLegacyIAccessiblePattern().DoDefaultAction())):
            try:
                fn()
                return f"activé en arrière-plan ({nom_p})"
            except Exception:
                pass
        raise Erreur("Aucune action d'arrière-plan possible sur cet élément : relancer avec --physique.")
    if action == "invoquer":
        c.GetInvokePattern().Invoke()
        return "Invoke"
    if action == "remplir":
        if not physique:
            try:
                c.GetValuePattern().SetValue(valeur)
                return "rempli en arrière-plan" + ("" if secret else f" : « {valeur} »")
            except Exception:
                pass
        hwnd = c.GetTopLevelControl().NativeWindowHandle if c.GetTopLevelControl() else None
        if hwnd:
            premier_plan(hwnd)
        c.SetFocus()
        time.sleep(0.1)
        if hwnd and user32.GetForegroundWindow() != hwnd:
            raise Erreur("Focus non obtenu : saisie annulée par sécurité.")
        envoyer(ev_touche(0x11), ev_touche(0x41), ev_touche(0x41, flags=KEYUP),
                ev_touche(0x11, flags=KEYUP))
        taper(valeur, journaliser=not secret)
        return "rempli au clavier (premier plan)"
    if action == "cocher":
        p = c.GetTogglePattern()
        cible = 1 if valeur in (None, "1", "oui", "on") else 0
        if p.ToggleState != cible:
            p.Toggle()
        return f"état = {p.ToggleState}"
    if action == "deplier":
        c.GetExpandCollapsePattern().Expand()
        return "déplié"
    if action == "replier":
        c.GetExpandCollapsePattern().Collapse()
        return "replié"
    if action == "selectionner":
        c.GetSelectionItemPattern().Select()
        return "sélectionné"
    if action == "focus":
        c.SetFocus()
        return "focus"
    if action == "defiler-vers":
        c.GetScrollItemPattern().ScrollIntoView()
        return "amené à l'écran"
    raise Erreur(f"Action inconnue : {action}")


# ============================================================ réglages persistants
REGLAGES = os.path.join(DOSSIER, "reglages.json")
DEFAUTS = {"apercu_ms": 350, "controle": True}


def reglage(cle):
    try:
        with open(REGLAGES, encoding="utf-8") as f:
            return json.load(f).get(cle, DEFAUTS.get(cle))
    except Exception:
        return DEFAUTS.get(cle)


def regler(cle, valeur):
    try:
        with open(REGLAGES, encoding="utf-8") as f:
            r = json.load(f)
    except Exception:
        r = {}
    r[cle] = valeur
    with open(REGLAGES, "w", encoding="utf-8") as f:
        json.dump(r, f)


# ============================================================ aperçu avant action (cadre rouge)
_WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, ctypes.c_void_p,
                                   ctypes.c_void_p]
user32.CreateWindowExW.restype = wt.HWND
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
gdi32.CreateSolidBrush.restype = ctypes.c_void_p
gdi32.CreateRectRgn.restype = ctypes.c_void_p
gdi32.CombineRgn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
user32.SetWindowRgn.argtypes = [wt.HWND, ctypes.c_void_p, wt.BOOL]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", _WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", ctypes.c_void_p), ("hIcon", ctypes.c_void_p),
                ("hCursor", ctypes.c_void_p), ("hbrBackground", ctypes.c_void_p),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]


_proc_apercu = _WNDPROC(lambda h, m, w, l: user32.DefWindowProcW(h, m, w, l))
_classe_apercu = []


def apercu(rect, ms=None):
    """Cadre rouge non cliquable, sans voler le focus, pendant ms millisecondes."""
    ms = reglage("apercu_ms") if ms is None else ms
    if not ms or ms <= 0:
        return
    try:
        hinst = kernel32.GetModuleHandleW(None)
        if not _classe_apercu:
            wc = WNDCLASSW()
            wc.lpfnWndProc = _proc_apercu
            wc.hInstance = hinst
            wc.hbrBackground = gdi32.CreateSolidBrush(0x002BE0)  # BGR : rouge vif
            wc.lpszClassName = "PiloteEcranApercu"
            user32.RegisterClassW(ctypes.byref(wc))
            _classe_apercu.append(wc)
        m, ep = 6, 4
        x, y = rect[0] - m, rect[1] - m
        w, h = rect[2] - rect[0] + 2 * m, rect[3] - rect[1] + 2 * m
        # LAYERED | TOPMOST | TOOLWINDOW | NOACTIVATE | TRANSPARENT ; POPUP
        hw = user32.CreateWindowExW(0x80000 | 0x8 | 0x80 | 0x08000000 | 0x20, "PiloteEcranApercu", "",
                                    0x80000000, x, y, w, h, None, None, hinst, None)
        if not hw:
            return
        user32.SetLayeredWindowAttributes(hw, 0, 220, 2)
        ext = gdi32.CreateRectRgn(0, 0, w, h)
        inte = gdi32.CreateRectRgn(ep, ep, w - ep, h - ep)
        gdi32.CombineRgn(ext, ext, inte, 4)
        gdi32.DeleteObject(inte)
        user32.SetWindowRgn(hw, ext, True)
        user32.ShowWindow(hw, 4)  # SW_SHOWNOACTIVATE
        user32.UpdateWindow(hw)
        msg = wt.MSG()
        fin = time.time() + ms / 1000
        while time.time() < fin:
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            time.sleep(0.015)
        user32.DestroyWindow(hw)
    except Exception:
        pass  # l'aperçu ne doit jamais empêcher l'action


def apercu_point(x, y, ms=None):
    apercu([x - 14, y - 14, x + 14, y + 14], ms)


# ============================================================ détection d'alertes après action
MOTS_ALERTE = ("erreur", "error", "echec", "failed", "avertissement", "warning", "attention",
               "impossible", "refuse", "denied", "exception", "voulez-vous", "do you want",
               "enregistrer les modifications", "save changes", "introuvable", "not found",
               "invalide", "invalid", "confirmer", "confirm", "supprimer", "delete")


def classe_de(h):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(h, buf, 256)
    return buf.value


def instantane_fenetres():
    return {f["hwnd"] for f in lister_fenetres()}, user32.GetForegroundWindow()


def contenu_dialogue(h, limite_s=1.5):
    textes, boutons = [], []
    try:
        auto = _uia()
        t0 = time.time()
        for c, _ in auto.WalkControl(auto.ControlFromHandle(h), includeTop=False, maxDepth=8):
            if time.time() - t0 > limite_s:
                break
            typ, nom = c.ControlTypeName, (c.Name or "").strip()
            if not nom:
                continue
            if typ == "ButtonControl":
                boutons.append(nom)
            elif typ in ("TextControl", "EditControl", "DocumentControl") and nom not in textes:
                textes.append(nom)
    except Exception:
        pass
    return " ".join(textes)[:300], boutons[:6]


DERNIERES_ALERTES = []


def detecter_alertes(avant, fg_avant, delai=0.35):
    """Signale les nouvelles fenêtres et surtout les boîtes d'erreur / de confirmation."""
    time.sleep(delai)
    alertes, infos = [], []
    connues = avant
    fg = user32.GetForegroundWindow()
    candidates = [f for f in lister_fenetres() if f["hwnd"] not in connues]
    if fg != fg_avant and fg not in connues and all(f["hwnd"] != fg for f in candidates):
        candidates.append({"hwnd": fg, "titre": titre_de(fg)})
    for f in candidates:
        h = f["hwnd"]
        cls = classe_de(h)
        texte, boutons = contenu_dialogue(h) if cls == "#32770" or len(candidates) <= 3 else ("", [])
        tout = normaliser(f["titre"] + " " + texte)
        if cls == "#32770" or any(m in tout for m in MOTS_ALERTE):
            alertes.append(f"⚠ ALERTE : boîte « {f['titre']} »"
                           + (f" : {texte}" if texte else "")
                           + (f" — boutons {boutons}" if boutons else ""))
        else:
            infos.append(f"ℹ nouvelle fenêtre : « {f['titre']} »")
    return alertes, infos


# ============================================================ souris
def deplacer(x, y, absolu=False, duree=0.0):
    garde_fou()
    rx, ry = vers_reel(x, y, absolu)
    if duree > 0:
        sx, sy = curseur()
        pas = max(8, int(duree * 120))
        for k in range(1, pas + 1):
            t = k / pas
            e = t * t * (3 - 2 * t)
            user32.SetCursorPos(int(sx + (rx - sx) * e), int(sy + (ry - sy) * e))
            time.sleep(duree / pas)
    user32.SetCursorPos(rx, ry)
    return rx, ry


def cliquer(x, y, bouton="gauche", nb=1, absolu=False, modifs=None, rect_apercu=None):
    garde_fou()
    cx, cy = vers_reel(x, y, absolu)
    if rect_apercu:
        apercu(rect_apercu)
    else:
        apercu_point(cx, cy)
    garde_fou()  # il a pu plaquer la souris dans le coin pendant l'aperçu
    rx, ry = deplacer(x, y, absolu)
    time.sleep(0.04)
    d, u, data = BOUTONS[bouton]
    vks = [vk_de(m) for m in (modifs or [])]
    if vks:
        envoyer(*[ev_touche(v, flags=flags_vk(v)) for v in vks])
    for _ in range(nb):
        envoyer(ev_souris(d, data), ev_souris(u, data))
        time.sleep(0.05)
    if vks:
        envoyer(*[ev_touche(v, flags=flags_vk(v, True)) for v in reversed(vks)])
    journal(f"clic {bouton} x{nb} {'+'.join(modifs or [])} réel=({rx},{ry})")
    return rx, ry


def bouton_brut(bouton, appuyer):
    garde_fou()
    d, u, data = BOUTONS[bouton]
    envoyer(ev_souris(d if appuyer else u, data))


def glisser(x1, y1, x2, y2, absolu=False, bouton="gauche", modifs=None, duree=0.4):
    garde_fou()
    a, b = vers_reel(x1, y1, absolu)
    c, d_ = vers_reel(x2, y2, absolu)
    vks = [vk_de(m) for m in (modifs or [])]
    apercu([min(a, c) - 8, min(b, d_) - 8, max(a, c) + 8, max(b, d_) + 8])
    garde_fou()
    user32.SetCursorPos(a, b)
    time.sleep(0.05)
    if vks:
        envoyer(*[ev_touche(v, flags=flags_vk(v)) for v in vks])
    dn, up, data = BOUTONS[bouton]
    envoyer(ev_souris(dn, data))
    pas = max(15, int(duree * 60))
    for k in range(1, pas + 1):
        user32.SetCursorPos(a + (c - a) * k // pas, b + (d_ - b) * k // pas)
        time.sleep(duree / pas)
    time.sleep(0.08)
    envoyer(ev_souris(up, data))
    if vks:
        envoyer(*[ev_touche(v, flags=flags_vk(v, True)) for v in reversed(vks)])
    journal(f"glisser ({a},{b})->({c},{d_})")
    return (a, b), (c, d_)


def defiler(n, x=None, y=None, absolu=False, horizontal=False):
    garde_fou()
    if x is not None:
        deplacer(x, y, absolu)
    flag = 0x01000 if horizontal else 0x0800
    val = 120 * n if horizontal else -120 * n
    for _ in range(abs(n) if abs(n) <= 30 else 1):
        envoyer(ev_souris(flag, (val // abs(n)) if abs(n) <= 30 else val))
        time.sleep(0.02)
    journal(f"défile {'H' if horizontal else 'V'} {n}")


# ============================================================ clavier
def taper(texte, delai=0.008, journaliser=True):
    garde_fou()
    for ch in texte:
        if ch == "\n":
            envoyer(ev_touche(0x0D), ev_touche(0x0D, flags=KEYUP))
        elif ch == "\t":
            envoyer(ev_touche(0x09), ev_touche(0x09, flags=KEYUP))
        else:
            b = ch.encode("utf-16-le")  # emoji = 2 unités UTF-16
            for unite in (int.from_bytes(b[i:i + 2], "little") for i in range(0, len(b), 2)):
                envoyer(ev_touche(scan=unite, flags=UNICODE),
                        ev_touche(scan=unite, flags=UNICODE | KEYUP))
        if delai:
            time.sleep(delai)
    journal(f"tape {len(texte)} car." if journaliser else "tape un secret")


def combo(spec):
    """'ctrl+shift+s, tab*3, enter'"""
    garde_fou()
    for morceau in [m.strip() for m in spec.split(",") if m.strip()]:
        rep = 1
        if "*" in morceau:
            morceau, r = morceau.rsplit("*", 1)
            rep = int(r)
        vks = [vk_de(k) for k in morceau.replace(" ", "").split("+")]
        for _ in range(rep):
            envoyer(*[ev_touche(v, flags=flags_vk(v)) for v in vks],
                    *[ev_touche(v, flags=flags_vk(v, True)) for v in reversed(vks)])
            time.sleep(0.04)
    journal(f"touches {spec}")


def touche_brute(nom, appuyer):
    garde_fou()
    v = vk_de(nom)
    envoyer(ev_touche(v, flags=flags_vk(v, not appuyer)))


# ============================================================ presse-papiers
kernel32.GlobalAlloc.restype = ctypes.c_void_p
kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
user32.GetClipboardData.restype = ctypes.c_void_p
user32.SetClipboardData.restype = ctypes.c_void_p
user32.SetClipboardData.argtypes = [wt.UINT, ctypes.c_void_p]


def _ouvrir_pp():
    for _ in range(20):
        if user32.OpenClipboard(None):
            return
        time.sleep(0.05)
    raise Erreur("Presse-papiers occupé.")


def pp_lire():
    _ouvrir_pp()
    try:
        h = user32.GetClipboardData(13)
        if not h:
            return None
        p = kernel32.GlobalLock(h)
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def pp_ecrire(texte):
    data = texte.encode("utf-16-le") + b"\x00\x00"
    _ouvrir_pp()
    try:
        user32.EmptyClipboard()
        h = kernel32.GlobalAlloc(0x2, len(data))
        p = kernel32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
        user32.SetClipboardData(13, h)
    finally:
        user32.CloseClipboard()


def powershell(script, timeout=60):
    r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", script],
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout)
    if r.returncode != 0 and r.stderr.strip():
        raise Erreur(r.stderr.strip()[:500])
    return r.stdout.strip()


def ps_str(s):
    return "'" + s.replace("'", "''") + "'"


# ============================================================ attentes
def attendre_condition(test, timeout, intervalle=0.4, quoi=""):
    t0 = time.time()
    while time.time() - t0 < timeout:
        garde_fou()
        r = test()
        if r:
            return r, round(time.time() - t0, 1)
        time.sleep(intervalle)
    raise Erreur(f"Délai dépassé ({timeout}s) en attendant {quoi}.")


def ecran_stable(timeout=10, seuil=0.002, n=3, bbox=None):
    import numpy as np
    bbox = bbox or [0, 0, *taille_ecran()]
    prec, ok, t0 = None, 0, time.time()
    while time.time() - t0 < timeout:
        im = np.asarray(grab(bbox).convert("L").resize((240, 135)), dtype=np.float32)
        if prec is not None:
            diff = float(np.mean(np.abs(im - prec) > 12))
            ok = ok + 1 if diff < seuil else 0
            if ok >= n:
                return round(time.time() - t0, 1)
        prec = im
        time.sleep(0.25)
    raise Erreur(f"L'écran bouge encore après {timeout}s.")


# ============================================================ coffre à secrets
# Stockés chiffrés (DPAPI) dans le Gestionnaire d'identification Windows,
# sous « pilote-ecran:<nom> ». Le script ne les AFFICHE jamais.
advapi32 = ctypes.windll.advapi32
PREFIXE = "pilote-ecran:"


class CREDENTIALW(ctypes.Structure):
    _fields_ = [("Flags", wt.DWORD), ("Type", wt.DWORD), ("TargetName", wt.LPWSTR),
                ("Comment", wt.LPWSTR), ("LastWritten", wt.FILETIME),
                ("CredentialBlobSize", wt.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wt.DWORD), ("AttributeCount", wt.DWORD), ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wt.LPWSTR), ("UserName", wt.LPWSTR)]


def coffre_ecrire(nom, ident, mdp, cible=""):
    blob = json.dumps({"mdp": mdp, "cible": cible}).encode("utf-16-le")
    buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    c = CREDENTIALW()
    c.Type, c.Persist = 1, 2
    c.TargetName = PREFIXE + nom
    c.Comment = "pilote-ecran"
    c.UserName = ident
    c.CredentialBlobSize = len(blob)
    c.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
    if not advapi32.CredWriteW(ctypes.byref(c), 0):
        raise Erreur(f"Écriture dans le coffre refusée (code {kernel32.GetLastError()}).")
    journal(f"coffre : « {nom} » enregistré")


def coffre_lire(nom):
    p = ctypes.POINTER(CREDENTIALW)()
    if not advapi32.CredReadW(PREFIXE + nom, 1, 0, ctypes.byref(p)):
        raise Erreur(f"Secret « {nom} » absent du coffre (voir `secret liste`).")
    try:
        c = p.contents
        d = json.loads(ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize).decode("utf-16-le"))
        return {"id": c.UserName or "", "mdp": d.get("mdp", ""), "cible": d.get("cible", "")}
    finally:
        advapi32.CredFree(p)


def coffre_liste():
    n = wt.DWORD()
    pp = ctypes.POINTER(ctypes.POINTER(CREDENTIALW))()
    if not advapi32.CredEnumerateW(PREFIXE + "*", 0, ctypes.byref(n), ctypes.byref(pp)):
        return []
    try:
        return sorted(pp[i].contents.TargetName[len(PREFIXE):] for i in range(n.value))
    finally:
        advapi32.CredFree(pp)


def masque(ident):
    return (ident[:2] + "•" * max(3, len(ident) - 2)) if ident else "(vide)"


def saisir_secret_gui(nom):
    """Petite fenêtre où l'utilisateur tape lui-même ses identifiants : Claude ne les voit pas."""
    import tkinter as tk
    res = {}
    r = tk.Tk()
    r.title(f"pilote-ecran — coffre : {nom}")
    r.attributes("-topmost", True)
    r.resizable(False, False)
    champs = {}
    for i, (cle, lib, cache) in enumerate((("id", "Identifiant / e-mail", False),
                                            ("mdp", "Mot de passe", True),
                                            ("cible", "Fenêtre ou site attendu (ex. outlook, exemple.fr)", False))):
        tk.Label(r, text=lib, anchor="w").grid(row=2 * i, column=0, sticky="w", padx=12, pady=(10 if i == 0 else 4, 0))
        e = tk.Entry(r, width=42, show="•" if cache else "")
        e.grid(row=2 * i + 1, column=0, padx=12)
        champs[cle] = e
    champs["id"].focus_set()

    def ok(_=None):
        res.update({k: e.get() for k, e in champs.items()})
        r.destroy()
    tk.Button(r, text="Enregistrer dans le coffre", command=ok).grid(row=6, column=0, pady=12)
    r.bind("<Return>", ok)
    r.mainloop()
    return res if res.get("mdp") else None


def resoudre_valeur(v):
    """'secret:nom.mdp' / 'secret:nom.id' → valeur du coffre (jamais affichée)."""
    if isinstance(v, str) and v.startswith("secret:"):
        nom, _, champ = v[7:].partition(".")
        s = coffre_lire(nom)
        return s["mdp"] if champ in ("", "mdp", "motdepasse", "password") else s["id"], True
    return v, False


# ============================================================ formulaires
CHAMPS = {"EditControl", "ComboBoxControl", "CheckBoxControl", "RadioButtonControl",
          "SpinnerControl", "SliderControl", "DocumentControl"}


def _infos(c):
    try:
        return c.ControlTypeName, c.Name or "", c.AutomationId or ""
    except Exception:
        return "", "", ""


def trouver_champ(liste, libelle):
    q = normaliser(libelle)
    meilleur, score_max = None, 0
    for i, (c, (typ, nom, ident)) in enumerate(liste):
        if typ not in CHAMPS:
            continue
        n = normaliser(nom)
        s = 4 if n == q else 3 if n.startswith(q) else 2 if q in n else 2 if q in normaliser(ident) else 0
        if s > score_max:
            meilleur, score_max = c, s
    if meilleur:
        return meilleur
    for i, (c, (typ, nom, _)) in enumerate(liste):  # étiquette texte puis champ suivant
        if typ in ("TextControl", "GroupControl") and q in normaliser(nom):
            for c2, (typ2, _, _) in liste[i + 1:i + 12]:
                if typ2 in CHAMPS:
                    return c2
    return None


def appliquer_champ(c, v, physique=False, secret=False):
    typ = c.ControlTypeName
    vrai = str(v).strip().lower() in ("1", "true", "oui", "on", "vrai", "x")
    if typ == "CheckBoxControl":
        p = c.GetTogglePattern()
        if (p.ToggleState == 1) != vrai:
            p.Toggle()
        return "coché" if vrai else "décoché"
    if typ == "RadioButtonControl":
        if vrai or v is True:
            c.GetSelectionItemPattern().Select()
        return "sélectionné"
    if typ in ("SliderControl", "SpinnerControl"):
        cible = float(v)

        def lu():
            try:
                return float(c.GetRangeValuePattern().Value)
            except Exception:
                try:
                    return float(str(c.GetValuePattern().Value).replace(",", "."))
                except Exception:
                    return None
        for essai in (lambda: c.GetRangeValuePattern().SetValue(cible),
                      lambda: c.GetValuePattern().SetValue(str(v)),
                      lambda: c.GetLegacyIAccessiblePattern().SetValue(str(v))):
            try:
                essai()
                time.sleep(0.05)
                if lu() is not None and abs(lu() - cible) < 0.51:
                    return f"réglé à {v}"
            except Exception:
                pass
        # repli clavier (début + flèches) : demande le premier plan
        actuel = lu()
        hwnd = c.GetTopLevelControl().NativeWindowHandle if c.GetTopLevelControl() else None
        if hwnd:
            premier_plan(hwnd)
        c.SetFocus()
        time.sleep(0.1)
        combo("home")
        pas = 1.0
        try:
            pas = float(c.GetRangeValuePattern().SmallChange) or 1.0
        except Exception:
            pass
        n = int(round(cible / pas))
        if n:
            combo(f"right*{n}")
        time.sleep(0.1)
        if lu() is not None and abs(lu() - cible) > 0.51:
            raise Erreur(f"curseur bloqué à {lu()} (demandé {v}, avant {actuel})")
        return f"réglé à {v} (clavier)"
    if typ == "ComboBoxControl":
        qv = normaliser(str(v))

        def valeur_combo():
            try:
                return normaliser(c.GetValuePattern().Value or "")
            except Exception:
                try:
                    sel = c.GetSelectionPattern().GetSelection()
                    return normaliser(sel[0].Name) if sel else ""
                except Exception:
                    return ""
        try:
            c.GetValuePattern().SetValue(str(v))
            if qv in valeur_combo():
                return f"choisi « {v} »"
        except Exception:
            pass
        try:
            c.GetExpandCollapsePattern().Expand()
            time.sleep(0.3)
        except Exception:
            pass
        auto = _uia()
        for it, _ in auto.WalkControl(c, includeTop=False, maxDepth=4):
            if it.ControlTypeName == "ListItemControl" and qv in normaliser(it.Name or ""):
                try:
                    it.GetSelectionItemPattern().Select()
                except Exception:
                    pass
                try:
                    c.GetExpandCollapsePattern().Collapse()
                except Exception:
                    pass
                time.sleep(0.15)
                if qv in valeur_combo():
                    return f"choisi « {it.Name} »"
                if physique:
                    c.GetExpandCollapsePattern().Expand()
                    time.sleep(0.3)
                    clic_physique_ctrl(it)
                    time.sleep(0.15)
                    if qv in valeur_combo():
                        return f"choisi « {it.Name} » (clic physique)"
                raise Erreur(f"« {it.Name} » trouvé mais la liste refuse le choix en arrière-plan "
                             "→ relancer avec --physique")
        raise Erreur(f"option « {v} » absente de la liste")
    return agir_element(c, "remplir", str(v), physique, secret)


class RendreFocus:
    """Mode arrière-plan : si l'app ciblée vole le premier plan, on le rend aussitôt."""

    def __init__(self, actif=True):
        self.actif = actif

    def __enter__(self):
        self.h = user32.GetForegroundWindow()
        return self

    def __exit__(self, *exc):
        if self.actif and self.h and user32.GetForegroundWindow() != self.h:
            premier_plan(self.h)
        return False


def remplir_formulaire(champs, fenetre=None, physique=False):
    with RendreFocus(not physique):
        return _remplir_formulaire(champs, fenetre, physique)


def _remplir_formulaire(champs, fenetre=None, physique=False):
    liste = [(c, _infos(c)) for c, _ in parcourir(fenetre, 40, limite_s=10, maxi=6000)]
    rapport, ok = [], 0
    for libelle, brut in champs.items():
        try:
            v, secret = resoudre_valeur(brut)
            c = trouver_champ(liste, libelle)
            if c is None:
                raise Erreur("champ introuvable")
            res = appliquer_champ(c, v, physique, secret)
            if secret:
                res = res.split(" : ")[0] + " (secret masqué)"
            rapport.append(f"  ✓ {libelle} → {res}")
            ok += 1
        except Exception as e:
            rapport.append(f"  ✗ {libelle} → {e}")
    journal(f"formulaire {ok}/{len(champs)} champs")
    return ok, rapport


MOTS_VALIDER = ("se connecter", "connexion", "connecter", "sign in", "log in", "login",
                "s'identifier", "valider", "suivant", "next", "continuer", "ok")
NAVIGATEURS = ("chrome", "edge", "firefox", "opera", "brave")


def connexion(nom, fenetre=None, valider=True, physique=False):
    with RendreFocus(not physique):
        return _connexion(nom, fenetre, valider, physique)


def _connexion(nom, fenetre=None, valider=True, physique=False):
    s = coffre_lire(nom)
    titre = trouver_fenetre(fenetre)["titre"] if fenetre else fenetre_active()
    liste = [(c, _infos(c)) for c, _ in parcourir(fenetre, 45, limite_s=10, maxi=8000)]
    cible = normaliser(s["cible"])
    # --- anti-hameçonnage : la fenêtre / le site doit correspondre à la cible enregistrée
    if cible:
        if any(n in normaliser(titre) for n in NAVIGATEURS):
            adresse = ""
            for c, (typ, nm, _) in liste:
                if typ == "EditControl" and any(k in normaliser(nm) for k in ("adresse", "address", "url")):
                    try:
                        adresse = c.GetValuePattern().Value
                    except Exception:
                        pass
                    break
            if cible not in normaliser(adresse):
                raise Erreur(f"Site actuel « {adresse or 'inconnu'} » ≠ cible « {s['cible']} » : connexion refusée.")
        elif cible not in normaliser(titre):
            raise Erreur(f"Fenêtre « {titre} » ≠ cible « {s['cible']} » : connexion refusée.")
    edits = [(i, c) for i, (c, (typ, nm, _)) in enumerate(liste)
             if typ == "EditControl" and not any(k in normaliser(nm) for k in ("adresse", "address", "recherche", "search"))]

    def est_mdp(c):
        try:
            return bool(c.IsPassword)
        except Exception:
            return False
    mdp = [(i, c) for i, c in edits if est_mdp(c)]
    fait = []
    if mdp:
        i_mdp, c_mdp = mdp[0]
        avant = [c for i, c in edits if i < i_mdp and not est_mdp(c)]
        if avant:
            appliquer_champ(avant[-1], s["id"], physique, True)
            fait.append(f"identifiant {masque(s['id'])}")
        appliquer_champ(c_mdp, s["mdp"], physique, True)
        fait.append("mot de passe ••••••")
    elif edits:
        appliquer_champ(edits[0][1], s["id"], physique, True)
        fait.append(f"identifiant {masque(s['id'])} (pas encore de champ mot de passe : "
                    "relancer `connexion` à l'étape suivante)")
    else:
        raise Erreur("Aucun champ de saisie trouvé dans la fenêtre.")
    if valider:
        btn = None
        for mot in MOTS_VALIDER:
            for c, (typ, nm, _) in liste:
                if typ in ("ButtonControl", "HyperlinkControl") and normaliser(nm) == mot or \
                        typ == "ButtonControl" and mot in normaliser(nm) and len(nm) < 30:
                    btn = c
                    break
            if btn:
                break
        if btn:
            fait.append("validé : " + agir_element(btn, "clic", physique=physique) + f" « {btn.Name} »")
        else:
            fait.append("aucun bouton de validation trouvé (utiliser `touches enter`)")
    journal(f"connexion « {nom} » dans « {titre} »")
    return fait


# ============================================================ serveur rapide
SERVEUR = os.path.join(DOSSIER, "serveur.json")


def serveur_boucle():
    import contextlib
    import io
    import secrets
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(8)
    jeton = secrets.token_hex(16)
    with open(SERVEUR, "w", encoding="utf-8") as f:
        json.dump({"port": s.getsockname()[1], "jeton": jeton, "pid": os.getpid()}, f)
    p = construire_parseur()
    while True:
        conn, _ = s.accept()
        with conn:
            morceaux = []
            while True:
                b = conn.recv(65536)
                if not b:
                    break
                morceaux.append(b)
            try:
                req = json.loads(b"".join(morceaux))
            except Exception:
                continue
            if req.get("jeton") != jeton:
                continue
            argv = req.get("argv", [])
            if argv == ["__stop__"]:
                conn.sendall(b'{"sortie":"serveur arr\\u00eat\\u00e9\\n","code":0}')
                break
            buf, code = io.StringIO(), 0
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                try:
                    if argv == ["__ping__"]:
                        print("pong admin" if est_admin() else "pong")
                    else:
                        a = p.parse_args(argv)
                        if a.cmd == "serveur":
                            raise Erreur("commande serveur interdite via le serveur")
                        executer(a)
                except Erreur as e:
                    print("ERREUR :", e)
                    code = 2
                except SystemExit as e:
                    code = e.code if isinstance(e.code, int) else 2
                except Exception as e:
                    print("ERREUR interne :", repr(e))
                    code = 1
            conn.sendall(json.dumps({"sortie": buf.getvalue(), "code": code}).encode("utf-8"))
    try:
        os.remove(SERVEUR)
    except OSError:
        pass


def est_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def serveur_appel(argv, timeout=3):
    import socket
    with open(SERVEUR, encoding="utf-8") as f:
        cfg = json.load(f)
    s = socket.create_connection(("127.0.0.1", cfg["port"]), timeout=timeout)
    s.settimeout(None)
    s.sendall(json.dumps({"jeton": cfg["jeton"], "argv": argv}).encode("utf-8"))
    s.shutdown(1)
    data = b"".join(iter(lambda: s.recv(65536), b""))
    s.close()
    return json.loads(data)


# ============================================================ CLI
MODULES = []


def construire_parseur():
    p = argparse.ArgumentParser(prog="ecran", description="pilote-ecran v2")
    p.add_argument("--abs", action="store_true", help="coordonnées en pixels écran réels")
    p.add_argument("--apres", type=float, help="capture de contrôle N s après l'action")
    p.add_argument("--grille", action="store_true")
    p.add_argument("--marques", action="store_true", help="numéroter les éléments cliquables")
    s = p.add_subparsers(dest="cmd", required=True)
    # options globales acceptées aussi APRÈS la commande
    glob = argparse.ArgumentParser(add_help=False)
    glob.add_argument("--abs", action="store_true", default=argparse.SUPPRESS)
    glob.add_argument("--apres", type=float, default=argparse.SUPPRESS)
    glob.add_argument("--grille", action="store_true", default=argparse.SUPPRESS)
    glob.add_argument("--marques", action="store_true", default=argparse.SUPPRESS)
    glob.add_argument("--sans-controle", action="store_true", default=argparse.SUPPRESS,
                      help="ne pas chercher de boîte d'alerte après l'action")
    p.add_argument("--sans-controle", action="store_true")

    def A(nom, **kw):
        return s.add_parser(nom, parents=[glob], **kw)

    MODULES[:] = modules()
    for m in MODULES:
        m.ajouter_commandes(A)

    c = A("reglage", help="réglages persistants : apercu_ms (0 = sans aperçu), controle (oui/non)")
    c.add_argument("cle", nargs="?", choices=list(DEFAUTS)); c.add_argument("valeur", nargs="?")

    # --- informations
    A("info", help="écran(s), curseur, fenêtre active, état")
    c = A("fenetres", help="fenêtres visibles"); c.add_argument("filtre", nargs="?")
    c = A("couleur", help="couleur d'un pixel"); c.add_argument("x", type=float); c.add_argument("y", type=float)
    c = A("inspecter", help="élément UI sous un point"); c.add_argument("x", type=float); c.add_argument("y", type=float)

    # --- vision
    c = A("capture", help="capture d'écran")
    c.add_argument("--zone", nargs=4, type=float, metavar=("X", "Y", "L", "H"))
    c.add_argument("--fenetre"); c.add_argument("--ecran", choices=["principal", "tous"])
    c.add_argument("--fond", action="store_true", help="capturer --fenetre même cachée derrière d'autres")
    c = A("decouper", help="enregistrer une zone comme modèle d'image")
    c.add_argument("x", type=float); c.add_argument("y", type=float)
    c.add_argument("l", type=float); c.add_argument("h", type=float); c.add_argument("fichier")
    c = A("ocr", help="lire tout le texte visible (zone de la dernière capture)")
    c.add_argument("--zone", nargs=4, type=float); c.add_argument("--brut", action="store_true")
    c.add_argument("--fenetre"); c.add_argument("--fond", action="store_true", help="fenêtre cachée")
    c = A("trouver-texte", help="localiser un texte à l'écran"); c.add_argument("texte")
    c.add_argument("--fenetre"); c.add_argument("--fond", action="store_true")
    c = A("clic-texte", help="cliquer sur un texte trouvé par OCR")
    c.add_argument("texte"); c.add_argument("--n", type=int, default=1); c.add_argument("--fenetre")
    c.add_argument("--bouton", default="gauche", choices=BOUTONS); c.add_argument("--double", action="store_true")
    c.add_argument("--decalage", nargs=2, type=float, default=[0, 0], help="dx dy réels")
    c = A("trouver-image", help="localiser une image modèle"); c.add_argument("modele")
    c.add_argument("--seuil", type=float, default=0.88)
    c = A("clic-image", help="cliquer sur une image modèle"); c.add_argument("modele")
    c.add_argument("--seuil", type=float, default=0.88); c.add_argument("--double", action="store_true")
    c = A("enregistrer", help="enregistrer l'écran en GIF"); c.add_argument("secondes", type=float)
    c.add_argument("--fps", type=float, default=4); c.add_argument("--sortie")

    # --- arbre UI (UI Automation)
    c = A("elements", help="arbre des éléments UI de la fenêtre")
    c.add_argument("--fenetre"); c.add_argument("--profondeur", type=int, default=12)
    c.add_argument("--filtre"); c.add_argument("--tous", action="store_true", help="aussi les non-interactifs")
    c = A("element", help="agir sur un élément UI par son nom")
    c.add_argument("action", choices=["clic", "invoquer", "remplir", "cocher", "decocher", "deplier",
                                       "replier", "selectionner", "focus", "lire", "defiler-vers"])
    c.add_argument("nom", nargs="?"); c.add_argument("valeur", nargs="?")
    c.add_argument("--type"); c.add_argument("--id"); c.add_argument("--index", type=int, default=1)
    c.add_argument("--fenetre"); c.add_argument("--physique", action="store_true",
                                                help="vraie souris/clavier au lieu de l'arrière-plan")
    c = A("formulaire", help="remplir un formulaire : JSON {libellé: valeur} (texte ou fichier)")
    c.add_argument("source"); c.add_argument("--fenetre"); c.add_argument("--physique", action="store_true")
    c = A("connexion", help="se connecter avec un identifiant du coffre (jamais affiché)")
    c.add_argument("nom"); c.add_argument("--fenetre"); c.add_argument("--sans-valider", action="store_true")
    c.add_argument("--physique", action="store_true")
    c = A("secret", help="coffre à identifiants (Gestionnaire d'identification Windows)")
    c.add_argument("action", choices=["ajouter", "liste", "supprimer", "importer", "taper"])
    c.add_argument("nom", nargs="?", help="nom du secret, fichier pour importer, nom.id|nom.mdp pour taper")
    c.add_argument("--element", help="(taper) champ UI cible ; sinon champ ayant le focus")
    c.add_argument("--fenetre")
    c = A("serveur", help="mode rapide : démarrer / arreter / etat")
    c.add_argument("action", choices=["demarrer", "arreter", "etat", "boucle"])
    c.add_argument("--admin", action="store_true",
                   help="démarrer en administrateur (Windows demandera l'accord de l'utilisateur)")
    c = A("clic-marque", help="cliquer l'élément numéroté par --marques"); c.add_argument("n", type=int)
    c.add_argument("--double", action="store_true"); c.add_argument("--bouton", default="gauche", choices=BOUTONS)
    c = A("lire-texte", help="tout le texte d'une fenêtre (même hors écran)"); c.add_argument("--fenetre")

    # --- souris
    c = A("clic"); c.add_argument("x", type=float); c.add_argument("y", type=float)
    c.add_argument("--bouton", default="gauche", choices=BOUTONS)
    c.add_argument("--double", action="store_true"); c.add_argument("--triple", action="store_true")
    c.add_argument("--avec", help="touches maintenues, ex. ctrl ou ctrl+shift")
    c = A("deplacer"); c.add_argument("x", type=float); c.add_argument("y", type=float)
    c.add_argument("--duree", type=float, default=0.0)
    c = A("glisser"); [c.add_argument(k, type=float) for k in ("x1", "y1", "x2", "y2")]
    c.add_argument("--bouton", default="gauche", choices=BOUTONS); c.add_argument("--avec")
    c.add_argument("--duree", type=float, default=0.4)
    c = A("appuyer-bouton"); c.add_argument("bouton", choices=BOUTONS)
    c = A("relacher-bouton"); c.add_argument("bouton", choices=BOUTONS)
    c = A("defiler"); c.add_argument("n", type=int); c.add_argument("--en", nargs=2, type=float)
    c.add_argument("--horizontal", action="store_true")

    # --- clavier
    c = A("taper"); c.add_argument("texte"); c.add_argument("--delai", type=float, default=0.008)
    c = A("coller", help="écrire un texte instantanément via le presse-papiers (restauré)")
    c.add_argument("texte")
    c = A("touches", help="ex. 'ctrl+s'  'alt+tab'  'tab*3, enter'"); c.add_argument("combo")
    c = A("maintenir", help="maintenir une touche"); c.add_argument("touche")
    c = A("relacher", help="relâcher une touche"); c.add_argument("touche")

    # --- presse-papiers
    c = A("pp", help="presse-papiers")
    c.add_argument("action", choices=["lire", "ecrire", "image-lire", "image-ecrire", "fichiers"])
    c.add_argument("valeur", nargs="*")

    # --- fenêtres
    c = A("activer"); c.add_argument("titre")
    c = A("fenetre", help="gérer une fenêtre")
    c.add_argument("titre")
    c.add_argument("action", choices=["agrandir", "reduire", "restaurer", "fermer", "deplacer",
                                       "taille", "gauche", "droite", "haut", "bas", "centrer",
                                       "dessus", "plus-dessus", "plein"])
    c.add_argument("valeurs", nargs="*", type=int)
    A("bureau", help="afficher le bureau (Win+D)")

    # --- applis / système
    c = A("lancer", help="app, fichier, dossier, ms-settings:..."); c.add_argument("cible")
    c.add_argument("args", nargs="*"); c.add_argument("--attendre", help="attendre une fenêtre ayant ce titre")
    c = A("processus"); c.add_argument("filtre", nargs="?")
    c = A("tuer", help="fermer un processus (nom.exe ou PID)"); c.add_argument("cible")
    c.add_argument("--force", action="store_true")
    c = A("volume"); c.add_argument("action", choices=["plus", "moins", "muet", "regler"])
    c.add_argument("valeur", nargs="?", type=int)
    c = A("media"); c.add_argument("action", choices=["lecture", "suivant", "precedent", "stop"])
    c = A("luminosite"); c.add_argument("pourcent", type=int)
    c = A("notifier"); c.add_argument("message"); c.add_argument("--titre", default="Claude")
    c = A("parler", help="synthèse vocale"); c.add_argument("texte"); c.add_argument("--vitesse", type=int, default=0)
    A("verrouiller", help="verrouiller la session")

    # --- attentes
    c = A("attendre"); c.add_argument("secondes", type=float)
    c = A("attendre-texte"); c.add_argument("texte"); c.add_argument("--timeout", type=float, default=15)
    c = A("attendre-disparu"); c.add_argument("texte"); c.add_argument("--timeout", type=float, default=15)
    c = A("attendre-fenetre"); c.add_argument("titre"); c.add_argument("--timeout", type=float, default=15)
    c = A("attendre-stable"); c.add_argument("--timeout", type=float, default=10)
    c = A("attendre-image"); c.add_argument("modele"); c.add_argument("--timeout", type=float, default=15)
    c.add_argument("--seuil", type=float, default=0.88)

    # --- macros
    c = A("macro", help="enchaîner des commandes : fichier .json (liste) ou texte séparé par ' ;; '")
    c.add_argument("source"); c.add_argument("--continuer", action="store_true")
    c.add_argument("--pause", type=float, default=0.15)
    return p


def montrer_rect(rect, etiquette=""):
    x, y = vers_image(*centre(rect))
    return f"{etiquette}centre image ({x},{y}) | réel {centre(rect)} | rect réel {rect}"


ACTIONS_CONTROLEES = {"clic", "clic-texte", "clic-image", "clic-marque", "element", "formulaire",
                      "connexion", "touches", "taper", "coller", "glisser", "lancer", "secret",
                      "relacher-bouton", "excel", "word", "outlook", "powerpoint"}


def modules():
    """Modules d'extension : chacun fournit ajouter_commandes(A) et executer(a, E) -> bool."""
    import importlib
    ici = os.path.dirname(os.path.abspath(__file__))
    if ici not in sys.path:
        sys.path.insert(0, ici)
    res = []
    for nom in ("office", "apprendre", "surveiller", "sandbox", "autotest"):
        try:
            res.append(importlib.import_module(nom))
        except ImportError:
            pass
    return res


def executer(a):
    """Exécute une commande + contrôle automatique des fenêtres/alertes apparues."""
    global DERNIERES_ALERTES
    DERNIERES_ALERTES = []
    controle = (a.cmd in ACTIONS_CONTROLEES and reglage("controle")
                and not getattr(a, "sans_controle", False)
                and not (a.cmd == "secret" and a.action != "taper")
                and not (a.cmd == "element" and getattr(a, "action", "") == "lire"))
    avant = instantane_fenetres() if controle else None
    for m in MODULES:
        if m.executer(a, sys.modules[__name__]):
            break
    else:
        _executer(a)
    if controle:
        alertes, infos = detecter_alertes(*avant)
        for ligne in infos + alertes:
            print(ligne)
        DERNIERES_ALERTES = alertes
        if alertes:
            journal(" | ".join(alertes))


def _executer(a):
    cmd = a.cmd
    if cmd == "info":
        print(json.dumps({"ecran_principal": taille_ecran(), "ecran_virtuel": ecran_virtuel(),
                          "curseur": curseur(), "fenetre_active": fenetre_active(),
                          "zone_travail": zone_travail(), "derniere_capture": {
                              k: v for k, v in lire_etat().items() if k != "marques"},
                          "dossier": DOSSIER}, ensure_ascii=False, indent=1))
    elif cmd == "fenetres":
        for f in lister_fenetres():
            if a.filtre and normaliser(a.filtre) not in normaliser(f["titre"]):
                continue
            etat = "[réduite] " if f["reduite"] else "[agrandie] " if f["agrandie"] else ""
            print(f"{etat}{f['titre']}  rect={f['rect']} pid={f['pid']}")
    elif cmd == "couleur":
        rx, ry = vers_reel(a.x, a.y, a.abs)
        r, g, b = grab([rx, ry, rx + 1, ry + 1]).convert("RGB").getpixel((0, 0))
        print(f"({rx},{ry}) RGB=({r},{g},{b}) #{r:02X}{g:02X}{b:02X}")
    elif cmd == "inspecter":
        auto = _uia()
        rx, ry = vers_reel(a.x, a.y, a.abs)
        c = auto.ControlFromPoint(rx, ry)
        chaine = []
        while c and len(chaine) < 6:
            chaine.append(f"{c.ControlTypeName} « {c.Name} » id={c.AutomationId} rect={rect_ctrl(c)}")
            c = c.GetParentControl()
        print("\n  ↑ ".join(chaine))
    elif cmd == "capture":
        capturer(a.zone, a.fenetre, a.ecran, a.grille, a.marques, a.abs, fond=a.fond)
    elif cmd == "reglage":
        if a.cle and a.valeur is not None:
            v = a.valeur
            v = int(v) if v.lstrip("-").isdigit() else v.lower() in ("oui", "1", "true", "on")
            regler(a.cle, v)
        print(json.dumps({k: reglage(k) for k in DEFAUTS}, ensure_ascii=False))
    elif cmd == "formulaire":
        if os.path.isfile(a.source):
            with open(a.source, encoding="utf-8") as f:
                champs = json.load(f)
        else:
            champs = json.loads(a.source)
        ok, rapport = remplir_formulaire(champs, a.fenetre, a.physique)
        print(f"formulaire : {ok}/{len(champs)} champs remplis", *rapport, sep="\n")
    elif cmd == "connexion":
        for ligne in connexion(a.nom, a.fenetre, not a.sans_valider, a.physique):
            print("  ✓", ligne)
    elif cmd == "secret":
        if a.action == "liste":
            noms = coffre_liste()
            for n in noms:
                s = coffre_lire(n)
                print(f"  {n:<20} id {masque(s['id']):<22} cible « {s['cible']} »")
            print(f"{len(noms)} secret(s) — valeurs jamais affichées")
        elif a.action == "ajouter":
            if not a.nom:
                raise Erreur("donner un nom, ex. `secret ajouter outlook`")
            r = saisir_secret_gui(a.nom)
            if not r:
                raise Erreur("saisie annulée")
            coffre_ecrire(a.nom, r["id"], r["mdp"], r["cible"])
            print(f"« {a.nom} » enregistré dans le coffre (id {masque(r['id'])}, cible « {r['cible']} »)")
        elif a.action == "supprimer":
            ok = advapi32.CredDeleteW(PREFIXE + a.nom, 1, 0)
            print(f"« {a.nom} » supprimé" if ok else f"« {a.nom} » absent")
        elif a.action == "importer":
            # lignes « nom ; identifiant ; mot de passe ; cible » — le fichier est ensuite effacé
            with open(a.nom, encoding="utf-8-sig") as f:
                lignes = [l.rstrip("\n") for l in f if l.strip() and not l.lstrip().startswith("#")]
            noms = []
            for l in lignes:
                parts = [x.strip() for x in l.split(";")]
                if len(parts) < 3:
                    continue
                coffre_ecrire(parts[0], parts[1], parts[2], parts[3] if len(parts) > 3 else "")
                noms.append(parts[0])
            taille = os.path.getsize(a.nom)
            with open(a.nom, "r+b") as f:
                f.write(b"\0" * taille)
            os.remove(a.nom)
            print(f"{len(noms)} secret(s) importé(s) : {', '.join(noms)} — fichier texte écrasé et supprimé")
        elif a.action == "taper":
            v, _ = resoudre_valeur("secret:" + a.nom)
            if a.element:
                c = chercher_element(a.element, None, None, a.fenetre)
                print(appliquer_champ(c, v, False, True).split(" : ")[0], "(secret masqué)")
            else:
                if a.fenetre:
                    verifier_cible(a.fenetre)
                taper(v, journaliser=False)
                print(f"secret tapé dans « {fenetre_active()} » (masqué)")
    elif cmd == "serveur":
        if a.action == "boucle":
            serveur_boucle()
        elif a.action == "demarrer":
            etat = _ping_ok()
            if etat:
                if a.admin and etat != "pong admin":
                    raise Erreur("un serveur NORMAL tourne : `serveur arreter` puis `serveur demarrer --admin`")
                print("serveur déjà actif" + (" (administrateur)" if etat == "pong admin" else ""))
                return
            pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            pyw = pyw if os.path.exists(pyw) else sys.executable
            if a.admin:
                params = f'"{os.path.abspath(__file__)}" serveur boucle'
                r = ctypes.windll.shell32.ShellExecuteW(None, "runas", pyw, params, None, 0)
                if r <= 32:
                    raise Erreur("élévation refusée ou impossible")
                print("Windows demande l'autorisation administrateur à l'utilisateur (fenêtre UAC)…")
                _, t = attendre_condition(lambda: _ping_ok(), 90, 0.5, "l'accord UAC et le démarrage")
            else:
                subprocess.Popen([pyw, os.path.abspath(__file__), "serveur", "boucle"],
                                 creationflags=0x00000008 | 0x00000200 | 0x08000000, close_fds=True)
                _, t = attendre_condition(lambda: _ping_ok(), 15, 0.3, "le démarrage du serveur")
            print(f"serveur démarré en {t}s" + (" en ADMINISTRATEUR — l'arrêter dès que la tâche est finie"
                                                 if _ping_ok() == "pong admin" else "")
                  + " — utiliser ec.py pour les commandes rapides")
        elif a.action == "arreter":
            try:
                print(serveur_appel(["__stop__"])["sortie"].strip())
            except Exception:
                print("aucun serveur actif")
        elif a.action == "etat":
            e = _ping_ok()
            print("serveur actif (administrateur)" if e == "pong admin" else "serveur actif" if e else "serveur arrêté")
    elif cmd == "decouper":
        x1, y1 = vers_reel(a.x, a.y, a.abs)
        x2, y2 = vers_reel(a.x + a.l, a.y + a.h, a.abs)
        chemin = a.fichier if os.path.isabs(a.fichier) else os.path.join(DOSSIER, a.fichier)
        grab([x1, y1, x2, y2]).save(chemin)
        print("modèle enregistré :", chemin)
    elif cmd == "ocr":
        bbox, img = source_ocr(a.fenetre, a.fond, a.zone, a.abs)
        for ln in ocr(bbox, img):
            if a.brut:
                print(ln["texte"])
            else:
                x, y = vers_image(ln["mots"][0]["rect"][0], ln["mots"][0]["rect"][1])
                print(f"({x},{y}) {ln['texte']}")
    elif cmd == "trouver-texte":
        bbox, img = source_ocr(a.fenetre, a.fond)
        res = chercher_texte(a.texte, bbox, img)
        if not res:
            raise Erreur(f"« {a.texte} » introuvable dans "
                         + (f"la fenêtre « {a.fenetre} »." if a.fenetre else "la zone de la dernière capture."))
        for i, t in enumerate(res, 1):
            print(montrer_rect(t["rect"], f"[{i}] « {t['texte']} » ")
                  + (" (fenêtre cachée : l'activer avant de cliquer)" if a.fond else ""))
    elif cmd == "clic-texte":
        if a.fenetre:
            activer(a.fenetre)
        res = chercher_texte(a.texte, bbox_demandee(fenetre=a.fenetre) if a.fenetre else None)
        if len(res) < a.n:
            raise Erreur(f"« {a.texte} » : {len(res)} occurrence(s), --n {a.n} impossible.")
        x, y = centre(res[a.n - 1]["rect"])
        x, y = x + a.decalage[0], y + a.decalage[1]
        r = res[a.n - 1]["rect"]
        cliquer(x, y, a.bouton, 2 if a.double else 1, absolu=True,
                rect_apercu=[r[0] + a.decalage[0], r[1] + a.decalage[1], r[2] + a.decalage[0], r[3] + a.decalage[1]])
        print(f"clic sur « {res[a.n - 1]['texte']} » en ({int(x)},{int(y)}) réels"
              + (f" ({len(res)} occurrences)" if len(res) > 1 else ""))
    elif cmd in ("trouver-image", "clic-image"):
        res = trouver_image(a.modele, a.seuil)
        if not res:
            raise Erreur("Image modèle introuvable (baisser --seuil ?).")
        if cmd == "trouver-image":
            for i, t in enumerate(res, 1):
                print(montrer_rect(t["rect"], f"[{i}] score {t['score']} "))
        else:
            x, y = centre(res[0]["rect"])
            cliquer(x, y, nb=2 if a.double else 1, absolu=True, rect_apercu=res[0]["rect"])
            print(f"clic sur l'image (score {res[0]['score']}) en ({x},{y}) réels")
    elif cmd == "enregistrer":
        from PIL import Image
        sortie = a.sortie or os.path.join(DOSSIER, time.strftime("enregistrement_%H%M%S.gif"))
        w, h = taille_ecran()
        images, dt, t0 = [], 1 / a.fps, time.time()
        while time.time() - t0 < a.secondes:
            im = grab([0, 0, w, h]).convert("RGB")
            images.append(im.resize((960, round(960 * h / w))).quantize(colors=128))
            time.sleep(max(0, dt - 0.05))
        images[0].save(sortie, save_all=True, append_images=images[1:],
                       duration=int(1000 * dt), loop=0)
        print(f"{sortie} ({len(images)} images)")
    elif cmd == "elements":
        q = normaliser(a.filtre) if a.filtre else None
        n = 0
        for c, d in parcourir(a.fenetre, a.profondeur):
            try:
                typ = c.ControlTypeName
                if not a.tous and typ not in INTERACTIFS | {"TextControl", "WindowControl",
                                                            "PaneControl", "GroupControl",
                                                            "ToolBarControl", "ListControl",
                                                            "TabControl", "MenuControl", "TreeControl"}:
                    continue
                nom = c.Name or ""
                if q and q not in normaliser(nom) and q not in normaliser(c.AutomationId or ""):
                    continue
                r = rect_ctrl(c)
                hors = " [hors écran]" if c.IsOffscreen else ""
                print(f"{'  ' * (d - 1)}{typ.replace('Control', '')} « {nom[:70]} »"
                      f"{' id=' + c.AutomationId if c.AutomationId else ''} centre={centre(r)}{hors}")
                n += 1
            except Exception:
                continue
            if n >= 400:
                print("… (tronqué à 400, utiliser --filtre ou --profondeur)")
                break
    elif cmd == "element":
        c = chercher_element(a.nom, a.type, a.id, a.fenetre, a.index)
        desc = f"{c.ControlTypeName.replace('Control', '')} « {c.Name} »"
        if a.action == "lire":
            print(f"{desc} :\n{texte_ctrl(c)}")
        else:
            act = "cocher" if a.action == "decocher" else a.action
            val = "0" if a.action == "decocher" else a.valeur
            with RendreFocus(not a.physique and act != "focus"):
                print(f"{desc} → {agir_element(c, act, val, physique=a.physique)}")
            journal(f"element {a.action} {desc}")
    elif cmd == "clic-marque":
        m = [m for m in lire_etat().get("marques", []) if m["n"] == a.n]
        if not m:
            raise Erreur("Marque inconnue : refaire `--marques capture`.")
        x, y = centre(m[0]["rect"])
        cliquer(x, y, a.bouton, 2 if a.double else 1, absolu=True, rect_apercu=m[0]["rect"])
        print(f"clic sur [{a.n}] {m[0]['type']} « {m[0]['nom']} » en ({x},{y})")
    elif cmd == "lire-texte":
        vus, morceaux = set(), []
        for c, _ in parcourir(a.fenetre, 40, limite_s=12, maxi=8000):
            try:
                typ = c.ControlTypeName
                if typ in ("DocumentControl", "EditControl"):
                    t = texte_ctrl(c)
                elif typ in ("TextControl", "ListItemControl", "HyperlinkControl", "DataItemControl"):
                    t = c.Name
                else:
                    continue
            except Exception:
                continue
            if t and t not in vus:
                vus.add(t)
                morceaux.append(t)
        print("\n".join(morceaux) if morceaux else "(aucun texte exposé — essayer `ocr`)")
    elif cmd == "clic":
        nb = 3 if a.triple else 2 if a.double else 1
        mods = a.avec.split("+") if a.avec else None
        rx, ry = cliquer(a.x, a.y, a.bouton, nb, a.abs, mods)
        print(f"clic {a.bouton} x{nb}{' +' + a.avec if a.avec else ''} en ({rx},{ry}) réels")
    elif cmd == "deplacer":
        print("curseur :", deplacer(a.x, a.y, a.abs, a.duree))
    elif cmd == "glisser":
        d, f = glisser(a.x1, a.y1, a.x2, a.y2, a.abs, a.bouton,
                       a.avec.split("+") if a.avec else None, a.duree)
        print(f"glissé de {d} à {f}")
    elif cmd in ("appuyer-bouton", "relacher-bouton"):
        bouton_brut(a.bouton, cmd == "appuyer-bouton")
        print(f"bouton {a.bouton} {'enfoncé' if cmd == 'appuyer-bouton' else 'relâché'}")
    elif cmd == "defiler":
        defiler(a.n, *(a.en or (None, None)), absolu=a.abs, horizontal=a.horizontal)
        print(f"défilé de {a.n} cran(s){' horizontalement' if a.horizontal else ''}")
    elif cmd == "taper":
        taper(a.texte.replace("\\n", "\n").replace("\\t", "\t"), a.delai)
        print(f"{len(a.texte)} caractères tapés dans « {fenetre_active()} »")
    elif cmd == "coller":
        garde_fou()
        ancien = pp_lire()
        pp_ecrire(a.texte.replace("\\n", "\r\n"))
        combo("ctrl+v")
        time.sleep(0.25)
        if ancien is not None:
            pp_ecrire(ancien)
        print(f"{len(a.texte)} caractères collés dans « {fenetre_active()} »")
    elif cmd == "touches":
        combo(a.combo)
        print(f"touches {a.combo} → « {fenetre_active()} »")
    elif cmd in ("maintenir", "relacher"):
        touche_brute(a.touche, cmd == "maintenir")
        print(f"{a.touche} {'maintenue' if cmd == 'maintenir' else 'relâchée'}")
    elif cmd == "pp":
        v = " ".join(a.valeur)
        if a.action == "lire":
            print(pp_lire() or "(pas de texte dans le presse-papiers)")
        elif a.action == "ecrire":
            pp_ecrire(v); print("presse-papiers mis à jour")
        elif a.action == "image-lire":
            from PIL import ImageGrab
            im = ImageGrab.grabclipboard()
            if isinstance(im, list):
                print("fichiers :", *im, sep="\n  ")
            elif im is None:
                print("(pas d'image)")
            else:
                ch = os.path.join(DOSSIER, "presse_papiers.png"); im.save(ch); print(ch)
        elif a.action == "image-ecrire":
            powershell("Add-Type -A System.Windows.Forms,System.Drawing;"
                       f"[Windows.Forms.Clipboard]::SetImage([Drawing.Image]::FromFile({ps_str(v)}))")
            print("image copiée")
        elif a.action == "fichiers":
            powershell("Set-Clipboard -Path " + ",".join(ps_str(x) for x in a.valeur))
            print("fichiers copiés (prêts à coller dans l'Explorateur)")
    elif cmd == "activer":
        print("fenêtre active :", activer(a.titre))
    elif cmd == "fenetre":
        f = trouver_fenetre(a.titre)
        h = f["hwnd"]
        x1, y1, x2, y2 = f["rect"]
        L, T, R, B = zone_travail()
        W, H = R - L, B - T
        act = a.action
        vals = a.valeurs

        def poser(x, y, w, hh):
            user32.ShowWindow(h, 9)
            user32.MoveWindow(h, x, y, w, hh, True)
        if act == "agrandir": user32.ShowWindow(h, 3)
        elif act == "reduire": user32.ShowWindow(h, 6)
        elif act == "restaurer": user32.ShowWindow(h, 9)
        elif act == "fermer": user32.PostMessageW(h, 0x10, 0, 0)
        elif act == "deplacer": poser(vals[0], vals[1], x2 - x1, y2 - y1)
        elif act == "taille": poser(x1, y1, vals[0], vals[1])
        elif act == "gauche": poser(L, T, W // 2, H)
        elif act == "droite": poser(L + W // 2, T, W // 2, H)
        elif act == "haut": poser(L, T, W, H // 2)
        elif act == "bas": poser(L, T + H // 2, W, H // 2)
        elif act == "plein": poser(L, T, W, H)
        elif act == "centrer":
            w, hh = x2 - x1, y2 - y1
            poser(L + (W - w) // 2, T + (H - hh) // 2, w, hh)
        elif act == "dessus": user32.SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, 0x13)
        elif act == "plus-dessus": user32.SetWindowPos(h, HWND_NOTOPMOST, 0, 0, 0, 0, 0x13)
        journal(f"fenetre {act} {f['titre']}")
        print(f"« {f['titre']} » : {act}")
    elif cmd == "bureau":
        combo("win+d"); print("bureau affiché")
    elif cmd == "lancer":
        cible = a.cible
        if cible.lower().startswith(("http://", "https://")):
            raise Erreur("URL web : passer par Claude in Chrome (règle de sécurité du skill).")
        if a.args:
            subprocess.Popen([cible, *a.args], shell=False)
        else:
            os.startfile(cible)
        journal(f"lance {cible}")
        msg = f"lancé : {cible}"
        if a.attendre:
            _, t = attendre_condition(lambda: any(normaliser(a.attendre) in normaliser(f["titre"])
                                                  for f in lister_fenetres()), 20, quoi=a.attendre)
            activer(a.attendre)
            msg += f" — fenêtre « {fenetre_active()} » prête en {t}s"
        print(msg)
    elif cmd == "processus":
        out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                             encoding="mbcs", errors="replace").stdout
        lignes = [l.strip('"').split('","') for l in out.splitlines() if l]
        for l in sorted(lignes, key=lambda l: -int("".join(ch for ch in l[4] if ch.isdigit()) or 0)):
            if a.filtre and normaliser(a.filtre) not in normaliser(l[0]):
                continue
            print(f"{l[0]:<35} PID {l[1]:<7} {l[4]}")
    elif cmd == "tuer":
        arg = ["/pid", a.cible] if a.cible.isdigit() else ["/im", a.cible]
        r = subprocess.run(["taskkill", *arg, *(["/f"] if a.force else [])],
                           capture_output=True, text=True, encoding="mbcs", errors="replace")
        journal(f"tuer {a.cible}")
        print((r.stdout or r.stderr).strip())
    elif cmd == "volume":
        if a.action == "plus": combo(f"volup*{max(1, (a.valeur or 10) // 2)}")
        elif a.action == "moins": combo(f"voldown*{max(1, (a.valeur or 10) // 2)}")
        elif a.action == "muet": combo("mute")
        elif a.action == "regler":
            combo("voldown*50")
            if a.valeur: combo(f"volup*{round(a.valeur / 2)}")
        print(f"volume : {a.action} {a.valeur or ''}")
    elif cmd == "media":
        combo({"lecture": "playpause", "suivant": "mediasuivant",
               "precedent": "mediaprecedent", "stop": "mediastop"}[a.action])
        print("média :", a.action)
    elif cmd == "luminosite":
        powershell("(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods)"
                   f".WmiSetBrightness(1,{max(0, min(100, a.pourcent))})")
        print(f"luminosité {a.pourcent} %")
    elif cmd == "notifier":
        powershell("Add-Type -A System.Windows.Forms,System.Drawing;"
                   "$n=New-Object Windows.Forms.NotifyIcon;$n.Icon=[Drawing.SystemIcons]::Information;"
                   f"$n.Visible=$true;$n.ShowBalloonTip(6000,{ps_str(a.titre)},{ps_str(a.message)},'Info');"
                   "Start-Sleep 7;$n.Dispose()")
        print("notification affichée")
    elif cmd == "parler":
        powershell("Add-Type -A System.Speech;$s=New-Object Speech.Synthesis.SpeechSynthesizer;"
                   "$v=$s.GetInstalledVoices()|?{$_.VoiceInfo.Culture.Name -like 'fr*'}|select -f 1;"
                   "if($v){$s.SelectVoice($v.VoiceInfo.Name)};"
                   f"$s.Rate={a.vitesse};$s.Speak({ps_str(a.texte)})", timeout=300)
        print("dit :", a.texte)
    elif cmd == "verrouiller":
        user32.LockWorkStation(); print("session verrouillée")
    elif cmd == "attendre":
        time.sleep(a.secondes)
    elif cmd == "attendre-texte":
        r, t = attendre_condition(lambda: chercher_texte(a.texte, [0, 0, *taille_ecran()]),
                                  a.timeout, quoi=f"« {a.texte} »")
        print(f"« {a.texte} » apparu après {t}s — " + montrer_rect(r[0]["rect"]))
    elif cmd == "attendre-disparu":
        _, t = attendre_condition(lambda: not chercher_texte(a.texte, [0, 0, *taille_ecran()]),
                                  a.timeout, quoi=f"la disparition de « {a.texte} »")
        print(f"« {a.texte} » disparu après {t}s")
    elif cmd == "attendre-fenetre":
        _, t = attendre_condition(lambda: any(normaliser(a.titre) in normaliser(f["titre"])
                                              for f in lister_fenetres()), a.timeout, quoi=a.titre)
        print(f"fenêtre « {a.titre} » présente après {t}s")
    elif cmd == "attendre-stable":
        print(f"écran stable après {ecran_stable(a.timeout)}s")
    elif cmd == "attendre-image":
        r, t = attendre_condition(lambda: trouver_image(a.modele, a.seuil, [0, 0, *taille_ecran()], 1),
                                  a.timeout, quoi=a.modele)
        print(f"image apparue après {t}s — " + montrer_rect(r[0]["rect"]))
    elif cmd == "macro":
        if os.path.isfile(a.source):
            with open(a.source, encoding="utf-8") as f:
                etapes = json.load(f)
        else:
            etapes = [e.strip() for e in a.source.split(";;") if e.strip()]
        p = construire_parseur()
        for i, e in enumerate(etapes, 1):
            argv = e if isinstance(e, list) else shlex.split(e)
            print(f"— étape {i}/{len(etapes)} : {' '.join(argv)}")
            try:
                sous = p.parse_args(argv)
                if sous.cmd == "macro":
                    raise Erreur("macro imbriquée interdite")
                executer(sous)
                if DERNIERES_ALERTES and not a.continuer:
                    raise Erreur("une boîte d'alerte est apparue")
            except (Erreur, SystemExit, Exception) as ex:
                print(f"   ÉCHEC : {ex}")
                if not a.continuer:
                    raise Erreur(f"macro arrêtée à l'étape {i}/{len(etapes)} — vérifier l'écran avant de continuer")
            time.sleep(a.pause)
        print("macro terminée")
        return
    if a.apres is not None and cmd not in ("capture",):
        time.sleep(a.apres)
        capturer(grille=a.grille, marques=a.marques)


def _ping_ok():
    """'pong', 'pong admin' ou '' (arrêté)."""
    try:
        r = serveur_appel(["__ping__"], 1)["sortie"].strip()
        return r if r.startswith("pong") else ""
    except Exception:
        return ""


def main():
    a = construire_parseur().parse_args()
    try:
        executer(a)
    except Erreur as e:
        print("ERREUR :", e)
        sys.exit(2)


if __name__ == "__main__":
    main()
