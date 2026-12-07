#
# Copyright (C) 2026 Genius Dynamics
# SPDX-License-Identifier: GPL-3.0-or-later
#

"""Helpers to reach the Frappe sites of the module from the node.

The sites live in the "sites" volume, which the backend container mounts
on /home/frappe/frappe-bench/sites. A site is a directory of that volume
with a site_config.json file. MariaDB runs in the mariadb-app container,
which has the root password in its environment (database.env).

Every bench command that changes a site takes the lock file
sites/.ns8-sites.lock, as bin/create-site does: two of them never run
at the same time.
"""

import json
import os
import subprocess
import sys
import time

BENCH_SITES = "/home/frappe/frappe-bench/sites"
LOCK_FILE = "sites/.ns8-sites.lock"


class SiteError(Exception):
    pass


def log(*args):
    print(*args, file=sys.stderr, flush=True)


def podman(*args, check=True, capture=True, stdin=None):
    """Run podman; return the CompletedProcess. Output is text."""
    proc = subprocess.run(
        ["podman", *args],
        stdin=stdin,
        stdout=subprocess.PIPE if capture else sys.stderr,
        stderr=subprocess.PIPE if capture else sys.stderr,
        text=True,
    )
    if check and proc.returncode != 0:
        detail = (proc.stderr or "").strip() if capture else ""
        raise SiteError(f"podman {args[0]} {' '.join(args[1:3])} failed ({proc.returncode}) {detail}")
    return proc


def is_running(container):
    proc = podman("container", "inspect", "--format", "{{.State.Running}}", container, check=False)
    return proc.returncode == 0 and proc.stdout.strip() == "true"


def require_running(*containers):
    stopped = [c for c in containers if not is_running(c)]
    if stopped:
        raise SiteError("container(s) not running: " + ", ".join(stopped) + ". Start the module first.")


def mariadb(sql, database=None, check=True):
    """Run SQL as the MariaDB root user; return the tab separated output"""
    cmd = 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" exec mariadb -uroot -N -B "$@"'
    args = ["exec", "-i", "mariadb-app", "sh", "-c", cmd, "sh"]
    if database:
        args.append(database)
    proc = subprocess.run(["podman", *args], input=sql, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if check and proc.returncode != 0:
        raise SiteError("mariadb query failed: " + proc.stderr.strip())
    return proc.stdout if proc.returncode == 0 else None


def list_sites():
    """Names of the sites found in the sites volume, sorted"""
    script = 'cd sites && for d in */; do d="${d%/}"; [ -f "$d/site_config.json" ] && printf "%s\\n" "$d"; done; true'
    proc = podman("exec", "backend", "sh", "-c", script)
    return sorted(s for s in proc.stdout.split("\n") if s and not s.startswith("."))


def site_config(site):
    proc = podman("exec", "backend", "cat", f"sites/{site}/site_config.json")
    return json.loads(proc.stdout)


# Runs a frappe command in-process, as bench does (python -m
# frappe.utils.bench_helper frappe ...), with the secret flags appended to
# sys.argv from the container environment: a secret never appears on a
# command line, neither of podman nor of a process in the container.
FRAPPE_CLI = """
import os, sys
os.chdir("/home/frappe/frappe-bench/sites")
args = sys.argv[1:]
for spec in os.environ.get("NS8_SECRET_FLAGS", "").split():
    flag, var = spec.split("=", 1)
    args.append(flag + "=" + os.environ[var])
sys.argv = ["frappe.utils.bench_helper", "frappe"] + args
from frappe.utils.bench_helper import main
main()
"""


def bench(*args, env_files=(), secret_flags=(), check=True, locked=False, root_password=False):
    """Run a bench (frappe) command in the backend container. Output goes
    to the journal.

    locked: hold LOCK_FILE while the command runs.
    secret_flags: (flag, VAR) pairs: the command gets flag=<value of VAR>,
    read from env_files inside the container.
    root_password: shorthand for --db-root-password from database.env."""
    env_files = list(env_files)
    secret_flags = list(secret_flags)
    if root_password:
        env_files.append("database.env")
        secret_flags.append(("--db-root-password", "MARIADB_ROOT_PASSWORD"))
    cmd = ["exec"]
    for env_file in env_files:
        cmd += ["--env-file", env_file]
    if secret_flags:
        cmd += ["--env", "NS8_SECRET_FLAGS=" + " ".join(f"{flag}={var}" for flag, var in secret_flags)]
        argv = ["/home/frappe/frappe-bench/env/bin/python", "-c", FRAPPE_CLI, *args]
    else:
        argv = ["bench", *args]
    if locked:
        argv = ["sh", "-c", f'if command -v flock >/dev/null 2>&1; then exec flock {LOCK_FILE} "$@"; fi; exec "$@"',
                "sh", *argv]
    cmd += ["backend", *argv]
    log("bench", " ".join(args))
    proc = podman(*cmd, check=False, capture=False)
    if check and proc.returncode != 0:
        raise SiteError(f"bench {' '.join(args[:4])} failed with exit code {proc.returncode}")
    return proc.returncode


def frappe_python(script, site, *args, check=True):
    """Run a Python script with frappe initialised and connected to site, in
    the backend container. Return its stdout (the script prints JSON)."""
    wrapper = (
        "import os, sys\n"
        "os.chdir('/home/frappe/frappe-bench/sites')\n"
        "import frappe\n"
        "frappe.init(site=sys.argv[1])\n"
        "frappe.connect()\n"
        "try:\n"
        "    exec(compile(sys.argv[2], 'ns8', 'exec'), {'frappe': frappe, 'args': sys.argv[3:]})\n"
        "finally:\n"
        "    frappe.destroy()\n"
    )
    proc = podman("exec", "backend", "/home/frappe/frappe-bench/env/bin/python", "-c", wrapper, site, script, *args,
                  check=check)
    return proc.stdout


def wait_ready(timeout=1200):
    """Wait until backend runs, MariaDB answers and the configurator wrote
    the database host into common_site_config.json"""
    deadline = time.time() + timeout
    while True:
        problem = None
        if not is_running("backend") or not is_running("mariadb-app"):
            problem = "containers are starting"
        elif mariadb("SELECT 1", check=False) is None:
            problem = "MariaDB does not answer yet"
        elif podman("exec", "backend", "grep", "-q", "db_host", "sites/common_site_config.json", check=False).returncode != 0:
            problem = "common_site_config.json is not ready yet"
        if problem is None:
            return
        if time.time() > deadline:
            raise SiteError(f"services not ready after {timeout} seconds: {problem}")
        log(f"Waiting: {problem}")
        time.sleep(10)


#
# Sites of the module, in state/ (non secret, saved by the backup):
#
# - the default site "frontend" answers on the module host (TRAEFIK_HOST)
#   and on every name no other site claims. Its route is the module route.
# - each added site is named after its host, as Frappe Cloud and pilot do,
#   and has its own Traefik route. sites.json keeps its route options:
#   {"sites": {"erp2.example.org": {"http2https": true, "lets_encrypt": false}}}
#
# The frontend nginx picks the site from the Host header through the map of
# nginx-sites.conf (see write_nginx_map).
#

import re  # noqa: E402

DEFAULT_SITE = "frontend"
SITES_FILE = "sites.json"
NGINX_MAP_FILE = "nginx-sites.conf"
HOST_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]$")


def _read_sites_file():
    try:
        with open(SITES_FILE) as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    return data if isinstance(data, dict) else {}


def load_sites():
    """Added sites: {name: {"http2https": bool, "lets_encrypt": bool,
    "ip_allowlist": [...], "state": ..., "prior": {...}}}"""
    sites = _read_sites_file().get("sites")
    if not isinstance(sites, dict):
        return {}
    return {name: opts for name, opts in sites.items() if HOST_RE.match(name) and isinstance(opts, dict)}


def load_default_options():
    """State, prior flags and IP allowlist of the default site. Its route
    options (host, http2https, lets_encrypt) are in the environment."""
    opts = _read_sites_file().get("default")
    return dict(opts) if isinstance(opts, dict) else {}


def save_sites(sites, default=None):
    """Write sites.json; the options of the default site stay unless given"""
    data = _read_sites_file()
    data["sites"] = sites
    if default is not None:
        data["default"] = default
    tmp = SITES_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(tmp, SITES_FILE)


#
# State of a site (sites.json, saved by the backup and copied by a clone):
#
# - active: the site is published as usual.
# - suspended: the site stays configured, its Traefik route stays (with its
#   certificate), but the frontend nginx answers every request for its host
#   with a 503 "suspended" page. maintenance_mode and pause_scheduler are
#   set, so the scheduler enqueues no job for it. Data is untouched.
# - stopped: as suspended, plus the Traefik route is removed (Traefik
#   answers 404 for the host, no certificate renewal) and the scheduler is
#   disabled (System Settings). The bench processes are shared by every
#   site: the backend, the workers and the scheduler keep running for the
#   other sites. A stopped site gets no new job (no request reaches it, its
#   scheduler is off); jobs already queued for it still run.
#
# "prior" keeps maintenance_mode, pause_scheduler and enable_scheduler as
# they were while the site was active: going back to active restores them.
#

STATES = ("active", "suspended", "stopped")


def env_bool(name, default):
    return os.environ.get(name, default).lower() == "true"


def site_options(name):
    """Every option of a site, defaults filled in"""
    if name == DEFAULT_SITE:
        opts = load_default_options()
        opts["host"] = os.environ.get("TRAEFIK_HOST", "")
        opts["http2https"] = env_bool("TRAEFIK_HTTP2HTTPS", "True")
        opts["lets_encrypt"] = env_bool("TRAEFIK_LETS_ENCRYPT", "False")
    else:
        opts = dict(load_sites().get(name, {}))
        opts["host"] = name
        opts["http2https"] = bool(opts.get("http2https", True))
        opts["lets_encrypt"] = bool(opts.get("lets_encrypt", False))
    allow = opts.get("ip_allowlist")
    opts["ip_allowlist"] = [str(a) for a in allow] if isinstance(allow, list) else []
    if opts.get("state") not in STATES:
        opts["state"] = "active"
    if not isinstance(opts.get("prior"), dict):
        opts["prior"] = {}
    return opts


def update_site_options(name, **changes):
    """Store state, prior and ip_allowlist of a site (route options of the
    added sites too)"""
    if name == DEFAULT_SITE:
        opts = load_default_options()
        opts.update({k: v for k, v in changes.items() if k in ("state", "prior", "ip_allowlist")})
        save_sites(load_sites(), default=opts)
    else:
        sites = load_sites()
        sites.setdefault(name, {}).update(changes)
        save_sites(sites)


def normalize_allowlist(values):
    """Validate a list of IP addresses or CIDR networks; return them in
    CIDR form, without duplicates. Raise ValueError(value) on a bad entry."""
    import ipaddress

    if not isinstance(values, list) or len(values) > 64:
        raise ValueError(str(values)[:64])
    out = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(str(value))
        try:
            net = str(ipaddress.ip_network(value.strip(), strict=False))
        except ValueError:
            raise ValueError(value)
        if net not in out:
            out.append(net)
    return out


# The frontend nginx answers these requests itself, in server blocks of
# nginx-hosts.conf. That file is loaded after the frappe server of the image
# (conf.d/frappe.conf), so the frappe server stays the default one; a block
# wins only for the exact host names it lists.
NGINX_HOSTS_FILE = "nginx-hosts.conf"
# The default site is not active: names no site claims go to a site that
# does not exist (Frappe answers 404) instead of the default site
UNAVAILABLE_SITE = "ns8-unavailable"

UNAVAILABLE_PAGE = (
    "<!DOCTYPE html><html><head><meta charset=\"utf-8\"><title>{title}</title>"
    "<style>body{{font-family:sans-serif;margin:4em auto;max-width:36em;color:#333}}</style></head>"
    "<body><h1>{title}</h1><p>{text}</p></body></html>"
)
PAGES = {
    "suspended": ("Site suspended", "This site is suspended. Contact the administrator of the server."),
    "stopped": ("Site stopped", "This site is stopped. Contact the administrator of the server."),
}


def _unavailable_block(hosts, state):
    title, text = PAGES[state]
    page = UNAVAILABLE_PAGE.format(title=title, text=text)
    return [
        "server {",
        "    listen 8080;",
        "    server_name " + " ".join(sorted(hosts)) + ";",
        "    location / {",
        "        default_type text/html;",
        "        add_header Retry-After 3600 always;",
        "        add_header Cache-Control no-store always;",
        "        add_header X-NS8-Site-State " + state + " always;",
        "        return 503 '" + page + "';",
        "    }",
        "}",
    ]


def _write_if_changed(path, content):
    """Written in place: the frontend container bind-mounts the file"""
    try:
        with open(path) as f:
            if f.read() == content:
                return False
    except FileNotFoundError:
        pass
    with open(path, "w") as f:
        f.write(content)
    os.chmod(path, 0o644)  # read by nginx in the container
    return True


def write_nginx_map(sites=None):
    """Write nginx-sites.conf (Host header -> site; any other name is the
    default site, as before multi-site support) and nginx-hosts.conf (the
    sites that are not active, phpMyAdmin). Return True if one changed."""
    if sites is None:
        sites = load_sites()
    default_active = site_options(DEFAULT_SITE)["state"] == "active"
    lines = [
        "# Generated from sites.json by the erpnext module: do not edit",
        "map_hash_bucket_size 256;",
        "map $host $erp_site {",
        f"    default {DEFAULT_SITE if default_active else UNAVAILABLE_SITE};",
    ]
    lines += [f"    {name} {name};" for name in sorted(sites)]
    lines.append("}")
    changed = _write_if_changed(NGINX_MAP_FILE, "\n".join(lines) + "\n")

    by_state = {"suspended": set(), "stopped": set()}
    for name in [DEFAULT_SITE] + sorted(sites):
        opts = site_options(name)
        if opts["state"] in by_state and opts["host"]:
            by_state[opts["state"]].add(opts["host"].lower())
    hosts = [
        "# Generated by the erpnext module: do not edit",
        "# Room for long host names in the server blocks below",
        "server_names_hash_bucket_size 256;",
    ]
    for state in ("suspended", "stopped"):
        if by_state[state]:
            hosts += _unavailable_block(by_state[state], state)
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import erpnext_pma

    hosts += erpnext_pma.nginx_block()
    changed = _write_if_changed(NGINX_HOSTS_FILE, "\n".join(hosts) + "\n") or changed
    return changed


def route_instance(name):
    """Traefik route name of a site. ns8-traefik removes the routes named
    after the module when the module is removed."""
    if name == DEFAULT_SITE:
        return os.environ["MODULE_ID"]
    return f"{os.environ['MODULE_ID']}-{name}"


def set_site_route(name, http2https, lets_encrypt, ip_allowlist=None, host=None):
    import agent
    import agent.tasks

    traefik = agent.resolve_agent_id("traefik@node")
    if traefik is None:
        raise SiteError("cannot find the Traefik instance of the node")
    if ip_allowlist is None:
        ip_allowlist = site_options(name)["ip_allowlist"]
    if host is None:
        host = os.environ.get("TRAEFIK_HOST", "") if name == DEFAULT_SITE else name
    # No lets_encrypt_check: the certificate request runs in the background,
    # and a name whose DNS is not ready only leaves that site without a valid
    # certificate. The other sites keep theirs. set-route merges the request
    # into the existing route: ip_allowlist is always given, so an empty
    # list removes the middleware.
    response = agent.tasks.run(
        agent_id=traefik,
        action="set-route",
        data={
            "instance": route_instance(name),
            "url": "http://127.0.0.1:" + os.environ["TCP_PORT"],
            "host": host,
            "http2https": http2https,
            "lets_encrypt": lets_encrypt,
            "lets_encrypt_cleanup": True,
            "ip_allowlist": list(ip_allowlist),
        },
    )
    if response["exit_code"] != 0:
        raise SiteError(f"set-route of {name} failed: {response.get('error', '')}")


def delete_site_route(name):
    """Remove the route; the certificate stays in Traefik for a later start"""
    import agent
    import agent.tasks

    traefik = agent.resolve_agent_id("traefik@node")
    if traefik is None:
        return
    agent.tasks.run(agent_id=traefik, action="delete-route", data={"instance": route_instance(name)})


def apply_site_route(name, lets_encrypt=None):
    """Set the route of a site from its options, or remove it if the site
    is stopped. lets_encrypt overrides the saved option (restore, clone)."""
    opts = site_options(name)
    if not opts["host"]:
        return
    if opts["state"] == "stopped":
        delete_site_route(name)
        return
    le = opts["lets_encrypt"] if lets_encrypt is None else lets_encrypt
    set_site_route(name, opts["http2https"], le, opts["ip_allowlist"], host=opts["host"])


def installed_apps(site):
    """Apps installed on the site, in install order; None if the database
    does not answer"""
    try:
        db_name = site_config(site).get("db_name")
    except (SiteError, ValueError):
        return None
    if not db_name:
        return None
    out = mariadb("SELECT app_name FROM `tabInstalled Application` ORDER BY idx", db_name, check=False)
    if out is None:
        return None
    return [line.strip() for line in out.splitlines() if line.strip()]


def image_apps():
    """Apps built into the image (erpnext-modules.env), frappe excluded"""
    import base64

    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import agent
    from erpnext_apps import app_name

    try:
        saved = agent.read_envfile("erpnext-modules.env")
        apps = json.loads(base64.b64decode(saved.get("APPS_JSON", "")) or b"[]")
    except (OSError, ValueError):
        return []
    return [app_name(a) for a in apps if isinstance(a, dict)]


def restart_frontend():
    """Apply nginx-sites.conf and nginx-hosts.conf: reload nginx, or
    restart the frontend if the reload fails"""
    import agent

    if is_running("frontend"):
        proc = podman("exec", "frontend", "nginx", "-s", "reload", check=False)
        if proc.returncode == 0:
            return
        log(agent.SD_WARNING + "nginx reload failed, restarting the frontend: " + (proc.stderr or "").strip())
    agent.run_helper("systemctl", "--user", "try-restart", "frontend.service").check_returncode()


def certificate_state(host, timeout=3):
    """State of the certificate Traefik presents for host: "valid" when a
    public CA signed it for that name, "not_valid" otherwise (self-signed
    default certificate, Let's Encrypt pending or failed), "unknown" if
    Traefik does not answer"""
    import socket
    import ssl

    context = ssl.create_default_context()
    try:
        with socket.create_connection(("127.0.0.1", 443), timeout=timeout) as sock:
            with context.wrap_socket(sock, server_hostname=host):
                return "valid"
    except ssl.SSLCertVerificationError:
        return "not_valid"
    except (OSError, ssl.SSLError):
        return "unknown"


def site_answers(host, timeout=5):
    """Health check, as pilot does: /api/method/ping of the site, through
    the frontend nginx of the pod with the Host header of the site"""
    import http.client

    port = os.environ.get("TCP_PORT")
    if not port:
        return False
    try:
        conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=timeout)
        conn.request("GET", "/api/method/ping", headers={"Host": host})
        resp = conn.getresponse()
        body = resp.read(1024)
        conn.close()
        return resp.status == 200 and b"pong" in body
    except (OSError, http.client.HTTPException, ValueError):
        return False


def describe_sites(check_certificates=False):
    """Every site with its route options, state and installed apps (no
    secrets)"""
    running = is_running("backend") and is_running("mariadb-app")
    existing = list_sites() if running else []
    rows = []
    for name in [DEFAULT_SITE] + sorted(load_sites()):
        opts = site_options(name)
        rows.append({
            "name": name,
            "host": opts["host"],
            "default": name == DEFAULT_SITE,
            "http2https": opts["http2https"],
            "lets_encrypt": opts["lets_encrypt"],
            "ip_allowlist": opts["ip_allowlist"],
            "state": opts["state"],
        })
    for row in rows:
        row["exists"] = row["name"] in existing
        apps = installed_apps(row["name"]) if row["exists"] else None
        row["apps"] = [a for a in (apps or []) if a != "frappe"]
        row["maintenance"] = maintenance_state(row["name"])["maintenance"] if row["exists"] else False
        if check_certificates and row["host"]:
            row["certificate"] = certificate_state(row["host"])
            row["online"] = row["exists"] and site_answers(row["host"])
    return rows


def scheduler_enabled(site):
    """enable_scheduler of System Settings; None if the database does not
    answer"""
    try:
        db_name = site_config(site).get("db_name")
    except (SiteError, ValueError):
        return None
    if not db_name:
        return None
    out = mariadb("SELECT value FROM tabSingles WHERE doctype='System Settings' AND field='enable_scheduler'",
                  db_name, check=False)
    if out is None:
        return None
    return out.strip() == "1"


def apply_site_flags(name, opts=None):
    """Set maintenance_mode, pause_scheduler and enable_scheduler of a site
    as its state wants them. Safe to run again."""
    if opts is None:
        opts = site_options(name)
    state, prior = opts["state"], opts["prior"]
    if state == "active":
        if not prior:
            return  # nothing to put back
        maintenance = bool(prior.get("maintenance", False))
        paused = bool(prior.get("scheduler_paused", False))
        enabled = prior.get("scheduler_enabled")
    elif state == "suspended":
        maintenance, paused, enabled = True, True, prior.get("scheduler_enabled")
    else:
        maintenance, paused, enabled = True, True, False
    current = scheduler_enabled(name)
    # Maintenance mode goes on first and off last: nothing runs in between
    if maintenance:
        bench("--site", name, "set-maintenance-mode", "on", locked=True)
    bench("--site", name, "set-config", "--parse", "pause_scheduler", "1" if paused else "0", locked=True)
    if enabled is True and current is False:
        bench("--site", name, "enable-scheduler", locked=True)
    elif enabled is False and current is not False:
        bench("--site", name, "disable-scheduler", locked=True)
    if not maintenance:
        bench("--site", name, "set-maintenance-mode", "off", locked=True)


def set_site_state(name, state, progress=None):
    """Move a site to state (active, suspended or stopped). Every step is
    applied again even if the site is already in that state, so a failed
    change can be retried."""
    opts = site_options(name)
    if opts["state"] == "active" and state != "active":
        # Remember the flags of the active site, to put them back later
        flags = maintenance_state(name)
        opts["prior"] = {
            "maintenance": flags["maintenance"],
            "scheduler_paused": flags["scheduler_paused"],
            "scheduler_enabled": scheduler_enabled(name),
        }
    elif opts["state"] == "suspended" and state == "stopped" and "scheduler_enabled" not in opts["prior"]:
        opts["prior"]["scheduler_enabled"] = scheduler_enabled(name)
    opts["state"] = state
    if state != "active":
        # Block the traffic first, then pause the site
        update_site_options(name, state=state, prior=opts["prior"])
        write_nginx_map()
        restart_frontend()
        if progress:
            progress(30)
        apply_site_flags(name, opts)
        if progress:
            progress(70)
        apply_site_route(name)
    else:
        # Publish the route and put the flags back, then let the traffic in
        apply_site_flags(name, opts)
        if progress:
            progress(40)
        update_site_options(name, state=state, prior=opts["prior"])
        apply_site_route(name)
        if progress:
            progress(70)
        write_nginx_map()
        restart_frontend()
        update_site_options(name, prior={})


def maintenance_state(site):
    """maintenance_mode and pause_scheduler of the site configuration"""
    try:
        conf = site_config(site)
    except (SiteError, ValueError):
        return {"maintenance": False, "scheduler_paused": False}
    return {"maintenance": bool(conf.get("maintenance_mode")), "scheduler_paused": bool(conf.get("pause_scheduler"))}


# Queue, failed jobs and scheduler of one site, read through frappe and RQ.
# Returns no job arguments or errors: only counts, method names and times.
SITE_STATUS = r"""
import json
site = frappe.local.site
out = {"site": site}
from frappe.utils import scheduler
out["scheduler_enabled"] = not scheduler.is_scheduler_disabled()
try:
    out["scheduler_inactive"] = bool(scheduler.is_scheduler_inactive())
except Exception:
    pass
try:
    from rq import Worker
    from rq.registry import FailedJobRegistry, StartedJobRegistry
    from frappe.utils.background_jobs import get_queues, get_redis_conn
    queues, running, failed, recent = {}, 0, 0, []
    for q in get_queues():
        mine = lambda job: job is not None and (job.kwargs or {}).get("site") == site
        queues[q.name.rsplit(":", 1)[-1]] = sum(1 for job in q.get_jobs() if mine(job))
        running += sum(1 for jid in StartedJobRegistry(queue=q).get_job_ids() if mine(q.fetch_job(jid)))
        for jid in FailedJobRegistry(queue=q).get_job_ids():
            job = q.fetch_job(jid)
            if mine(job):
                failed += 1
                recent.append({"method": str((job.kwargs or {}).get("method") or job.func_name)[:200],
                               "ended_at": job.ended_at.isoformat() if job.ended_at else ""})
    recent.sort(key=lambda j: j["ended_at"], reverse=True)
    out.update({"queued": queues, "running": running, "failed": failed, "recent_failures": recent[:10],
                "workers": Worker.count(connection=get_redis_conn())})
except Exception as ex:
    out["queue_error"] = type(ex).__name__
print("NS8-STATUS " + json.dumps(out))
"""


def site_status(site):
    out = frappe_python(SITE_STATUS, site)
    for line in reversed(out.splitlines()):
        if line.startswith("NS8-STATUS "):
            status = json.loads(line[len("NS8-STATUS "):])
            status.update(maintenance_state(site))
            status["state"] = site_options(site)["state"]
            return status
    raise SiteError(f"no status for site {site}")


#
# Removed sites: bench drop-site moves them to sites/.archived_sites/<site>,
# or <site>1, <site>2... when the name is taken, with the backup taken
# before the drop under private/backups.
#

ARCHIVE_DIR = "sites/.archived_sites"
ARCHIVE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{2,252}$")


def list_archived_sites():
    script = (
        f'cd {ARCHIVE_DIR} 2>/dev/null || exit 0; for d in */; do d="${{d%/}}"; [ -d "$d" ] || continue; '
        'printf "%s\\t%s\\t%s\\n" "$d" "$(stat -c %Y "$d")" "$(du -sb "$d" | cut -f1)"; done'
    )
    out = podman("exec", "backend", "sh", "-c", script).stdout
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and ARCHIVE_NAME_RE.match(parts[0]):
            rows.append({
                "name": parts[0],
                "site": archived_site_name(parts[0]),
                "archived_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(int(parts[1]))),
                "size": int(parts[2]),
            })
    return sorted(rows, key=lambda r: r["archived_at"], reverse=True)


def archived_site_name(name):
    """The site name of an archive: drop the counter that drop-site adds"""
    m = re.match(r"^(.*\.[a-z][a-z-]*[a-z])\d*$", name)
    return m.group(1) if m else name
