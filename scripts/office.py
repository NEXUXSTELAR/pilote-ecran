"""Module Office de pilote-ecran : Excel / Word / Outlook / PowerPoint via COM.
Beaucoup plus rapide et fiable que des clics : on parle directement aux logiciels.

Principe de sécurité :
- un fichier DÉJÀ OUVERT par l'utilisateur est modifié en direct, jamais enregistré
  sans --enregistrer ;
- un fichier fermé est ouvert dans une instance INVISIBLE séparée, puis refermé ;
- Outlook : uniquement des BROUILLONS ; l'envoi exige --envoyer (et son accord).
"""
import csv
import io
import json
import os


def ajouter_commandes(A):
    c = A("excel", help="Excel : lire / ecrire / actif / feuilles / pdf")
    c.add_argument("action", choices=["lire", "ecrire", "actif", "feuilles", "pdf"])
    c.add_argument("fichier", nargs="?", help="classeur .xlsx (sauf pour actif)")
    c.add_argument("--feuille"); c.add_argument("--plage", help="ex. A1:D20 (défaut : zone utilisée)")
    c.add_argument("--valeurs", help="JSON : valeur, liste ou liste de listes ; '=FORMULE' accepté")
    c.add_argument("--csv", help="fichier CSV à écrire à partir de --plage")
    c.add_argument("--enregistrer", action="store_true", help="enregistrer un classeur déjà ouvert")
    c.add_argument("--max", type=int, default=200, help="lignes affichées au maximum")

    c = A("word", help="Word : lire / creer / remplacer / pdf")
    c.add_argument("action", choices=["lire", "creer", "remplacer", "pdf"])
    c.add_argument("fichier")
    c.add_argument("--texte", help="contenu (Markdown simple : # titres, - puces, **gras**)")
    c.add_argument("--depuis", help="fichier .md/.txt à convertir")
    c.add_argument("--ancien"); c.add_argument("--nouveau")
    c.add_argument("--enregistrer", action="store_true")

    c = A("outlook", help="Outlook : lire les mails / préparer un brouillon")
    c.add_argument("action", choices=["lire", "brouillon", "dossiers"])
    c.add_argument("--n", type=int, default=10); c.add_argument("--non-lus", action="store_true")
    c.add_argument("--dossier", default="inbox", help="inbox | sent | drafts | nom de dossier")
    c.add_argument("--cherche", help="filtrer sur l'objet ou l'expéditeur")
    c.add_argument("--corps", action="store_true", help="afficher le corps (lire)")
    c.add_argument("--a"); c.add_argument("--cc"); c.add_argument("--objet"); c.add_argument("--message")
    c.add_argument("--pj", nargs="*", default=[])
    c.add_argument("--envoyer", action="store_true", help="ENVOYER (uniquement avec l'accord explicite)")

    c = A("powerpoint", help="PowerPoint : lire le texte / exporter en PDF")
    c.add_argument("action", choices=["lire", "pdf"]); c.add_argument("fichier")


# ------------------------------------------------------------------ outils COM
def _com():
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    return win32com.client


def _chemin(f):
    return os.path.abspath(os.path.expandvars(os.path.expanduser(f)))


class ClasseurExcel:
    """Contexte : classeur déjà ouvert (live) ou ouvert en invisible puis refermé."""

    def __init__(self, fichier, lecture=False, creer=False):
        self.fichier, self.lecture, self.creer = _chemin(fichier), lecture, creer
        self.app = self.wb = None
        self.live = False

    def __enter__(self):
        w = _com()
        try:
            app = w.GetActiveObject("Excel.Application")
            for wb in app.Workbooks:
                if os.path.normcase(wb.FullName) == os.path.normcase(self.fichier):
                    self.app, self.wb, self.live = app, wb, True
                    return self
        except Exception:
            pass
        self.app = w.DispatchEx("Excel.Application")
        self.app.Visible = False
        self.app.DisplayAlerts = False
        if not os.path.exists(self.fichier):
            if not self.creer:
                raise FileNotFoundError(self.fichier)
            self.wb = self.app.Workbooks.Add()
            self.wb.SaveAs(self.fichier)
        else:
            self.wb = self.app.Workbooks.Open(self.fichier, ReadOnly=self.lecture)
        return self

    def __exit__(self, *exc):
        if not self.live:
            try:
                self.wb.Close(SaveChanges=False)
            finally:
                self.app.Quit()
        return False


def _plage(ws, plage):
    return ws.Range(plage) if plage else ws.UsedRange


def _tableau(v):
    if v is None:
        return [[""]]
    if not isinstance(v, tuple):
        return [[v]]
    return [list(r) if isinstance(r, tuple) else [r] for r in v]


def _fmt(x):
    if x is None:
        return ""
    if isinstance(x, float) and x.is_integer():
        return str(int(x))
    return str(x)


def _afficher(t, maxi, E):
    for i, ligne in enumerate(t[:maxi]):
        print(" | ".join(_fmt(x) for x in ligne))
    if len(t) > maxi:
        print(f"… {len(t) - maxi} ligne(s) de plus (--max)")


def _ecrire_valeurs(rng_depart, valeurs):
    if not isinstance(valeurs, list):
        valeurs = [[valeurs]]
    elif valeurs and not isinstance(valeurs[0], list):
        valeurs = [valeurs]
    ws = rng_depart.Worksheet
    r0, c0 = rng_depart.Row, rng_depart.Column
    n = 0
    for i, ligne in enumerate(valeurs):
        for j, v in enumerate(ligne):
            cel = ws.Cells(r0 + i, c0 + j)
            if isinstance(v, str) and v.startswith("="):
                cel.FormulaLocal = v
            else:
                cel.Value = v
            n += 1
    return n


# ------------------------------------------------------------------ Word : Markdown simple
def _md_vers_word(doc, texte):
    sel = doc.Application.Selection if doc.Application.Visible else None
    rng = doc.Content
    rng.Text = ""
    paragraphes = texte.replace("\r\n", "\n").split("\n")
    for ligne in paragraphes:
        style, contenu = -1, ligne  # -1 = wdStyleNormal
        if ligne.startswith("### "):
            style, contenu = -4, ligne[4:]
        elif ligne.startswith("## "):
            style, contenu = -3, ligne[3:]
        elif ligne.startswith("# "):
            style, contenu = -2, ligne[2:]
        elif ligne.lstrip().startswith(("- ", "* ")):
            style, contenu = -49, ligne.lstrip()[2:]  # wdStyleListBullet
        fin = doc.Content
        fin.Collapse(0)  # wdCollapseEnd
        brut = contenu.replace("**", "")
        fin.InsertAfter(brut)
        fin.Style = style
        # gras **…**
        if "**" in contenu:
            pos, gras, k = 0, False, 0
            for morceau in contenu.split("**"):
                if gras and morceau:
                    r = doc.Range(fin.Start + pos, fin.Start + pos + len(morceau))
                    r.Font.Bold = True
                pos += len(morceau)
                gras = not gras
        doc.Content.InsertParagraphAfter()
    del sel


def executer(a, E):
    cmd = a.cmd
    if cmd not in ("excel", "word", "outlook", "powerpoint"):
        return False
    try:
        globals()["_" + cmd](a, E)
    except FileNotFoundError as e:
        raise E.Erreur(f"Fichier introuvable : {e}")
    except E.Erreur:
        raise
    except Exception as e:
        raise E.Erreur(f"{cmd} : {getattr(e, 'excepinfo', None) and e.excepinfo[2] or e}")
    return True


# ------------------------------------------------------------------ Excel
def _excel(a, E):
    if a.action == "actif":
        w = _com()
        try:
            app = w.GetActiveObject("Excel.Application")
        except Exception:
            raise E.Erreur("Excel n'est pas ouvert.")
        wb, ws, sel = app.ActiveWorkbook, app.ActiveSheet, app.Selection
        print(f"classeur « {wb.Name} » · feuille « {ws.Name} » · sélection {sel.Address.replace('$', '')}")
        rng = sel if sel.Count > 1 else ws.UsedRange
        print(f"contenu de {rng.Address.replace('$', '')} :")
        _afficher(_tableau(rng.Value), a.max, E)
        return
    if not a.fichier:
        raise E.Erreur("indiquer le fichier .xlsx")
    lecture = a.action in ("lire", "feuilles", "pdf")
    with ClasseurExcel(a.fichier, lecture=lecture, creer=a.action == "ecrire") as x:
        ws = x.wb.Worksheets(a.feuille) if a.feuille else x.wb.ActiveSheet
        if a.action == "feuilles":
            for s in x.wb.Worksheets:
                u = s.UsedRange
                print(f"« {s.Name} » : {u.Rows.Count} lignes × {u.Columns.Count} colonnes ({u.Address.replace('$', '')})")
        elif a.action == "lire":
            rng = _plage(ws, a.plage)
            t = _tableau(rng.Value)
            if a.csv:
                with open(_chemin(a.csv), "w", newline="", encoding="utf-8-sig") as f:
                    csv.writer(f, delimiter=";").writerows([[_fmt(v) for v in l] for l in t])
                print(f"{len(t)} lignes exportées vers {_chemin(a.csv)}")
            else:
                print(f"« {ws.Name} » {rng.Address.replace('$', '')} ({len(t)} lignes)"
                      + (" — classeur ouvert à l'écran" if x.live else ""))
                _afficher(t, a.max, E)
        elif a.action == "ecrire":
            if a.valeurs is None:
                raise E.Erreur("--valeurs requis, ex. --valeurs '[[\"Nom\",\"Note\"],[\"Dupont\",16]]'")
            n = _ecrire_valeurs(ws.Range(a.plage or "A1"), json.loads(a.valeurs))
            if x.live:
                if a.enregistrer:
                    x.wb.Save()
                print(f"{n} cellule(s) écrite(s) dans le classeur OUVERT « {x.wb.Name} »"
                      + (" et enregistré" if a.enregistrer else " (pas enregistré : --enregistrer)"))
            else:
                x.wb.Save()
                print(f"{n} cellule(s) écrite(s) et enregistrée(s) dans {x.fichier}")
            E.journal(f"excel ecrire {n} cellules {x.fichier}")
        elif a.action == "pdf":
            sortie = os.path.splitext(x.fichier)[0] + ".pdf"
            ws.ExportAsFixedFormat(0, sortie)
            print("PDF :", sortie)


# ------------------------------------------------------------------ Word
def _word(a, E):
    w = _com()
    f = _chemin(a.fichier)
    live, app, doc = False, None, None
    try:
        app = w.GetActiveObject("Word.Application")
        for d in app.Documents:
            if os.path.normcase(d.FullName) == os.path.normcase(f):
                live, doc = True, d
    except Exception:
        pass
    if not live:
        app = w.DispatchEx("Word.Application")
        app.Visible = False
        app.DisplayAlerts = 0
    try:
        if a.action == "creer":
            if os.path.exists(f) and not live:
                raise E.Erreur(f"{f} existe déjà (refus d'écraser).")
            texte = a.texte or ""
            if a.depuis:
                with open(_chemin(a.depuis), encoding="utf-8") as h:
                    texte = h.read()
            doc = doc or app.Documents.Add()
            _md_vers_word(doc, texte)
            doc.SaveAs2(f, 16)  # wdFormatDocumentDefault
            print(f"document créé : {f} ({doc.Paragraphs.Count} paragraphes)")
            E.journal(f"word creer {f}")
            return
        if not doc:
            doc = app.Documents.Open(f, ReadOnly=a.action in ("lire", "pdf"))
        if a.action == "lire":
            print(doc.Content.Text.replace("\r", "\n").strip())
        elif a.action == "remplacer":
            if not a.ancien:
                raise E.Erreur("--ancien et --nouveau requis")
            rng = doc.Content
            n = 0
            fnd = rng.Find
            fnd.ClearFormatting()
            while fnd.Execute(FindText=a.ancien, MatchCase=True, Forward=True, Wrap=0):
                rng.Text = a.nouveau or ""
                rng.Collapse(0)
                n += 1
                if n > 10000:
                    break
            if not live or a.enregistrer:
                doc.Save()
            print(f"{n} remplacement(s)" + (" — document ouvert, non enregistré (--enregistrer)"
                                             if live and not a.enregistrer else " — enregistré"))
            E.journal(f"word remplacer {n} {f}")
        elif a.action == "pdf":
            sortie = os.path.splitext(f)[0] + ".pdf"
            doc.ExportAsFixedFormat(sortie, 17)
            print("PDF :", sortie)
    finally:
        if not live:
            try:
                if doc is not None:
                    doc.Close(False)
            except Exception:
                pass
            app.Quit()


# ------------------------------------------------------------------ Outlook
DOSSIERS = {"inbox": 6, "boite": 6, "sent": 5, "envoyes": 5, "drafts": 16, "brouillons": 16,
            "deleted": 3, "corbeille": 3, "outbox": 4}


def _outlook(a, E):
    w = _com()
    app = w.Dispatch("Outlook.Application")
    ns = app.GetNamespace("MAPI")
    if a.action == "dossiers":
        def rec(dos, niv=0):
            print("  " * niv + f"{dos.Name} ({dos.Items.Count})")
            if niv < 2:
                for s in dos.Folders:
                    rec(s, niv + 1)
        for racine in ns.Folders:
            rec(racine)
        return
    if a.action == "lire":
        cle = E.normaliser(a.dossier)
        if cle in DOSSIERS:
            dos = ns.GetDefaultFolder(DOSSIERS[cle])
        else:
            dos = None
            for racine in ns.Folders:
                for s in racine.Folders:
                    if E.normaliser(s.Name) == cle:
                        dos = s
            if dos is None:
                raise E.Erreur(f"dossier « {a.dossier} » introuvable (voir `outlook dossiers`)")
        items = dos.Items
        items.Sort("[ReceivedTime]", True)
        if a.non_lus:
            items = items.Restrict("[UnRead] = True")
        n = 0
        for it in items:
            try:
                obj, exp = it.Subject or "", getattr(it, "SenderName", "") or ""
                if a.cherche and E.normaliser(a.cherche) not in E.normaliser(obj + " " + exp):
                    continue
                date = str(getattr(it, "ReceivedTime", ""))[:16]
                pj = it.Attachments.Count
                print(f"{'●' if getattr(it, 'UnRead', False) else ' '} {date} | {exp[:30]:<30} | {obj[:80]}"
                      + (f" [{pj} PJ]" if pj else ""))
                if a.corps:
                    print("    " + (it.Body or "").strip()[:1500].replace("\n", "\n    "))
                n += 1
            except Exception:
                continue
            if n >= a.n:
                break
        print(f"— {n} message(s) ({dos.Name})")
        return
    if a.action == "brouillon":
        if not (a.a and a.objet):
            raise E.Erreur("--a et --objet requis")
        m = app.CreateItem(0)
        m.To, m.Subject = a.a, a.objet
        if a.cc:
            m.CC = a.cc
        m.Body = (a.message or "").replace("\\n", "\n")
        for p in a.pj:
            p = _chemin(p)
            if not os.path.exists(p):
                raise E.Erreur(f"pièce jointe introuvable : {p}")
            m.Attachments.Add(p)
        if a.envoyer:
            m.Send()
            print(f"MAIL ENVOYÉ à {a.a} : « {a.objet} »")
            E.journal(f"outlook ENVOI à {a.a} objet {a.objet}")
        else:
            m.Save()
            m.Display(False)
            print(f"brouillon prêt et affiché (à {a.a}, « {a.objet} », {len(a.pj)} PJ) — "
                  "l'utilisateur relit et clique Envoyer")
            E.journal(f"outlook brouillon à {a.a}")


# ------------------------------------------------------------------ PowerPoint
def _powerpoint(a, E):
    w = _com()
    f = _chemin(a.fichier)
    app = w.DispatchEx("PowerPoint.Application")
    pres = app.Presentations.Open(f, ReadOnly=True, Untitled=False, WithWindow=False)
    try:
        if a.action == "lire":
            for i, sl in enumerate(pres.Slides, 1):
                textes = []
                for sh in sl.Shapes:
                    try:
                        if sh.HasTextFrame and sh.TextFrame.HasText:
                            textes.append(sh.TextFrame.TextRange.Text.replace("\r", " / "))
                    except Exception:
                        pass
                print(f"--- diapo {i} : " + " | ".join(textes))
        else:
            sortie = os.path.splitext(f)[0] + ".pdf"
            pres.SaveAs(sortie, 32)
            print("PDF :", sortie)
    finally:
        pres.Close()
        if app.Presentations.Count == 0:
            app.Quit()
