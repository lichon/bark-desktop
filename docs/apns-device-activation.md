# APNs device activation (`apns-device`)

The desktop registers with Apple Push Notification service without an Apple ID.
It needs a device certificate signed by Apple's `apsd` — which only runs on
macOS — so the signing half is delegated to the `apns-device` Edge Function from
the companion [`bark-supabase`](https://github.com/lichon/bark-supabase)
project. The private key never leaves this machine.

## What the desktop does

```
 this machine                                bark-supabase
 ────────────────────────────────────────    ─────────────────────────────────────
 key + CSR + activation-info (local)
   │
   ├── POST activation_info ─────────────▶  apns-device function
   │                                        └─ GitHub Actions, macos-15 runner
   │                                            apsd signs the plist
   ├── GET /<run_id> ────────────────────▶
   │   ◀── 200 signature + chain ──────────
   │
   └──▶ albert.apple.com (ActivationInfoXML + FairPlaySignature/Chain)
           └──▶ DeviceCertificate ──▶ identity.bin
```

1. `bark_pc/push/identity.py` generates a UDID once (UUIDv4) and reuses it.
2. `bark_pc/push/apns_device.py` builds a fresh RSA-1024 key, a CSR for it, and
   the activation-info plist (`ActivationState: Unactivated`,
   `ProductType: VirtualMac2,1`, macOS `15.8.2` / `24H232` — the identity of the
   `macos-15` runner whose `apsd` will sign it).
3. The plist is base64-encoded and posted to `apns-device`; the returned run id
   is polled until the signature and chain are ready.
4. The signed plist is submitted to `albert.apple.com`; Apple's activation
   record carries the `DeviceCertificate`, which is stored with the private key.

Activation runs on first launch, on *Settings → Maintenance → Re-activate*, and
whenever the stored identity cannot be used. It is throttled to one attempt per
60 s.

## Configuring the endpoint

Both values live in *Settings → Maintenance → APNs device* and are stored in
`settings.json` (`apns_device_url`, `apns_device_key`):

| Field | Value |
|---|---|
| URL | `https://<project-ref>.supabase.co/functions/v1/apns-device` |
| Key | the project's Supabase auth key — the legacy anon JWT or the publishable key |

The function is deployed with Supabase's default JWT verification, so the key is
the project's standard Supabase auth key — the same one used for the Realtime
room. There is no function-specific or static token: the API gateway verifies
the bearer JWT before the function runs.

This client always sends the key as `Authorization: Bearer <key>`. A publishable
key (`sb_publishable_…`) is not a JWT and is normally sent on the `apikey`
header, but the platform's `verify_jwt` check accepts it on either header, so
both key formats work here.

URL and key must be set together or not at all; with either one missing,
activation fails fast with *"APNs device signing is not configured"*. `http://`
is accepted as well as `https://`, so a local `supabase functions serve` works
too.

## API contract

Every response is the Bark envelope:

```json
{ "code": 202, "message": "workflow dispatched", "data": { }, "timestamp": 1762732800 }
```

Both calls require `Authorization: Bearer <anon key>` and
`content-type: application/json`. A missing or invalid key is rejected by the
Supabase API gateway with `401` before the function is reached; that response is
the gateway's, not the Bark envelope.

### `POST /functions/v1/apns-device` — start a run

| Body | Mode | The runner… |
|---|---|---|
| `{ "activation_info": "<base64 plist>" }` | `sign` (default) | only signs the supplied plist; no Apple service is contacted |
| `{ "mode": "activate", "udid": "<udid>" }` | `activate` | builds the plist *and* its key, signs it, calls Albert, returns the private key |

The desktop sends no `mode`, so it always uses `sign` and keeps custody of its
key.

`202` → the dispatched run:

```json
{ "code": 202, "message": "workflow dispatched", "data": {
    "id": 1234567890, "status": "queued", "conclusion": null,
    "run_url": "https://github.com/<owner>/<repo>/actions/runs/1234567890",
    "mode": "sign" }, "timestamp": 1762732800 }
```

| Status | Meaning |
|---|---|
| `400` | missing/invalid body: `activation_info` is not standard base64, over 32 KiB of plist, or `mode` is not `sign`/`activate`; `udid` must be 8–64 alphanumeric/hyphen characters |
| `401` | missing or invalid Supabase JWT (gateway rejection) |
| `413` | `activation_info` exceeds 32 KiB decoded |
| `502` | GitHub API refused the dispatch (bad `GITHUB_TOKEN`, repository or ref) |
| `503` | the function is missing a required secret; the message names it |
| `504` | the dispatch was accepted but no run appeared within ten 1 s polls |

### `GET /functions/v1/apns-device/<run_id>` — poll a run

`202` carries the run summary (`"message": "workflow running"`) until the run
completes. `200` carries the summary merged with the workflow artifact:

```json
{ "code": 200, "message": "success", "data": {
    "id": 1234567890, "status": "completed", "conclusion": "success",
    "run_url": "https://github.com/<owner>/<repo>/actions/runs/1234567890",
    "mode": "sign",
    "signature": "<base64 apsd signature>",
    "certificate_chain": "<base64 DER chain>",
    "private_key": null,
    "albert_status": null,
    "albert_response": null,
    "error": null }, "timestamp": 1762732800 }
```

Both modes return the same shape; fields the mode does not produce are `null`.
A failed run still returns its artifact when one exists: the envelope stays
`200`, its `message` is the artifact's `error` (or `workflow <conclusion>`), and
`conclusion` is not `success`. An expired artifact answers `410`.

| Status | Meaning |
|---|---|
| `401` | missing or invalid Supabase JWT (gateway rejection) |
| `404` | unknown run id, or GitHub no longer knows it |
| `502` | GitHub API or artifact download failed, or the artifact is not a readable zip / `device-info.json` |
| `410` | the artifact has expired (the workflow keeps it for one day) |

## Deploying the service

Deployment is entirely in the `bark-supabase` repository; this client only needs
the URL and the project's auth key.

```bash
supabase functions deploy apns-device
supabase secrets set \
  GITHUB_TOKEN=<pat with actions:write + actions:read> \
  GITHUB_REPOSITORY=<owner/repo>
```

JWT verification stays on (the deploy default), so callers authenticate with the
project's anon key through the gateway. Do not deploy with `--no-verify-jwt`:
the function would then accept unauthenticated callers and could spend runner
minutes for anyone who knows its URL.

Optional: `GITHUB_WORKFLOW` (default `apns-device.yml`), `GITHUB_REF` (default
`main`), `APNS_DEVICE_ARTIFACT` (default `apns-device-info`), `GITHUB_API_URL`
(default `https://api.github.com`).

The workflow is pinned to `macos-15` because the `apsd` signer is arch- and
OS-version-specific; a run takes minutes, which is why the API is two calls.

## Timeouts on the desktop side

| Step | Limit |
|---|---|
| Poll interval | 2 s (`DEFAULT_POLL_INTERVAL_S`) |
| Wait for the signature | 600 s per HTTP call and overall (`DEFAULT_SIGN_TIMEOUT_S`) |
| Albert submission | 60 s (`DEFAULT_ALBERT_TIMEOUT_S`) |

## Troubleshooting

| Symptom in the log / UI | Cause | What to do |
|---|---|---|
| `APNs device signing is not configured` | URL or key missing | Set both in *Settings → Maintenance → APNs device* |
| `apns-device signing failed: <gateway message>` (e.g. `Invalid JWT`, `missing sub claim`) | the service key is not a valid Supabase key for this project, or the project rotated its keys | Paste the project's current anon or publishable key |
| `apns-device signing failed: github api <n>: <message>` | the deployment's `GITHUB_TOKEN`, `GITHUB_REPOSITORY` or `GITHUB_REF` is wrong, or the token lacks `actions: write`/`actions: read` | Fix the function secrets |
| `apns-device signing failed: <variable> is required but was not provided` | the function is deployed without that secret | `supabase secrets set` it |
| `apns-device did not return a workflow run id` | a `2xx` without `data.id` | Check the function deployment/version |
| `timed out waiting for the apns-device signature` | runner queue longer than 10 min | Retry; check the `run_url` in the log |
| `apns-device returned no signature` | the run failed before writing its artifact, or completed without one | Open `run_url` and the run's step summary |
| `apns-device signing failed: <error>` | the artifact reports a failure | Retry; if it repeats, read `run_url` |
| `Albert returned HTTP <n>` | Apple's activation service refused the request | Retry after a minute |
| empty `<Protocol>` from Albert | Apple returned an activation record without a certificate | Retry after a minute |
| `activation: rejected after …` | Apple refused the identity | *Settings → Maintenance → Re-activate* |

Set the log level to `debug` in *Settings → Maintenance → Log level* to record
each outbound request/response (tokens, certificates and bodies are redacted).

## Security notes

* The service key is the project's Supabase anon key. Supabase clients ship it
  by design, but here it lets the holder dispatch workflow runs in the
  deployment's repository, so it is only as private as the project's auth key
  — that is the trade-off for using the default JWT verification.
* `sign` mode never sees the private key. `activate` mode writes the private key
  and Albert's response into a workflow artifact — on a public repository that
  artifact is public, so leave `activate` disabled unless you need it.
* The activation-info contains no account data: it is a fresh UDID, a generated
  serial and a CSR, all created locally.
