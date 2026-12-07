# Built-in phpMyAdmin

The module can run phpMyAdmin (official image `docker.io/library/phpmyadmin`,
pinned in `build-images.sh`) for its MariaDB. It is **off by default**,
including on installs updated from earlier releases.

## Design

- `phpmyadmin.service` runs the container in the `erp-next` pod. Apache
  listens on `127.0.0.1:8090` of the pod network, which is not published.
- The frontend nginx of the pod proxies to it the requests whose `Host` is
  `phpmyadmin.localhost` or the phpMyAdmin host name. Disabled, it answers 404;
  stopped, 503.
- Enabled and running, the unit is enabled with `WantedBy=erp-next.service`:
  it starts and stops with the module.
- Settings: `state/phpmyadmin.json` (no secret, saved by the backup).
  Generated files: `state/phpmyadmin/` (0700): the blowfish secret
  (`blowfish.inc.php`, 0600, created once), the hardened
  `config.user.inc.php` and the container environment. The container copies
  the secret into its own file system, readable by Apache only.

## Settings (`configure-phpmyadmin`)

| Field | Meaning |
|---|---|
| `enabled` | phpMyAdmin is set up (route, service). `false` removes the route and the container. |
| `running` | the container runs (start/stop without losing the settings) |
| `access` | `local`: no route. `host`: own Traefik route on `host` (Let's Encrypt optional). `path`: a path (`/phpmyadmin`) of the module host name |
| `ip_allowlist` | client addresses or CIDR networks allowed on the route: Traefik `ipAllowList`, 403 for the others. Empty: open |
| `allow_root` | accept logins of the MariaDB `root` user (default `false`) |
| `readonly_user` / `readonly_password` | MariaDB user `pma_readonly` with `SELECT, SHOW VIEW` on the site databases (`_<hash>`) only |

`get-phpmyadmin` is read-only and returns no secret.

```bash
api-cli run module/erpnext1/configure-phpmyadmin --data '{"enabled":true,"running":true,"access":"local"}'
api-cli run module/erpnext1/configure-phpmyadmin --data '{"enabled":true,"running":true,"access":"host","host":"pma.example.org","lets_encrypt":true,"ip_allowlist":["192.168.1.0/24"]}'
api-cli run module/erpnext1/configure-phpmyadmin --data '{"enabled":true,"running":false}'
api-cli run module/erpnext1/configure-phpmyadmin --data '{"enabled":false}'
```

## Local access (SSH tunnel)

The module port is published on the node loopback only. Read it with
`api-cli run module/erpnext1/get-phpmyadmin` (`local_port`), then:

```bash
ssh -L 8888:127.0.0.1:<local_port> root@<node>
# browse http://phpmyadmin.localhost:8888/
```

Browsers resolve `*.localhost` to the loopback address (RFC 6761). With other
clients, send the header `Host: phpmyadmin.localhost`. In `host` and `path`
modes phpMyAdmin builds its links from the public URL (`PMA_ABSOLUTE_URI`),
with secure cookies: use the public URL there, and the tunnel in `local` mode.

## Authentication and hardening

- Cookie login against MariaDB: no auto-login, no stored password,
  `AllowNoPassword = false`, `AllowArbitraryServer = false`, 30 minute
  sessions, no version check or error reports.
- `root` is refused unless `allow_root`. Its password is in `database.env` on
  the node (0600) and is never passed to phpMyAdmin.
- Prefer `pma_readonly`, or the database user of one site (`db_name` and
  `db_password` of its `site_config.json`), which only reaches that site.
- The password of `pma_readonly` reaches MariaDB through stdin: it is in no
  command line, no log and no file of the module. A restore starts from a new
  MariaDB user table: set the password again after a restore. A clone keeps the
  user.
- The image has no `setup/` directory.
- Prefer `local` access. A public route without an IP allowlist exposes the
  login page to everyone: the UI warns about it.

## Path mode

Traefik matches `Host(<module host>) && PathPrefix(<path>)`, strips the path
and sets the `Host` header to `phpmyadmin.localhost`, which the frontend nginx
sends to phpMyAdmin. `PMA_ABSOLUTE_URI` is `https://<module host><path>/`. The
certificate is the one of the module route. Paths used by ERPNext (`/api`,
`/app`, `/assets`, `/files`...) are refused.
