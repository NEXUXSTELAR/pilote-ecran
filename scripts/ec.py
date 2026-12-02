"""Client rapide de pilote-ecran : envoie la commande au serveur déjà chargé.
Si le serveur ne tourne pas, exécute ecran.py normalement (plus lent).
Usage identique :  py -S ec.py <commande> [...]
"""
import json
import os
import socket
import subprocess
import sys

DOSSIER = os.path.join(os.environ.get("TEMP", "."), "pilote-ecran")
argv = sys.argv[1:]
try:
    if argv[:1] == ["serveur"]:
        raise OSError  # la gestion du serveur s'exécute toujours en local
    with open(os.path.join(DOSSIER, "serveur.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    s = socket.create_connection(("127.0.0.1", cfg["port"]), timeout=1)
    s.settimeout(None)
    s.sendall(json.dumps({"jeton": cfg["jeton"], "argv": argv}).encode("utf-8"))
    s.shutdown(socket.SHUT_WR)
    rep = json.loads(b"".join(iter(lambda: s.recv(65536), b"")))
    sys.stdout.buffer.write(rep["sortie"].encode("utf-8"))
    sys.stdout.flush()
    sys.exit(rep["code"])
except (OSError, ValueError, KeyError):
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ecran.py")
    sys.exit(subprocess.call([sys.executable, script, *argv]))
