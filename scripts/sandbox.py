"""Module Windows Sandbox de pilote-ecran : un bureau ISOLÉ et jetable où Claude travaille
en vrai parallèle, sans jamais toucher la souris de l'utilisateur.

- `sandbox etat`      : disponible ? activé ? en cours ?
- `sandbox activer`   : affiche la commande (admin + redémarrage : c'est l'utilisateur qui la lance)
- `sandbox demarrer`  : lance la sandbox avec Python et pilote-ecran (lecture seule) +
                        un dossier d'échange %USERPROFILE%\\Documents\\Sandbox-echange
- `sandbox cmd ...`   : exécute une commande pilote-ecran DANS la sandbox, ex.
                        `sandbox cmd capture`  (la capture revient dans le dossier d'échange)
- `sandbox arreter`
Communication par fichiers dans le dossier d'échange (pas de réseau nécessaire).
Tout ce qui est fait dans la sandbox disparaît à sa fermeture (sauf le dossier d'échange).
"""
import json
import os
import subprocess
import sys
import time
import uuid

EXE = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "WindowsSandbox.exe")
ECHANGE = os.path.join(os.path.expanduser("~"), "Documents", "Sandbox-echange")
SCRIPTS = os.path.dirname(os.path.abspath(__file__))
PY_HOTE = os.path.dirname(sys.executable)
DANS_PY, DANS_SCRIPTS, DANS_ECH = r"C:\Python", r"C:\pilote", r"C:\echange"


def ajouter_commandes(A):
    c = A("sandbox", help="bureau isolé Windows Sandbox (vrai parallèle)")
    c.add_argument("action", choices=["etat", "activer", "demarrer", "arreter", "cmd", "agent"])
    c.add_argument("reste", nargs="*", help="(cmd) la commande pilote-ecran à exécuter dedans")
    c.add_argument("--reseau", action="store_true", help="autoriser internet dans la sandbox")
    c.add_argument("--timeout", type=float, default=120)


def executer(a, E):
    if a.cmd != "sandbox":
        return False
    globals()["_" + a.action](a, E)
    return True


def _en_cours():
    out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                         encoding="mbcs", errors="replace").stdout.lower()
    return "windowssandbox" in out


def _etat(a, E):
    if not os.path.exists(EXE):
        print("Windows Sandbox : NON ACTIVÉ sur ce PC (Windows 11 Pro le permet). Voir `sandbox activer`.")
        return
    agent = os.path.exists(os.path.join(ECHANGE, "agent.pret"))
    print("Windows Sandbox : activé · " + ("EN COURS" if _en_cours() else "arrêtée")
          + (" · agent pilote-ecran prêt" if agent and _en_cours() else ""))


def _activer(a, E):
    print("À lancer par l'utilisateur dans un PowerShell ADMINISTRATEUR, puis redémarrer le PC :\n"
          "  Enable-WindowsOptionalFeature -Online -FeatureName Containers-DisposableClientVM -All\n"
          "(la virtualisation doit être activée dans le BIOS ; l'hyperviseur est déjà présent sur ce PC)")


def _wsb(reseau):
    logon = (f'cmd /c start "" "{DANS_PY}\\pythonw.exe" "{DANS_SCRIPTS}\\ecran.py" sandbox agent')
    return f"""<Configuration>
  <VGpu>Enable</VGpu>
  <Networking>{'Enable' if reseau else 'Disable'}</Networking>
  <ClipboardRedirection>Disable</ClipboardRedirection>
  <MappedFolders>
    <MappedFolder><HostFolder>{PY_HOTE}</HostFolder><SandboxFolder>{DANS_PY}</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder>
    <MappedFolder><HostFolder>{SCRIPTS}</HostFolder><SandboxFolder>{DANS_SCRIPTS}</SandboxFolder><ReadOnly>true</ReadOnly></MappedFolder>
    <MappedFolder><HostFolder>{ECHANGE}</HostFolder><SandboxFolder>{DANS_ECH}</SandboxFolder><ReadOnly>false</ReadOnly></MappedFolder>
  </MappedFolders>
  <LogonCommand><Command>{logon}</Command></LogonCommand>
</Configuration>"""


def _demarrer(a, E):
    if not os.path.exists(EXE):
        raise E.Erreur("Windows Sandbox n'est pas activé : `sandbox activer`.")
    if _en_cours():
        print("sandbox déjà en cours")
        return
    os.makedirs(ECHANGE, exist_ok=True)
    for f in os.listdir(ECHANGE):
        if f.startswith(("req_", "rep_")) or f == "agent.pret":
            os.remove(os.path.join(ECHANGE, f))
    wsb = os.path.join(E.DOSSIER, "pilote.wsb")
    with open(wsb, "w", encoding="utf-8") as f:
        f.write(_wsb(a.reseau))
    os.startfile(wsb)
    print("sandbox en démarrage (≈ 30-60 s)…", flush=True)
    E.attendre_condition(lambda: os.path.exists(os.path.join(ECHANGE, "agent.pret")), 180, 2,
                         "l'agent dans la sandbox")
    print(f"sandbox prête — `sandbox cmd <commande>` ; échange : {ECHANGE}")


def _arreter(a, E):
    subprocess.run(["taskkill", "/im", "WindowsSandboxRemoteSession.exe", "/f"], capture_output=True)
    subprocess.run(["taskkill", "/im", "WindowsSandbox.exe", "/f"], capture_output=True)
    subprocess.run(["taskkill", "/im", "WindowsSandboxClient.exe", "/f"], capture_output=True)
    print("sandbox fermée (son contenu est effacé)")


def _cmd(a, E):
    if not a.reste:
        raise E.Erreur("ex. `sandbox cmd capture` ou `sandbox cmd lancer notepad.exe`")
    if not os.path.exists(os.path.join(ECHANGE, "agent.pret")):
        raise E.Erreur("agent absent : `sandbox demarrer` d'abord")
    ident = uuid.uuid4().hex[:10]
    with open(os.path.join(ECHANGE, f"req_{ident}.json"), "w", encoding="utf-8") as f:
        json.dump({"argv": a.reste}, f, ensure_ascii=False)
    rep = os.path.join(ECHANGE, f"rep_{ident}.json")
    E.attendre_condition(lambda: os.path.exists(rep), a.timeout, 0.3, "la réponse de la sandbox")
    time.sleep(0.1)
    with open(rep, encoding="utf-8") as f:
        r = json.load(f)
    os.remove(rep)
    print(r["sortie"].replace(DANS_ECH, ECHANGE).rstrip())
    if r["code"]:
        raise E.Erreur(f"commande échouée dans la sandbox (code {r['code']})")


def _agent(a, E):
    """Tourne DANS la sandbox : exécute les requêtes déposées dans C:\\echange."""
    import contextlib
    import io
    os.environ["TEMP"] = DANS_ECH  # captures et état visibles depuis l'hôte
    E.DOSSIER = DANS_ECH
    E.ETAT = os.path.join(DANS_ECH, "etat.json")
    E.JOURNAL = os.path.join(DANS_ECH, "journal-sandbox.log")
    p = E.construire_parseur()
    open(os.path.join(DANS_ECH, "agent.pret"), "w").close()
    while True:
        for f in sorted(os.listdir(DANS_ECH)):
            if not (f.startswith("req_") and f.endswith(".json")):
                continue
            chemin = os.path.join(DANS_ECH, f)
            try:
                with open(chemin, encoding="utf-8") as h:
                    argv = json.load(h)["argv"]
                os.remove(chemin)
            except Exception:
                continue
            buf, code = io.StringIO(), 0
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                try:
                    ns = p.parse_args(argv)
                    if ns.cmd == "sandbox":
                        raise E.Erreur("commande sandbox interdite dans la sandbox")
                    E.executer(ns)
                except E.Erreur as e:
                    print("ERREUR :", e)
                    code = 2
                except SystemExit as e:
                    code = e.code if isinstance(e.code, int) else 2
                except Exception as e:
                    print("ERREUR interne :", repr(e))
                    code = 1
            tmp = os.path.join(DANS_ECH, "tmp_" + f[4:])
            with open(tmp, "w", encoding="utf-8") as h:
                json.dump({"sortie": buf.getvalue(), "code": code}, h, ensure_ascii=False)
            os.replace(tmp, os.path.join(DANS_ECH, "rep_" + f[4:]))
        time.sleep(0.2)
