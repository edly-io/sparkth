# Open edX Studio sessions

Sparkth can run Compose inside Open edX Studio. Studio signs in the author for Sparkth: it mints a
short-lived JWT for the signed-in author, and Sparkth trades that JWT for a Sparkth token. No
Open edX password is stored, and nothing is published by Compose.

This guide covers the Sparkth side: registering a site, switching sessions on, and what the
session route checks. The Studio side lives in two other repositories: the `sparkth-studio` CMS
plugin, which mints the JWT and answers the access check, and the
`frontend-plugin-sparkth-compose` Studio frontend plugin.

## How a session opens

1. Studio's frontend asks its own CMS for an author JWT, then sends it to
   `POST /api/v1/openedx/studio/session` with the site id and the course key.
2. Sparkth loads the registered site and verifies the JWT: `RS512`, signed by one of the site's
   public keys, with the site's issuer and audience, and not expired.
3. Sparkth asks the site's Studio, with the author's own JWT, whether the author may edit the
   course (`GET /api/sparkth/v1/courses/{course_key}/access`). A valid signature alone proves
   only "some user of this site", because every learner holds a JWT signed with the same key.
4. Sparkth finds the Sparkth account linked to the author's Open edX account, or creates one.
   An author is never attached to an account that already exists.
5. Sparkth caches the author JWT and the access answer in Redis, and replies with a Sparkth
   token that expires no later than a minute before the author JWT does.

Studio calls the route at the start of every Compose turn. Only a call that finds no live
session for the author is recorded as a login. A call that refreshes a live session is not.

## What the route refuses

| Situation | Status |
| --- | --- |
| Studio sessions are switched off | 404 |
| The site is not registered, or is disabled | 404 |
| The JWT is not one the site signed, or expires within a minute | 401 |
| The site has not verified the author's email | 403 |
| A new author's email already belongs to a Sparkth account | 409 |
| The author may not edit the course, or Studio does not know the course | 403 |
| Compose is switched off for the course | 409 |
| A new author's email is longer than a Sparkth account can hold (50 characters) | 422 |
| Studio cannot be reached, or its answer cannot be used | 502 |
| The cache cannot keep the session | 503 |

A registered site is trusted to say who its authors are, including their email. Register only
sites you operate: a site's administrator can sign in as any account the site creates, and can
create an account for any email address no Sparkth account uses yet. Two refusals limit that
trust. An author with an unverified email is refused, and a new author whose email already
belongs to a Sparkth account is refused instead of being attached to it, so a site can never
take over an existing account.

## Register a site

Describe the site in a JSON file:

```json
{
  "id": "edly-acme",
  "name": "Acme Academy",
  "lms_url": "https://lms.acme.example",
  "studio_url": "https://studio.acme.example",
  "jwt_issuer": "https://lms.acme.example/oauth2",
  "jwt_audience": "openedx",
  "jwks": { "keys": [{ "kty": "RSA", "kid": "…", "n": "…", "e": "AQAB" }] },
  "allowed_origins": ["https://apps.acme.example"],
  "enabled": true
}
```

| Field | Where it comes from |
| --- | --- |
| `id` | A lower-case slug. It must equal the site's `SPARKTH_COMPOSE["SITE_ID"]` in the CMS. |
| `jwt_issuer`, `jwt_audience` | The site's `JWT_AUTH["JWT_ISSUER"]` and `JWT_AUTH["JWT_AUDIENCE"]`. |
| `jwks` | The site's `JWT_AUTH["JWT_PUBLIC_SIGNING_JWK_SET"]`, as JSON. RSA public keys only: a private key is refused. |
| `allowed_origins` | The origins Studio's frontend is served from: scheme and host, no path. |
| `llm_config_id`, `service_user_id` | Optional. The AI key that pays for the site's Studio use, and the account that owns it. |

Then register it:

```bash
make cli -- openedx register-site site.json
```

Running the command again with the same `id` replaces every detail of the site with the file's
contents, so the file is the whole truth about its site. Set `"enabled": false` to switch one
site off without deleting it.

The site's CMS must have `JWT_AUTH["JWT_PRIVATE_SIGNING_JWK"]` set, not only its LMS: the CMS
mints the author JWT.

## Switch sessions on

Set `OPENEDX_STUDIO_SESSIONS_ENABLED=true` (see the
[configuration reference](../reference/configuration.md#openedx_studio_sessions_enabled)) and
restart Sparkth.

## Cross-origin access

Studio's frontend is served from another origin than Sparkth, so its browser requests are
cross-origin. Sparkth answers them only for origins listed in an enabled site's
`allowed_origins`, with credentials off: the Sparkth token travels in the `Authorization`
header, never in a cookie. Allowed methods are `GET`, `POST`, `PATCH` and `DELETE`, and allowed
headers are `Authorization` and `Content-Type`.

The origin list is read from the database and reused for a minute. After registering or
changing a site, allow up to a minute for every worker to pick the change up.

Streamed replies carry `X-Accel-Buffering: no`, so an nginx ingress passes each event on as it
is written. Any other reverse proxy in front of Sparkth must be set not to buffer
`text/event-stream` responses.
