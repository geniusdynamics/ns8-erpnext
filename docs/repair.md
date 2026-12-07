# Repair: rebuild frontend, backend or all

`rebuild-site` recovers an instance whose sites answer "Internal Server
Error", load without style, or have stuck background jobs. It never removes
data: the sites volume, the databases, the Redis data and the queues stay. The
containers are shared by every site, so recreating them is always
module-wide; the cache clean-up and the migrate run on one site (`name`) or on
every site.

| Target | Module-wide | Per site |
|---|---|---|
| `frontend` | writes the nginx configuration again, recreates the frontend (nginx) container from the image: a fresh copy of the compiled assets | `bench clear-website-cache` |
| `backend` | recreates the backend, websocket, worker and scheduler containers from the image | `bench clear-cache`, `bench clear-website-cache`; with `migrate`, `bench migrate`, then the containers restart again |
| `all` | both, backend first; with `rebuild_image`, builds the ERPNext image again first | as above |

The compiled assets (`sites/assets`) are part of the image: each container gets
its own copy when it is created. Recreating a container is the equivalent of
`bench build` for an image-based bench. `rebuild_image` (target `all` only)
builds the image again from the pins of the last build (`state/image-pins.json`):
the same code, with every asset compiled again by bench. It dumps every site
into `state/pre-update-dumps` first, as a module update does, and migrates the
sites. It takes as long as the first configuration.

The anonymous volumes that the old containers leave behind (copies of the
image assets) are removed. Named volumes are never touched.

The task reports its progress, then checks that every active site answers
`/api/method/ping`: the output lists each site with `online`.

```bash
api-cli run module/erpnext1/rebuild-site --data '{"target":"frontend"}'
api-cli run module/erpnext1/rebuild-site --data '{"target":"backend","name":"erp2.example.org","migrate":true}'
api-cli run module/erpnext1/rebuild-site --data '{"target":"all","rebuild_image":true}'
```

## Which one to use

- Pages without style or scripts, 404 on `/assets/...`, 502 from nginx:
  **frontend**.
- "Internal Server Error" after an app was installed, uninstalled or updated,
  stale data, stuck jobs, websocket errors: **backend**, with **migrate** if
  the error mentions a missing column or table.
- Still broken, or assets missing from the image itself: **all**, then **all**
  with **rebuild the image**.
- To move to newer releases, use **Force rebuild** in the Settings page instead:
  it takes the newest code and records new pins.
