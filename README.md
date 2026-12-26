# Sports Booking Service

An AI assistant that runs a tennis and pickleball coach's lesson bookings over text message.

Clients text to book, reschedule, swap or cancel. They pick a time, confirm it, and the
lesson is booked right away. The coach texts the same number to check the schedule or cancel a rained-out
day, and gets a text the moment a booking is made, moved, swapped or cancelled. When someone cancels, the
freed spot is offered to the waitlist. Clients pay the coach directly: the app tells them how, and doesn't take or
track payments.

This is a proof of concept. This repository holds the agents, the booking rules and a FastAPI server. The coach's
dashboard, with a text simulator that stands in for the phone, is a React app in the `sports-booking-ui` repository.

<p align="center"><img src="docs/images/phone-texts.png" alt="A client booking a lesson by text, and the coach getting alerts and rain-cancelling a day" width="720"></p>

## Features

- **Natural conversations.** Two Claude agents with tools: a booking agent for clients and an admin agent
  for the coach. "Can I get a lesson this Friday?" or "anything upcoming?" work without fixed commands.
- **Helps clients find a time.** A client who asks to book without a date is asked which lesson type they want and
  when, and told they can ask for this week's availability. The assistant lists open times only when they ask or have
  no date in mind, for this week or any other week, up to 4 weeks ahead (the coach can change that).
- **Rules live in code.** The agents decide what to say. `BookingService` decides every slot, seat
  and waitlist spot. When a rule says no, the reason goes back to the agent so it can explain.
- **Private lessons and groups.** 1-on-1 lessons and group sessions, with a waitlist. The coach can rename, resize, add
  and remove lesson types.
- **The coach sets the schedule.** Weekly hours, days off, lesson types and booking rules are edited on the dashboard's
  Settings page and apply right away. A booked lesson outside the new hours stays booked but takes nobody new.
- **Instant booking.** The assistant repeats the details, the client says yes, and the lesson is booked. The
  free-seat check and the booking are one locked step, so two clients can't both get the last seat.
- **Lesson swaps.** A client can offer their lesson for a time another client holds. The other client replies
  yes or no. A yes swaps the two lessons at once, with no coach approval, and both clients and the coach are
  texted. A no leaves both lessons as they were. A request expires after 24 hours, or once either lesson is
  less than 24 hours away.
- **Taken times lead somewhere.** Asking for a time someone else has gets an offer of what the rules allow: a swap, if
  the client has a lesson to trade, the waitlist, or other open times. After booking, clients are told they can text to
  reschedule, cancel or ask to swap.
- **How to pay.** After a booking, the client is texted the coach's Venmo and Zelle, exactly as typed on the Settings
  page, and again if they ask. With both left blank, no payment text is sent.
- **Coach alerts.** The coach is texted as soon as a client books, reschedules, swaps or cancels.
- **Rain cancels.** The coach says "rain cancel Saturday", sees what would be cancelled, confirms in a
  second text, and every client booked that day is told.
- **Dashboard.** Text simulator (text as the coach, any client or a brand-new number), a weekly calendar with
  color-coded status, a bookings table and a list of swap requests.

## Quick start

Requires Python 3.10+ and an [Anthropic API key](https://console.anthropic.com/).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env        # then add your ANTHROPIC_API_KEY
uvicorn main:app --reload
```

The API is now on http://localhost:8000. Start the dashboard from the `sports-booking-ui` folder with `npm install` and
`npm run dev`, open http://localhost:5173 and sign in with the password `booking`.

On first start the app creates `booking.db` (SQLite) with the coach's open slots for the next 4 weeks and
no clients: a number becomes a client on its first text. To use PostgreSQL instead, set `DATABASE_URL` in `.env`.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | (required) | Claude API key |
| `BOOKING_MODEL` | `claude-opus-5-5` | Model used by both agents |
| `BOOKING_EFFORT` | `medium` | Effort level (`low`, `medium`, `high`) |
| `DATABASE_URL` | SQLite file `booking.db` | Any SQLAlchemy URL, for example `postgresql://localhost/booking` |
| `COACH_PHONE` | `+15550000000` | Texts from this number go to the admin agent |
| `TIMEZONE` | `America/New_York` | The coach's time zone |
| `APP_PASSWORD` | `booking`, on your own computer only | The dashboard's password. A hosted app needs one of 10 or more characters |
| `ENABLE_TEST_TOOLS` | on locally, off when hosted | Text simulator and the reset button |

The schedule, booking rules and payment details are not variables: the coach edits them on the Settings page. They are
stored in the database, and what a new database starts with is in `booking_assistant/coach_settings.py`.

## Demo script

Open the **Text simulator** page, choose who is texting, and type the way a real person would. There are no clients at
first. Whenever a step names a new one, choose "New client number", enter any number not used yet, and give the
name when the assistant asks. From then on they are in the list.

1. **Book.** As Alice: "I want to book a session this Friday". Pick a time, then say yes when the assistant
   repeats the details. The coach gets a "New booking" text right then.
2. **Book without a date.** As Dan: "I'd like to book a lesson". The assistant asks private or group, and what date and time. Reply "what's open this week?" to get this week's open times, then "what about next week?" for the week after.
3. **Waitlist.** As Bob, ask for Alice's time, then say yes to the waitlist. As Alice: "cancel my lesson". Bob is
   offered the spot. As Bob: "yes".
4. **Reschedule.** As Bob: "can we move it to Sunday at 10?"
5. **Swap.** Book a private lesson as Cara and another as Dan, both at least two days out. As Cara, ask to
   move to Dan's time, then say yes to asking for a swap. As Dan: "yes". Both are texted, and so is the coach. The **Swaps** page lists
   every request, and its **Expire all requests** button demos the expiry.
6. **Coach schedule.** As the coach: "any upcoming bookings?"
7. **Rain cancel.** As the coach: "rain cancel Saturday", then "yes".

The chat refreshes every 2 seconds, so texts sent by the system (coach alerts, waitlist offers) appear on
their own.

## Architecture

```
main.py                     starts the API (uvicorn main:app)
booking_assistant/
  bootstrap.py              composition root: wires adapters, services, agents and router
  config.py                 settings from the environment
  coach_settings.py         what the coach decides: lesson types, weekly hours, days off, booking rules, payment details
  models.py                 Client, Slot, Booking, WaitlistEntry, SwapRequest, Message
  ports.py                  Protocols the services depend on (repository, SMS)
  router.py                 coach's number -> admin agent, any other number -> booking agent
  agents/
    base.py                 ToolAgent: Claude tool-use loop with conversation history
    booking_agent.py        client tools: open times, book, my lessons, reschedule, cancel, swap, accept offer, how to pay
    admin_agent.py          coach tools: list bookings, preview / confirm / discard cancellation
  services/
    booking.py              book, cancel, reschedule, rain cancel, coach alerts
    waitlist.py             join the waitlist and offer freed spots
    swaps.py                request, accept, decline and expire lesson swaps
    clients.py              client name lookup
    schedule.py             keeps the slots in line with the coach's settings
    calendar.py             every slot with its bookings, waitlist and state
  adapters/
    orm.py                  SQLAlchemy tables
    sql_repository.py       repository for SQLite or PostgreSQL
    outbox_sms.py           "sends" texts by saving them (shown in the simulator)
  templates.py              texts the system sends on its own
  web/
    app.py                  FastAPI server and health check
    dashboard.py            the /api routes
    schemas.py              what the API accepts and returns
    auth.py                 sign-in: one password and a signed cookie
docs/railway.md             how to deploy both repositories to Railway
tests/                      booking rules, agents (with a scripted fake Claude), storage, calendar and API
```

How a text is handled:

1. The router normalizes the phone number, creates a client for a new number, saves the text and closes
   any expired swap requests.
2. The coach's number goes to the admin agent and every other number goes to the booking agent.
3. The agent sends Claude the recent conversation (with times and the tools used for each earlier reply)
   and calls tools until it has an answer. Tools call `BookingService`.
4. The reply is saved and sent back.

There are no background jobs. Swap requests expire, and each new day's slots are added, on the next text or page
refresh.

## API

Every `/api` route except `session`, `login` and `logout` needs the sign-in cookie, and all of them need the header
`X-Booking-App: 1`. Errors are `{"error": code}`. Times are the coach's local time, without an offset.

| Route | What it does |
| --- | --- |
| `GET /healthz` | Health check |
| `GET /api/session`, `POST /api/login`, `POST /api/logout` | Sign-in |
| `GET /api/dashboard` | Clients, slots and swap requests, read in one go |
| `GET /api/conversations/{phone}` | One phone's texts |
| `GET /api/settings`, `POST /api/settings` | The coach's settings, read and replaced as a whole |
| `POST /api/test/text` | Text the assistant as any number, answered once it has replied |
| `POST /api/test/expire-swaps`, `POST /api/test/reset` | Demo controls |

The `/api/test` routes only exist when `ENABLE_TEST_TOOLS` is on.

## Deploy

See [docs/railway.md](docs/railway.md).

A database from the earlier version with payment holds still works: on start, held spots become bookings and
expired holds become cancelled.

Services depend only on the Protocols in `ports.py`, so real SMS (for example Twilio) is a new
adapter and one line in `bootstrap.py`.

## Tests

```bash
pytest                                                          # temporary SQLite, no API key needed
TEST_DATABASE_URL=postgresql://localhost/booking_test pytest    # against PostgreSQL
```

The agent tests use a scripted fake Claude client, so they make no API calls. The PostgreSQL run empties
the tables in that database first.

## Roadmap

Not in the proof of concept yet: real SMS, court availability, a weather API, coach approval
mode, packages and credits, recurring lessons, group minimums, reminders and student notes.
