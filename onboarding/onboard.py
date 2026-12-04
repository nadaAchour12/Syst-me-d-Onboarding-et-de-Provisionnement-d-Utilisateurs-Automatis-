#!/usr/bin/env python3

import argparse
import csv
import datetime
import grp
import json
import logging
import os
import pwd
import re
import secrets
import shutil
import string
import subprocess
import sys
import tempfile

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG = os.path.join(SCRIPT_DIR, "config", "config.json")

ROLE_PREFIX = "role_"
MANAGED_GROUP = "onboarded"
SUDOERS_DIR = "/etc/sudoers.d"
SUDOERS_PREFIX = "onboard_"

USERNAME_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")
SSH_KEY_RE = re.compile(r"^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp\d+|sk-ssh-ed25519@openssh\.com) [A-Za-z0-9+/=]+( .*)?$")

DRY_RUN = False
log = logging.getLogger("onboard")


# Utilitaires
class OnboardError(Exception):
    pass


def setup_logging(log_file):
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
    log.addHandler(console)
    if not DRY_RUN:
        try:
            fh = logging.FileHandler(log_file)
            fh.setFormatter(fmt)
            log.addHandler(fh)
        except OSError as e:
            log.warning("Impossible d'ecrire le journal %s : %s", log_file, e)


def run(cmd, input_text=None, check=True, quiet=False):
    printable = " ".join(cmd)
    if DRY_RUN:
        print(f"  [dry-run] {printable}" + ("  <<< (stdin masque)" if input_text else ""))
        return subprocess.CompletedProcess(cmd, 0, "", "")
    if not quiet:
        log.info("$ %s", printable)
    res = subprocess.run(cmd, input=input_text, text=True, capture_output=True)
    if check and res.returncode != 0:
        raise OnboardError(f"Echec de '{printable}' : {res.stderr.strip()}")
    return res


def load_config(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise OnboardError(f"Configuration illisible ({path}) : {e}")


def size_to_kb(size):
    s = str(size).strip().upper()
    m = re.fullmatch(r"(\d+)([KMGT]?)", s)
    if not m:
        raise OnboardError(f"Taille invalide : {size}")
    n, unit = int(m.group(1)), m.group(2)
    mult = {"": 1, "K": 1, "M": 1024, "G": 1024 ** 2, "T": 1024 ** 3}[unit]
    return n * mult


def group_exists(name):
    try:
        grp.getgrnam(name)
        return True
    except KeyError:
        return False


def user_exists(name):
    try:
        pwd.getpwnam(name)
        return True
    except KeyError:
        return False


def generate_password(length=14):
    symbols = "!@#%^*-_=+?"
    alphabet = string.ascii_letters + string.digits + symbols
    while True:
        pwd_ = "".join(secrets.choice(alphabet) for _ in range(length))
        if (any(c.islower() for c in pwd_) and any(c.isupper() for c in pwd_)
                and any(c.isdigit() for c in pwd_) and any(c in symbols for c in pwd_)):
            return pwd_


def quotas_enabled(fs):
    if DRY_RUN:
        return True
    if not shutil.which("quotaon"):
        return False
    res = subprocess.run(["quotaon", "-p", fs], text=True, capture_output=True)
    return " is on" in res.stdout


def strip_accents(text):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


def make_username(prenom, nom):
    base = strip_accents(f"{prenom[:1]}{nom}").lower()
    base = re.sub(r"[^a-z0-9]", "", base)
    return base[:32] or None


# Lecture des fichiers d'entree
def read_users_file(path):
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".csv":
            with open(path, newline="", encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
        elif ext == ".json":
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            rows = data["utilisateurs"] if isinstance(data, dict) else data
        else:
            raise OnboardError("Format non supporte (utiliser .csv ou .json)")
    except (OSError, json.JSONDecodeError, KeyError) as e:
        raise OnboardError(f"Lecture de {path} impossible : {e}")

    users = []
    for i, r in enumerate(rows, start=1):
        r = {k.strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in r.items() if k}
        groupes = r.get("groupes", "") or []
        if isinstance(groupes, str):
            groupes = [g.strip() for g in groupes.split(";") if g.strip()]
        users.append({
            "ligne": i,
            "username": r.get("username") or "",
            "prenom": r.get("prenom", ""),
            "nom": r.get("nom", ""),
            "departement": r.get("departement", ""),
            "role": r.get("role", ""),
            "groupes": groupes,
            "ssh_key": r.get("ssh_key", "") or "",
        })
    return users, os.path.dirname(os.path.abspath(path))


def resolve_ssh_key(value, base_dir):
    if not value:
        return None
    if SSH_KEY_RE.match(value):
        return value
    candidate = value if os.path.isabs(value) else os.path.join(base_dir, value)
    if os.path.isfile(candidate):
        with open(candidate, encoding="utf-8") as f:
            key = f.read().strip()
        if SSH_KEY_RE.match(key):
            return key
        raise OnboardError(f"Le fichier {candidate} ne contient pas une cle publique SSH valide")
    raise OnboardError(f"Cle SSH invalide ou fichier introuvable : {value}")


def validate_user(u, cfg):
    if not u["username"]:
        u["username"] = make_username(u["prenom"], u["nom"]) or ""
    if not USERNAME_RE.match(u["username"]):
        raise OnboardError(f"Nom d'utilisateur invalide : '{u['username']}'")
    if u["departement"] not in cfg["departements"]:
        raise OnboardError(f"Departement inconnu '{u['departement']}' (valeurs : {', '.join(cfg['departements'])})")
    if u["role"] not in cfg["roles"]:
        raise OnboardError(f"Role inconnu '{u['role']}' (valeurs : {', '.join(cfg['roles'])})")


# Sudoers
def render_sudoers(role, commands):
    alias = f"ONBOARD_{role.upper()}_CMDS"
    lines = [
        f"# Genere automatiquement par onboard.py - role '{role}'",
        "# NE PAS MODIFIER A LA MAIN : relancer 'onboard.py init'",
        f"Cmnd_Alias {alias} = " + ", \\\n    ".join(commands),
        f"%{ROLE_PREFIX}{role} ALL=(root) {alias}",
        "",
    ]
    return "\n".join(lines)


def install_sudoers(role, commands):
    target = os.path.join(SUDOERS_DIR, f"{SUDOERS_PREFIX}{role}")
    if not commands:
        if os.path.exists(target):
            run(["rm", "-f", target])
        log.info("Role '%s' : aucun droit sudo", role)
        return
    content = render_sudoers(role, commands)
    if DRY_RUN:
        print(f"  [dry-run] ecriture de {target} :\n" + "\n".join("      " + l for l in content.splitlines()))
        return
    fd, tmp = tempfile.mkstemp(prefix="sudoers_", dir="/tmp")
    with os.fdopen(fd, "w") as f:
        f.write(content)
    try:
        res = subprocess.run(["visudo", "-cf", tmp], text=True, capture_output=True)
        if res.returncode != 0:
            raise OnboardError(f"Syntaxe sudoers invalide pour le role {role} : {res.stdout}{res.stderr}")
        os.chmod(tmp, 0o440)
        os.chown(tmp, 0, 0)
        shutil.move(tmp, target)
        log.info("Sudoers installe : %s", target)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# Commande : init
def cmd_init(cfg, args):
    fs = cfg["quota_fs"]
    q_on = quotas_enabled(fs)
    if not q_on:
        log.warning("Les quotas ne sont PAS actifs sur %s : lancer d'abord scripts/setup_lvm_quota.sh", fs)

    if not group_exists(MANAGED_GROUP):
        run(["groupadd", MANAGED_GROUP])

    run(["mkdir", "-p", cfg["shared_base"]])
    run(["chmod", "755", cfg["shared_base"]])
    for dept, dcfg in cfg["departements"].items():
        if not group_exists(dept):
            run(["groupadd", dept])
        else:
            log.info("Groupe '%s' deja present", dept)

        if q_on and "quota_groupe" in dcfg:
            soft = size_to_kb(dcfg["quota_groupe"]["soft"])
            hard = size_to_kb(dcfg["quota_groupe"]["hard"])
            run(["setquota", "-g", dept, str(soft), str(hard), "0", "0", fs])

        shared = os.path.join(cfg["shared_base"], dept)
        run(["mkdir", "-p", shared])
        run(["chown", f"root:{dept}", shared])
        run(["chmod", "2770", shared])
        run(["setfacl", "-m", f"g:{dept}:rwx", shared])
        run(["setfacl", "-d", "-m", f"g:{dept}:rwx", shared])
        run(["setfacl", "-d", "-m", "o::---", shared])

        for reader in cfg.get("acl_lecture_globale", []):
            if reader != dept:
                if not group_exists(reader) and not DRY_RUN:
                    run(["groupadd", reader])
                run(["setfacl", "-m", f"g:{reader}:rx", shared])
                run(["setfacl", "-d", "-m", f"g:{reader}:rx", shared])

    for role, rcfg in cfg["roles"].items():
        gname = ROLE_PREFIX + role
        if not group_exists(gname):
            run(["groupadd", gname])
        install_sudoers(role, rcfg.get("sudo", []))

    log.info("Initialisation terminee.")


# Creation d'utilisateurs
def save_credentials(path, entries):
    if DRY_RUN or not entries:
        return
    new_file = not os.path.exists(path)
    old_umask = os.umask(0o077)
    try:
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new_file:
                w.writerow(["date", "username", "mot_de_passe_temporaire"])
            for e in entries:
                w.writerow(e)
    finally:
        os.umask(old_umask)
    os.chmod(path, 0o600)
    log.info("Mots de passe temporaires enregistres dans %s (chmod 600)", path)


def install_ssh_key(username, home, key):
    ssh_dir = os.path.join(home, ".ssh")
    auth = os.path.join(ssh_dir, "authorized_keys")
    run(["mkdir", "-p", ssh_dir])
    if DRY_RUN:
        print(f"  [dry-run] ajout de la cle dans {auth}")
    else:
        existing = ""
        if os.path.exists(auth):
            with open(auth, encoding="utf-8") as f:
                existing = f.read()
        if key not in existing:
            with open(auth, "a", encoding="utf-8") as f:
                f.write(key + "\n")
    run(["chown", "-R", f"{username}:{username}", ssh_dir])
    run(["chmod", "700", ssh_dir])
    run(["chmod", "600", auth])


def create_one(u, cfg, base_dir, q_on, creds):
    validate_user(u, cfg)
    username, dept, role = u["username"], u["departement"], u["role"]
    if user_exists(username):
        log.warning("Utilisateur '%s' deja existant : ignore", username)
        return False

    key = resolve_ssh_key(u["ssh_key"], base_dir)  

    needed = [dept, ROLE_PREFIX + role, MANAGED_GROUP] + u["groupes"]
    for g in needed:
        if not group_exists(g) and not DRY_RUN:
            if g in u["groupes"]:
                run(["groupadd", g])
            else:
                raise OnboardError(f"Groupe '{g}' manquant : lancer 'onboard.py init' d'abord")

    home = os.path.join(cfg["home_base"], username)
    groups = ",".join([ROLE_PREFIX + role, MANAGED_GROUP] + u["groupes"])
    comment = f"{u['prenom']} {u['nom']}".strip() or username

    log.info("--- Creation de %s (%s, dept=%s, role=%s)", username, comment, dept, role)
    run(["useradd", "-m", "-d", home, "-s", cfg["default_shell"], "-U",
         "-G", f"{dept},{groups}", "-c", comment, username])
    run(["chmod", "700", home])

    password = generate_password(cfg.get("password_length", 14))
    run(["chpasswd"], input_text=f"{username}:{password}\n", quiet=True)
    if not DRY_RUN:
        log.info("Mot de passe temporaire defini pour %s", username)
    run(["chage", "-d", "0", username])

    if key:
        install_ssh_key(username, home, key)

    if q_on:
        q = cfg["roles"][role]["quota"]
        run(["setquota", "-u", username, str(size_to_kb(q["soft"])), str(size_to_kb(q["hard"])),
             "0", "0", cfg["quota_fs"]])
    else:
        log.warning("Quotas inactifs : aucun quota pose pour %s", username)

    creds.append([datetime.datetime.now().isoformat(timespec="seconds"), username, password])
    if DRY_RUN:
        print(f"  [dry-run] mot de passe temporaire genere pour {username} : {password}")
    return True


def cmd_create(cfg, args):
    users, base_dir = read_users_file(args.file)
    q_on = quotas_enabled(cfg["quota_fs"])
    creds, ok, ko = [], 0, 0
    for u in users:
        try:
            if create_one(u, cfg, base_dir, q_on, creds):
                ok += 1
        except OnboardError as e:
            ko += 1
            log.error("Ligne %s (%s) : %s", u["ligne"], u.get("username") or "?", e)
    save_credentials(cfg["credentials_file"], creds)
    log.info("Bilan : %d cree(s), %d erreur(s), %d ignore(s)", ok, ko, len(users) - ok - ko)
    return 0 if ko == 0 else 1


def cmd_add(cfg, args):
    u = {"ligne": "cli", "username": args.username or "", "prenom": args.prenom or "",
         "nom": args.nom or "", "departement": args.departement, "role": args.role,
         "groupes": [g for g in (args.groupes or "").split(";") if g],
         "ssh_key": args.ssh_key or ""}
    creds = []
    create_one(u, cfg, os.getcwd(), quotas_enabled(cfg["quota_fs"]), creds)
    save_credentials(cfg["credentials_file"], creds)
    if creds and not DRY_RUN:
        print(f"Mot de passe temporaire de {u['username']} : {creds[0][2]}")
    return 0


# Suppression / modification / listing
def is_managed(username):
    try:
        return username in grp.getgrnam(MANAGED_GROUP).gr_mem
    except KeyError:
        return False


def cmd_delete(cfg, args):
    username = args.username
    if not user_exists(username):
        raise OnboardError(f"Utilisateur '{username}' introuvable")
    if not is_managed(username) and not args.force:
        raise OnboardError(f"'{username}' n'a pas ete cree par cet outil (utiliser --force)")
    if pwd.getpwnam(username).pw_uid < 1000:
        raise OnboardError("Refus : compte systeme (UID < 1000)")

    home = pwd.getpwnam(username).pw_dir
    if not args.yes and not DRY_RUN:
        rep = input(f"Supprimer definitivement '{username}' ? [o/N] ")
        if rep.strip().lower() not in ("o", "oui", "y", "yes"):
            print("Annule.")
            return 0

    run(["usermod", "-L", username])
    run(["pkill", "-KILL", "-u", username], check=False)

    if not args.no_archive and os.path.isdir(home):
        run(["mkdir", "-p", cfg["backup_dir"]])
        run(["chmod", "700", cfg["backup_dir"]])
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        archive = os.path.join(cfg["backup_dir"], f"{username}-{stamp}.tar.gz")
        run(["tar", "-czpf", archive, "-C", os.path.dirname(home), os.path.basename(home)])
        log.info("Archive creee : %s", archive)

    if quotas_enabled(cfg["quota_fs"]):
        run(["setquota", "-u", username, "0", "0", "0", "0", cfg["quota_fs"]], check=False)
    run(["userdel", "-r", username], check=False)
    if user_exists(username) and not DRY_RUN:
        raise OnboardError(f"userdel n'a pas supprime {username}")
    log.info("Utilisateur %s supprime.", username)
    return 0


def cmd_modify(cfg, args):
    username = args.username
    if not user_exists(username):
        raise OnboardError(f"Utilisateur '{username}' introuvable")
    current = [g.gr_name for g in grp.getgrall() if username in g.gr_mem]

    if args.role:
        if args.role not in cfg["roles"]:
            raise OnboardError(f"Role inconnu : {args.role}")
        for g in current:
            if g.startswith(ROLE_PREFIX):
                run(["gpasswd", "-d", username, g])
        run(["usermod", "-aG", ROLE_PREFIX + args.role, username])
        if quotas_enabled(cfg["quota_fs"]):
            q = cfg["roles"][args.role]["quota"]
            run(["setquota", "-u", username, str(size_to_kb(q["soft"])),
                 str(size_to_kb(q["hard"])), "0", "0", cfg["quota_fs"]])
        log.info("%s : nouveau role %s", username, args.role)

    if args.departement:
        if args.departement not in cfg["departements"]:
            raise OnboardError(f"Departement inconnu : {args.departement}")
        for g in current:
            if g in cfg["departements"]:
                run(["gpasswd", "-d", username, g])
        run(["usermod", "-aG", args.departement, username])
        log.info("%s : nouveau departement %s", username, args.departement)

    if args.reset_password:
        password = generate_password(cfg.get("password_length", 14))
        run(["chpasswd"], input_text=f"{username}:{password}\n", quiet=True)
        run(["chage", "-d", "0", username])
        save_credentials(cfg["credentials_file"],
                         [[datetime.datetime.now().isoformat(timespec="seconds"), username, password]])
        print(f"Nouveau mot de passe temporaire de {username} : {password}")
    return 0


def cmd_list(cfg, args):
    try:
        members = grp.getgrnam(MANAGED_GROUP).gr_mem
    except KeyError:
        print("Aucun utilisateur gere (groupe 'onboarded' absent).")
        return 0
    print(f"{'UTILISATEUR':<15} {'NOM':<25} {'DEPARTEMENT':<14} {'ROLE':<12} HOME")
    for user in sorted(members):
        try:
            p = pwd.getpwnam(user)
        except KeyError:
            continue
        groups = [g.gr_name for g in grp.getgrall() if user in g.gr_mem]
        dept = ",".join(g for g in groups if g in cfg["departements"]) or "-"
        role = ",".join(g[len(ROLE_PREFIX):] for g in groups if g.startswith(ROLE_PREFIX)) or "-"
        print(f"{user:<15} {p.pw_gecos[:25]:<25} {dept:<14} {role:<12} {p.pw_dir}")
    return 0


def cmd_report(cfg, args):
    if not shutil.which("repquota"):
        raise OnboardError("repquota introuvable (installer le paquet 'quota')")
    print(subprocess.run(["repquota", "-us", cfg["quota_fs"]], text=True, capture_output=True).stdout)
    print(subprocess.run(["repquota", "-gs", cfg["quota_fs"]], text=True, capture_output=True).stdout)
    return 0


# Point d'entree
def build_parser():
    p = argparse.ArgumentParser(prog="onboard.py",
                                description="Onboarding et provisionnement automatise des utilisateurs")
    p.add_argument("-c", "--config", default=DEFAULT_CONFIG, help="fichier de configuration JSON")
    p.add_argument("-n", "--dry-run", action="store_true", help="simulation : n'execute rien")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="creer groupes, partages, ACL, quotas de groupe et sudoers")

    c = sub.add_parser("create", help="creation en masse depuis un CSV ou un JSON")
    c.add_argument("-f", "--file", required=True, help="fichier .csv ou .json")

    a = sub.add_parser("add", help="creer un seul utilisateur")
    a.add_argument("--username")
    a.add_argument("--prenom", required=True)
    a.add_argument("--nom", required=True)
    a.add_argument("--departement", required=True)
    a.add_argument("--role", required=True)
    a.add_argument("--groupes", help="groupes supplementaires separes par ';'")
    a.add_argument("--ssh-key", help="cle publique ou chemin vers un fichier .pub")

    d = sub.add_parser("delete", help="supprimer un utilisateur (archive du /home)")
    d.add_argument("username")
    d.add_argument("-y", "--yes", action="store_true", help="ne pas demander de confirmation")
    d.add_argument("--no-archive", action="store_true", help="ne pas archiver le /home")
    d.add_argument("--force", action="store_true", help="autoriser un compte non cree par l'outil")

    m = sub.add_parser("modify", help="changer role / departement / mot de passe")
    m.add_argument("username")
    m.add_argument("--role")
    m.add_argument("--departement")
    m.add_argument("--reset-password", action="store_true")

    sub.add_parser("list", help="lister les utilisateurs geres")
    sub.add_parser("report", help="rapport des quotas utilisateurs et groupes")
    return p


def main():
    global DRY_RUN
    args = build_parser().parse_args()
    DRY_RUN = args.dry_run
    if os.geteuid() != 0 and not DRY_RUN and args.command not in ("list",):
        print("Ce script doit etre lance en root (sudo).", file=sys.stderr)
        return 1
    try:
        cfg = load_config(args.config)
        setup_logging(cfg.get("log_file", "/var/log/onboarding.log"))
        handlers = {"init": cmd_init, "create": cmd_create, "add": cmd_add, "delete": cmd_delete,
                    "modify": cmd_modify, "list": cmd_list, "report": cmd_report}
        return handlers[args.command](cfg, args) or 0
    except OnboardError as e:
        log.error("%s", e) if log.handlers else print(f"ERREUR : {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
