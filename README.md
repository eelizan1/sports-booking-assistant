# Sports Booking Assistant

An AI assistant that runs a tennis and pickleball coach's lesson bookings over text message.

Clients text to book, reschedule, swap or cancel. They get a payment link, and a spot is held for 15 minutes
until they pay. The coach texts the same number to check the schedule or cancel a rained-out day, and
gets a text whenever a booking is made, paid, moved, cancelled or left unpaid. When someone cancels, the
freed spot is offered to the waitlist.

This is a proof of concept. A Streamlit app stands in for the phone (a text simulator), the payment page and
the coach's dashboard.

<p align="center"><img src="docs/images/phone-texts.png" alt="A client booking a lesson by text, and the coach getting alerts and rain-cancelling a day" width="720"></p>

## Screenshots

**Text simulator.** Text as any client, the coach or a new number. The agent replies like a person.

![Text simulator: a client books a Friday lesson](docs/images/text-simulator.png)

**Coach view.** Automatic alerts for new bookings and payments, and schedule questions in plain English.

![Coach conversation with booking alerts and a weekly summary](docs/images/coach.png)

**Calendar.** The week at a glance, color-coded by status.

![Weekly calendar of lesson slots](docs/images/calendar.png)

**Bookings.** Every upcoming slot with seats, clients and waitlist, filterable by status.

![Bookings table](docs/images/bookings.png)

**Payment page.** Where the payment link in the text goes (a demo, no card is charged).

<img src="docs/images/payment.png" alt="Payment page" width="560">

## Features

- **Natural conversations.** Two Claude agents with tools: a booking agent for clients and an admin agent
  for the coach. "Can I get a lesson this Friday?" or "anything upcoming?" work without fixed commands.
- **Rules live in code.** The agents decide what to say. `BookingService` decides every slot, seat, hold,
  payment and waitlist spot. When a rule says no, the reason goes back to the agent so it can explain.
- **Private lessons and groups.** 1-on-1 lessons and group sessions for up to 4 players, with a waitlist.
- **Payment holds.** A booking is held for 15 minutes until the client pays through the link. Unpaid holds
  are released and the spot is offered to the waitlist.
- **Lesson swaps.** A client can offer their lesson for a time another client holds. The other client replies
  yes or no. A yes swaps the two lessons at once, with no coach approval, and both clients and the coach are
  texted. A no leaves both lessons as they were. A request expires after 24 hours, or once either lesson is
  less than 24 hours away.
- **Coach alerts.** The coach is texted when a client books, pays, reschedules, swaps or cancels, and when a
  hold runs out.
- **Rain cancels.** The coach says "rain cancel Saturday", sees what would be cancelled, confirms in a
  second text, and every client booked that day is told.
- **Demo UI.** Text simulator (text as the coach, any client or a brand-new number), a weekly calendar with
  color-coded status, a bookings table, and a payment page.

## Quick start

Requires Python 3.10+ and an [Anthropic API key](https://console.anthropic.com/).

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then add your ANTHROPIC_API_KEY
streamlit run app.py
```

On first start the app creates `booking.db` (SQLite), the coach's open slots for the next 7 days and
four demo clients. To use PostgreSQL instead, set `DATABASE_URL` in `.env`.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | (required) | Claude API key |
| `BOOKING_MODEL` | `claude-opus-5-5` | Model used by both agents |
| `BOOKING_EFFORT` | `medium` | Effort level (`low`, `medium`, `high`) |
| `DATABASE_URL` | SQLite file `booking.db` | Any SQLAlchemy URL, for example `postgresql://localhost/booking` |
| `APP_URL` | `http://localhost:8501` | Base URL used in payment links |
| `COACH_PHONE` | `+15550000000` | Texts from this number go to the admin agent |

Coach hours, hold length, group size, waitlist size, swap expiry and the booking threshold are in `booking_assistant/config.py`.

## Demo script

Open the **Text simulator** tab, choose who is texting, and type the way a real person would.

1. **Book and pay.** As Alice: "I want to book a session this Friday". Pick a time, open the payment link
   and press Pay now. The coach gets a "New booking" text, then a "Paid" text.
2. **Waitlist.** As Bob, ask for the same time (he is waitlisted). As Alice: "cancel my lesson". Bob is
   offered the spot. As Bob: "yes".
3. **Reschedule.** As Bob: "can we move it to Sunday at 10?"
4. **Swap.** Book a private lesson as Cara and another as Dan, both at least two days out. As Cara: "can I swap
   with whoever has" Dan's time. As Dan: "yes". Both are texted, and so is the coach. The **Swaps** tab lists
   every request, and **Expire all swap requests now** in the sidebar demos the expiry.
5. **Unpaid hold.** Book without paying, then press **Expire all holds now** in the sidebar.
6. **Coach schedule.** As the coach: "any upcoming bookings?"
7. **Rain cancel.** As the coach: "rain cancel Saturday", then "yes".
8. **New client.** Choose "New client number" and text from any number. The agent asks for a name before
   booking.

The chat refreshes every 2 seconds, so texts sent by the system (payment confirmations, coach alerts) appear
on their own.

## Architecture

```
app.py                      Streamlit UI: text simulator, calendar, bookings, swaps, payment page
booking_assistant/
  bootstrap.py              composition root: wires adapters, services, agents and router
  config.py                 settings from the environment
  models.py                 Client, Slot, Booking, WaitlistEntry, SwapRequest, Message
  ports.py                  Protocols the services depend on (repository, SMS, payments)
  router.py                 coach's number -> admin agent, any other number -> booking agent
  agents/
    base.py                 ToolAgent: Claude tool-use loop with conversation history
    booking_agent.py        client tools: open times, book, my lessons, reschedule, cancel, swap, accept offer
    admin_agent.py          coach tools: list bookings, preview / confirm / discard cancellation
  services/
    booking.py              holds, payment, cancel, reschedule, rain cancel, hold expiry, coach alerts
    waitlist.py             join the waitlist and offer freed spots
    swaps.py                request, accept, decline and expire lesson swaps
    clients.py              client name lookup
    schedule.py             coach hours -> slots
  adapters/
    orm.py                  SQLAlchemy tables
    sql_repository.py       repository for SQLite or PostgreSQL
    outbox_sms.py           "sends" texts by saving them (shown in the simulator)
    fake_payments.py        payment links to the demo payment page
  templates.py              texts the system sends on its own
  ui/                       calendar rendering and theme
tests/                      booking rules, agents (with a scripted fake Claude) and calendar
```

How a text is handled:

1. The router normalizes the phone number, creates a client for a new number, saves the text and releases
   any expired holds and swap requests.
2. The coach's number goes to the admin agent and every other number goes to the booking agent.
3. The agent sends Claude the recent conversation (with times and the tools used for each earlier reply)
   and calls tools until it has an answer. Tools call `BookingService`.
4. The reply is saved and sent back.

There are no background jobs. Holds expire lazily on the next text or payment, and swap
requests on the next text or page refresh.

Services depend only on the Protocols in `ports.py`, so real SMS (for example Twilio) or payments (for
example Stripe) are a new adapter and one line in `bootstrap.py`.

## Tests

```bash
pytest                                                          # temporary SQLite, no API key needed
TEST_DATABASE_URL=postgresql://localhost/booking_test pytest    # against PostgreSQL
```

The agent tests use a scripted fake Claude client, so they make no API calls. The PostgreSQL run empties
the tables in that database first.

## Roadmap

Not in the proof of concept yet: real SMS and payments, court availability, a weather API, coach approval
mode, packages and credits, recurring lessons, group minimums, reminders and student notes.
