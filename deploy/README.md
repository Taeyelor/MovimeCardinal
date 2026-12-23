# Cardinal deployment

Target: one Linux x86-64 Docker host with Compose v2, authenticated HTTPS admin access
(VPN or SSH tunnel), and outbound access to Telegram and the translation
provider. Start with 4–8 CPU cores, 8 GiB RAM, and 50–80 GiB available for
media, then size from a representative render. Build inputs include the
Python image digest and Python package pins in the repository, Debian trixie
packages, the official Telegram Bot API source revision (including its TDLib
gitlink), and Vazirmatn v33.003 with a pinned SHA-256. Record the resolved
image IDs and export or otherwise retain those artifacts for each release.
The verified amd64 build on 2026-12-20 used FFmpeg `7:7.1.6-0+deb13u1`,
fontconfig `2.15.0-2.3`, libass `1:0.17.3-1+deb13u1`, libx265 `4.1-2`,
and Telegram Bot API 10.5 at commit
`5df614c91dab8662cfbb24a501ec89949fdcfebb` with TDLib commit
`f10611ee1f03f91ddae8185483a1ccfd3d664668`. Debian repository package
versions can change on a later build; record the installed package versions
and retain the tested images for the release rather than assuming a rebuild
will produce identical binaries.

## First installation

1. Create a fresh stack with a unique Compose project name. Copy
   `.env.production.example` to `.env.production` and set mode 600. Use a
   unique release tag for each build and long random secrets; the database
   password must use hex characters because it is also used in a DSN. Provision
   the bot, its two channels, Telegram application credentials and translation
   provider credentials. Use dedicated equivalents for staging. Do not reuse
   the pilot env file. Production Compose does not enable TRX providers.
2. Set the data and TLS directories to absolute paths. Create private
   `media`, `covers`, and `telegram-api` directories under the data directory,
   owned by UID/GID 10001 with mode 700. Give the trusted uploader write access
   to `inbox`, with GID 10001 and search/read permissions for the app, e.g.
   directory mode 2750 and file mode 640. The containers receive that directory
   read-only. Keep the TLS key host-restricted and provide `fullchain.pem` and
   `privkey.pem` for the configured private hostname. Bind to 127.0.0.1 for an
   SSH tunnel or to the host VPN IP. Enforce the same private boundary in the
   host/provider firewall; verify from outside the VPN. If the panel network
   overlaps an existing network, configure both `CARDINAL_PANEL_SUBNET` and
   the exact `CARDINAL_PROXY_IP` inside the new subnet.
   Set `CARDINAL_PRIVATE_PORT` to an unused host port; Compose defaults to 443,
   while the example uses 8443 to coexist with another HTTPS proxy.
3. From the repository root:

   ```sh
   dc() { docker compose --env-file .env.production -f compose.production.yaml -p cardinal-production "$@"; }
   dc config --quiet
   dc build
   dc up -d --wait
   dc ps --all
   dc exec admin cardinal admin-operator operator --permission content --permission publish --permission subscriptions
   dc exec bot cardinal telegram-check
   dc exec bot cardinal trx-sales status
   ```

   On a fresh DB sales must be off. For a pilot import, verify the old DB's
   state before starting the bot and leave sales off. Open the private HTTPS
   hostname and verify login. If startup stops, check `dc logs migrate` and
   fix its underlying problem before retrying. Do not bypass the migration
   gate. The two internal dependencies have no published ports.

### Coolify public HTTPS

For public access, use `compose.coolify.yaml` and route the HTTPS hostname to
the `proxy` service on port 8080 through Coolify's existing edge proxy. Set
`CARDINAL_ADMIN_HOST` to that hostname, set `CARDINAL_PROXY_RELEASE` to the
tag of the built `coolify-proxy` image, and provision the host data directories
as above. The edge proxy must redirect HTTP to HTTPS and manage a trusted TLS
certificate. The panel proxy has no host-published port and only the panel
proxy should receive a public route. Coolify's shared network is a trusted host
boundary; do not connect untrusted containers to it. Verify the generated routes
and certificate, login, CSRF protection and rejection of unauthenticated access.
The Coolify configuration uses dedicated internal DNS aliases to avoid clashes
with other services on the shared network.
When resolving `compose.coolify.yaml` from Git, Compose also requires
`CARDINAL_PRIVATE_BIND_IP=127.0.0.1` and `CARDINAL_TLS_DIR=/etc/cardinal/tls`
because it first interpolates the inherited private service. Those values are
placeholders: the Coolify proxy has no host port or TLS directory mount.

The Coolify application is linked to the `main` branch and uses
`compose.coolify.yaml`. GitHub Actions builds and publishes the four amd64
images to GHCR on every push to `main`, then calls Coolify's deploy webhook
after all image builds succeed. Set these repository secrets before enabling
the workflow:

- `COOLIFY_DEPLOY_URL`: `https://helium.cloudtouch.ir/api/v1/deploy?uuid=<application-uuid>&force=false`
- `COOLIFY_API_TOKEN`: a Coolify API token limited to the deploy ability

The Coolify application must have `CARDINAL_RELEASE=latest` and
`CARDINAL_PROXY_RELEASE=latest`, and the GHCR packages must be publicly
pullable by the server. The workflow also publishes immutable `:<commit-sha>`
tags for rollback; change the two release variables to a previous commit tag
and redeploy to roll back without rebuilding.

`compose.coolify.yaml` sets `CARDINAL_WORKER_EXCLUDE_KINDS=render` on the
in-cluster worker. The server therefore handles intake, translation,
proofreading and publication, while rendering is claimed only by the external
Go worker through `/worker-api/`. Do not remove that setting unless the server
is intentionally expected to encode media.

`compose.production.yaml` remains available for private access using an SSH
tunnel or VPN, with the certificate provisioned on the host.

The source build, particularly the Telegram Bot API compilation, is resource
intensive. On a host below the sizing target, build and retain images on a
suitably sized machine, make them available to the host, and validate the
deployment without interrupting existing services. A successful small test
does not establish production media capacity.

## Operations and health

Use `dc ps`, `dc logs --tail 100 SERVICE`, and
`dc exec worker python -m cardinal.health worker`. Docker health output is
also available in container inspect under `State.Health`. Alert on unhealthy
components, failed and overdue jobs in worker check output, disk pressure, and
backup failures. Job failures are reported separately; they do not alone imply
a dead worker. Compose restarts exited services; for a stuck process, inspect
logs, correct the cause, then restart that service. Never start a second bot
against the same production bot token.

Default signal limits: 90 seconds since a successful poll, 75 seconds without
a lane signal, 3 hours for an active render/media job, 4 minutes for a timed
job, 15 minutes for publication, and 1 hour for a due job waiting in the queue.
Adjust them using the Compose health variables after capturing normal behavior.
The separate database/schema check remains `dc exec bot cardinal bot --check`.
Bot API writes `telegram-api/server.log` under the data directory; protect the
directory and monitor its size alongside Docker logs and working media.

## Backup and restore

1. Choose a maintenance window. Stop external inbox writers and any ad hoc
   CLI work, then `dc stop proxy admin bot worker telegram-api`. Wait for
   the services to exit. Record the UTC recovery point, source PostgreSQL major
   version, image IDs, and pending jobs. Leave PostgreSQL running.
2. In a restricted backup directory, use
   `dc exec -T postgres pg_dump -U cardinal -d cardinal -Fc > cardinal.dump`.
   Archive the matching directory trees `inbox`, `covers`, `media`, and
   `telegram-api`, preserving file modes and numeric owners. Keep the backup
   encrypted off-host and track its checksum and matching release. Keep
   credentials and TLS keys in the separate secret store. Resume the paused
   production stack with `dc up -d --wait` after the snapshot.
3. Restore into an empty, isolated compatible install. Install the matching
   release, mount the restored file trees, and run only
   `dc up -d --wait postgres`. Run
   `dc exec -T postgres pg_restore --exit-on-error --single-transaction -U cardinal -d cardinal < cardinal.dump`.
   Confirm catalog and subscription records, inbox/cover access and referenced
   files. Before starting writers, verify the recovery point and review jobs
   whose external effects may have completed after it.
4. For a staging drill, back up a dedicated staging installation so the
   restored credentials and Bot API state refer only to staging. Stop the
   source staging poller and local Bot API before activating the restored
   pair. Never bring restored production Telegram state online in parallel;
   rehearse real delivery only with staging accounts and channels.

## Cutover, upgrades, and rollback

Stop the pilot bot, worker and admin before importing. First back up their DB
and files. Pending jobs may refer to absolute pilot paths; drain them or
move referenced paths through a reviewed migration before switching to
`/data/inbox` and `/data/media`. Check Telegram channel permissions. Follow
the upstream Bot API move procedure if switching hosts or switching from the
cloud API; do not leave two pollers online. Take a backup before the new
release starts its writers.

For upgrades, build using a new release ID, retain the previous images and
configuration, and stop writers before taking the pre-upgrade snapshot.
Run `dc up -d --wait` with the new release and check the migration plus panel,
polling, queues and test delivery. To roll back with a compatible schema, stop
writers, restore the previous release configuration and image tags, then run
the same startup checks. For an incompatible schema, restore to a separate
empty database and matching file trees using the pre-upgrade snapshot, then
bring up the previous release there. Record any data loss between recovery
point and rollback. Inspect Telegram archive/catalog and delivery messages
for external effects from that interval; use the reconciliation workflow in
the project README before allowing retries.

## Release acceptance

On a clean Linux staging host use the documented steps, dedicated Telegram
credentials and sales off. Ingest a permitted video and subtitle, translate
and render both renditions, review Persian subtitle readability and audio,
then publish to staging. Include a playable rendition larger than 50 MB.
Verify both archive entries, delivery of the selected quality, and removal
of the delivered message after the scheduled delay. Check authenticated panel
access over the selected HTTPS path and rejection without authentication.
Repeat after recreating services with pending work and after restoring the
staging backup. Record release identifiers, recovery point, elapsed times, and
outcomes.
