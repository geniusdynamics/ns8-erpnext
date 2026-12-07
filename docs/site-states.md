# Site states: suspend, stop, start

A Frappe bench serves every site of the instance from shared processes: one
backend (gunicorn), one websocket server, the workers (`queue-short`,
`queue-long`) and one scheduler. There is no process per site, so the module
does **not** stop processes for a single site. A site state changes what
reaches the site and what the scheduler does for it.

| State | Traefik route | What users get | Scheduler | Data |
|---|---|---|---|---|
| `active` | set, with the IP allowlist | the site | as configured | untouched |
| `suspended` | kept (certificate kept) | HTTP 503 page "Site suspended" | `maintenance_mode` and `pause_scheduler` set: the scheduler enqueues nothing for the site | untouched |
| `stopped` | removed (Traefik answers 404; no certificate renewal) | 404; through the module port, HTTP 503 page "Site stopped" | as suspended, plus `enable_scheduler` off (System Settings) | untouched |

- The 503 pages are answered by the frontend nginx of the pod, before any
  request reaches Frappe: a server block per state in `state/nginx-hosts.conf`,
  for the host names of the sites in that state.
- A stopped site gets no new background job: no request reaches it and its
  scheduler is off. Jobs that were already queued for it still run, because
  the workers are shared. The other sites keep running normally.
- The default site (`frontend`) can be suspended or stopped too. While it is
  not active, the host names that no site claims (they normally reach the
  default site) answer 404.
- Before a site leaves `active`, the module remembers its `maintenance_mode`,
  `pause_scheduler` and `enable_scheduler` (`prior` in `state/sites.json`).
  Back to `active`, they are put back exactly as they were.
- While a site is not active, `set-site-maintenance` and `set-site-apps` are
  refused (`site_not_active`): they would change the flags the state holds.
- Running `set-site-state` again with the same state applies every step again:
  a change that failed half way can be retried.

```bash
api-cli run module/erpnext1/set-site-state --data '{"name":"erp2.example.org","state":"suspended"}'
api-cli run module/erpnext1/set-site-state --data '{"name":"erp2.example.org","state":"stopped"}'
api-cli run module/erpnext1/set-site-state --data '{"name":"erp2.example.org","state":"active"}'
```

`list-sites` and `get-site-status` (read-only, no secret) return the `state`
of each site.

## Persistence

The state is in `state/sites.json` (the default site under `"default"`), the
flags in the site configuration and database:

- **restart / update**: the frontend writes its nginx configuration from
  `sites.json` at every start; `update-module.d/15sites` writes it before the
  restart of an update. Sites of earlier releases have no state: they are
  `active`.
- **backup / restore**: `sites.json` is part of the backup. The restore sets
  the routes from it (no route for a stopped site, Let's Encrypt off) and,
  after restoring each database, sets the flags of a suspended or stopped site
  again.
- **clone**: `state/` and the volumes are copied as they are; the routes are set
  from `sites.json`.

## IP allowlist of a site

Each site route can be limited to a list of client addresses (IPv4/IPv6
addresses or CIDR networks). Traefik enforces it with its `ipAllowList`
middleware (the `ip_allowlist` field of the ns8-traefik `set-route` action)
and answers 403 to any other client. Empty means open. The list is validated
and normalized (`10.0.0.5` becomes `10.0.0.5/32`).

```bash
api-cli run module/erpnext1/add-site --data '{"host":"erp2.example.org","admin_password":"...","ip_allowlist":["192.168.1.0/24"]}'
api-cli run module/erpnext1/set-site-route --data '{"name":"erp2.example.org","http2https":true,"lets_encrypt":false,"ip_allowlist":["192.168.1.0/24","2001:db8::/32"]}'
# The default site: http2https and lets_encrypt are the Settings values
api-cli run module/erpnext1/set-site-route --data '{"name":"frontend","http2https":true,"lets_encrypt":true,"ip_allowlist":[]}'
```

Behind another proxy, Traefik takes the client address from
`X-Forwarded-For` according to the trusted proxies of the node
(`set-trusted-proxies` of ns8-traefik). The allowlist only applies to requests
through Traefik: the module port on the node loopback is not filtered.

Manual test from a client outside the list: `curl -k -s -o /dev/null -w
'%{http_code}' https://erp2.example.org/login` prints `403`.
