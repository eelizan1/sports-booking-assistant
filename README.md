# Sports Booking Assistant (POC)

An SMS-style assistant that books, reschedules and cancels tennis and pickleball lessons,
fills spots from a waitlist, and handles rain cancels. Streamlit is the demo UI. Data lives in a local SQLite file
by default, or in PostgreSQL when `DATABASE_URL` is set (same approach as Juniper).

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                 # add your ANTHROPIC_API_KEY
streamlit run app.py
```

The tables (`booking.db`) and the coach's slots for the next 7 days are created on startup.
To use PostgreSQL instead, set `DATABASE_URL` in `.env`.

## Demo script

Open the Text simulator tab, pick who is texting (or "New client number" to text from any number), and
type the way a real person would. A new number becomes a client; the agent asks their name before booking.

1. **Booking + payment:** as Alice, "I want to book a session this Friday". The agent lists Friday's open
   times. Pick one, open the payment link, and press Pay now.
2. **Waitlist fill:** as Bob, ask for the same time (he's waitlisted). As Alice, "cancel my lesson".
   Bob gets "Reply YES". As Bob, "yes".
3. **Reschedule:** as Bob, "can we move it to Sunday at 10?"
4. **Hold expiry:** book without paying, then press "Expire all holds now".
5. **Coach schedule:** as Coach, "any upcoming bookings?"
6. **Rain cancel:** as Coach, "rain cancel Saturday". The agent lists what it would cancel and asks you to
   confirm. Reply "yes" and everyone booked that day gets a text.

The Calendar tab shows the week with one color per status (open, awaiting payment, booked, full, cancelled),
and the Bookings tab lists the next two weeks with a status filter.

## How it's built

```
app.py                      Streamlit UI (stats, Text simulator, Calendar, Bookings, payment page)
booking_assistant/
  config.py                 settings from .env
  models.py                 Slot, Booking, WaitlistEntry, Message
  ports.py                  Protocols the services depend on
  router.py                 coach's number -> admin agent, everyone else -> booking agent (new numbers become clients)
  phone.py                  phone number normalizing
  agents/base.py            ToolAgent: Claude tool-use loop over the conversation (same approach as Juniper)
  agents/booking_agent.py   client tools: find open times, book, my lessons, reschedule, cancel, accept offer
  agents/admin_agent.py     coach tools: list bookings, preview + confirm cancellation
  errors.py                 RuleError: a booking rule said no; the agent explains it
  templates.py              texts code sends on its own (payment, waitlist offers, expiry, rain cancels)
  services/booking.py       holds, payment, cancel, reschedule, rain cancel, expiry
  services/waitlist.py      join and offer freed spots
  services/schedule.py      coach hours -> slots
  adapters/orm.py           SQLAlchemy tables
  adapters/                 SQL repository, outbox SMS, fake payments
tests/                      booking rules, agents (scripted fake Claude) and calendar
```

- **Two tool-using agents.** The router picks the agent by phone number. Claude reads the conversation (last 20
  texts), looks things up with tools and writes the reply, so "this Friday" or "anything upcoming?" just work.
  Code still decides every slot, seat, hold, payment and waitlist spot: tools call `BookingService`, and a
  `RuleError` comes back to Claude to explain. A client's tools can only touch their own lessons, and the
  coach's rain cancel needs a yes in a separate message before anything is cancelled.
- **No background jobs.** Unpaid holds expire when the next message comes in, or when the payment link is opened.
- **Swappable edges.** Services depend only on `ports.py`. Real SMS (Twilio) or payments (Stripe) are a new adapter plus one line in `bootstrap.py`.

## Tests

```bash
pytest                                              # temporary SQLite file and a scripted fake Claude, no API key needed
TEST_DATABASE_URL=postgresql://localhost/booking_test pytest   # run against PostgreSQL instead
```

Careful: the PostgreSQL run empties the tables in that database first.

## Not in the POC yet

Court availability, weather API, coach approval mode, packages and credits, recurring lessons,
group minimums, reminders, student notes, real SMS and payments.
