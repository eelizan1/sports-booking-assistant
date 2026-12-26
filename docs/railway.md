# Railway

One Railway project holds three services:

| Service | Built from | Public address |
| --- | --- | --- |
| `booking-ui` | the `sports-booking-ui` repository | Yes. The dashboard people open |
| `booking-api` | this repository | No, until real texting is added |
| `Postgres` | Railway's Postgres | No |

The dashboard passes `/api` to `booking-api` over Railway's private network, so the browser sees one address and the
sign-in cookie stays on it. Railway builds both repositories by itself, without a Dockerfile: it installs
`requirements.txt` and starts `main.py` with uvicorn here, and builds the dashboard and serves it with its
`Caddyfile`. The settings below live in Railway's dashboard. (`railway.json` files stop working on January 1, 2027.)

## Set it up

1. New Project, then add a Postgres database. Leave its name as `Postgres`.
2. Add a service from this GitHub repository and name it `booking-api`. The names matter, because the variables below
   refer to them. Give it these variables:

   ```
   PORT=8000
   DATABASE_URL=${{Postgres.DATABASE_URL}}
   ANTHROPIC_API_KEY=(the Claude API key)
   APP_PASSWORD=(a password of 10 or more characters)
   COACH_PHONE=(the coach's number, + and digits)
   TIMEZONE=America/New_York
   ENABLE_TEST_TOOLS=true
   ```

3. In its settings, set the healthcheck path to `/healthz`. Leave the start command empty, and keep one replica: the
   coach's "yes" to a rain cancel is remembered in the running app.
4. Add a service from the `sports-booking-ui` repository, name it `booking-ui`, and give it these variables:

   ```
   PORT=8080
   API_URL=http://${{booking-api.RAILWAY_PRIVATE_DOMAIN}}:${{booking-api.PORT}}
   ```

5. Deploy, then generate a domain for `booking-ui` under Settings, Networking, with port 8080. Open it and sign in
   with `APP_PASSWORD`. The tables and the open slots for the next 4 weeks are created on the first start.
6. On the dashboard's Settings page, fill in Venmo and Zelle so clients are texted how to pay. Blank means no text.
7. Open the Postgres service's Backups tab and turn on a schedule.

Without `DATABASE_URL` the app falls back to a SQLite file, which Railway deletes on every deploy.

## If replies are slow

One text takes about 75 round trips to the database, so all three services need to be in the same region (each
service's Settings). For every reply the `booking-api` log says how long Claude took and how long the rest took:

```
Answered in 2.1s: 2.0s in 2 Claude calls, 0.1s in the database and app
```

A high last number means the database is far away or slow.

## Test tools

`ENABLE_TEST_TOOLS=true` turns on the text simulator and the reset button, which deletes
everything. It is off on a hosted app unless you set it. The app has no real texting yet, so the simulator is the only
way to text the assistant. Once a real SMS adapter is added, remove this variable wherever real clients are.
