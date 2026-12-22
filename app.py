"""Streamlit demo, laid out like a booking app: stats up top, then Text simulator, Calendar, Bookings and Swaps tabs.

Run with: streamlit run app.py
"""

from datetime import date, datetime, timedelta

import streamlit as st
from dotenv import load_dotenv

from booking_assistant import templates
from booking_assistant.bootstrap import App, build_app
from booking_assistant.config import Settings
from booking_assistant.phone import normalize_phone
from booking_assistant.ui.calendar import STATES, SlotView, legend_html, week_html, week_of
from booking_assistant.ui.theme import CSS

load_dotenv()  # Settings and the Claude client read the environment when get_app() first runs

st.set_page_config(page_title="Sports Booking Assistant", layout="wide")
st.markdown(CSS, unsafe_allow_html=True)


@st.cache_resource
def get_app() -> App:
    return build_app(Settings())


app = get_app()
NAMES = {c.phone: c.name for c in app.repo.list_clients() if c.name} | {app.settings.coach_phone: "Coach"}
PERSON, ASSISTANT = ":material/person:", ":material/support_agent:"  # plain icons instead of emoji avatars


def slot_views(start: date, end: date) -> list[SlotView]:
    first = datetime.combine(start, datetime.min.time())
    return [
        SlotView(slot, app.repo.active_bookings_for_slot(slot.id), len(app.repo.waiting_entries(slot.id)))
        for slot in app.repo.list_slots(first, first + timedelta(days=(end - start).days + 1))
    ]


# ---- payment link landing page ---------------------------------------------------

if "pay" in st.query_params:
    booking = app.repo.get_booking(int(st.query_params["pay"]))
    _, middle, _ = st.columns([1, 2, 1])
    with middle, st.container(border=True):
        st.subheader("Confirm your lesson")
        if booking:
            slot = app.repo.get_slot(booking.slot_id)
            st.write(f"**{templates.kind(slot).capitalize()}** · {templates.when(slot.starts_at)}")
            st.caption(
                f"{booking.party_size} player(s) · held until {booking.hold_expires_at:%I:%M %p}".replace(" 0", " ")
            )
        if st.button("Pay now", type="primary", width="stretch"):
            result = app.booking.confirm_payment(int(st.query_params["pay"]))
            if result == templates.PAYMENT_RECEIVED:
                st.success(result)
            else:
                st.error(result)
        st.caption("Demo payment: no card is charged.")
    st.stop()

app.booking.expire_swaps()  # no background job: also checked on every inbound text

# ---- sidebar: demo controls ------------------------------------------------------------

with st.sidebar:
    st.subheader("Demo controls")
    if st.button("Expire all holds now", help="Skip the 15 minute wait to demo a hold running out"):
        app.booking.expire_holds(as_of=datetime.now() + timedelta(days=365))
        st.rerun()
    if st.button("Expire all swap requests now", help="Skip the 24 hour wait to demo a swap request running out"):
        app.booking.expire_swaps(as_of=datetime.now() + timedelta(days=365))
        st.rerun()
    if st.button("Reset demo data"):
        app.reset()
        st.rerun()

# ---- header and this week's stats ------------------------------------------------------

st.markdown('<div class="brand"><h1>Sports Booking Assistant</h1></div>', unsafe_allow_html=True)
st.markdown('<div class="subtitle">Tennis and pickleball lessons, booked by text</div>', unsafe_allow_html=True)

today = date.today()
this_week = slot_views(today, week_of(today)[-1])
states = [v.state for v in this_week]
c1, c2, c3, c4 = st.columns(4)
c1.metric("Booked this week", states.count("booked") + states.count("full"))
c2.metric("Awaiting payment", states.count("held"))
c3.metric("Open slots", states.count("open"))
c4.metric("On waitlists", sum(v.waiting for v in this_week))

simulator_tab, calendar_tab, bookings_tab, swaps_tab = st.tabs(["Text simulator", "Calendar", "Bookings", "Swaps"])

# ---- calendar: one column per day, one card per slot -----------------------------------

with calendar_tab:
    if "week" not in st.session_state:
        st.session_state.week = 0
    prev_col, label_col, next_col = st.columns([1, 4, 1])
    if prev_col.button("Previous week", width="stretch"):
        st.session_state.week -= 1
    if next_col.button("Next week", width="stretch"):
        st.session_state.week += 1
    days = week_of(today + timedelta(weeks=st.session_state.week))
    label_col.markdown(
        f"<h4 style='text-align:center;margin:0'>{days[0]:%b %d} – {days[-1]:%b %d, %Y}</h4>", unsafe_allow_html=True
    )
    st.markdown(legend_html(), unsafe_allow_html=True)
    st.markdown(week_html(days, slot_views(days[0], days[-1]), NAMES, today), unsafe_allow_html=True)


@st.fragment(run_every="2s")
def show_conversation(phone: str) -> None:
    """Re-reads the texts every 2 seconds, so texts sent by the system (a payment made in
    another tab, a coach alert, an expired hold) show up without switching senders."""
    app.booking.expire_swaps()
    with st.container(height=520):
        conversation = app.repo.conversation(phone)
        if not conversation:
            st.caption(
                "No messages yet. " + (templates.ADMIN_HELP if phone == app.settings.coach_phone else templates.HELP)
            )
        for message in conversation:
            incoming = message.direction == "in"
            with st.chat_message("user" if incoming else "assistant", avatar=PERSON if incoming else ASSISTANT):
                st.markdown(message.body.replace("\n", "  \n"))  # keep line breaks from texts
                st.caption(f"{'' if incoming else 'Assistant, '}{message.created_at:%a %I:%M %p}")


# ---- text simulator: pick a sender (or type a new number) and text the assistant ---------

with simulator_tab:
    st.subheader("Text the assistant")
    st.caption(
        "Pretend to be a client or the coach. The sender's phone number decides who the assistant talks to: "
        "the coach's number gets the admin agent, every other number the booking agent. "
        "A new number becomes a new client on its first text."
    )
    clients = app.repo.list_clients()
    options = ["Coach"] + [f"{c.name or 'New client'} ({c.phone})" for c in clients] + ["New client number"]
    sender_col, number_col = st.columns([2, 1])
    with sender_col:
        choice = st.selectbox("Texting as", options, key="sender_choice")
    if choice == "Coach":
        phone = app.settings.coach_phone
    elif choice == "New client number":
        with number_col:
            phone = normalize_phone(st.text_input("Phone number", value="+1 555 300 0001"))
    else:
        phone = choice.rsplit("(", 1)[1].rstrip(")")

    show_conversation(phone)

    if prompt := st.chat_input(f"Text from {phone}", key="simulator_input"):
        with st.spinner("The assistant is typing..."):
            app.router.handle(phone, prompt)
        st.rerun()

# ---- bookings: every slot in the next two weeks, filterable by status --------------------

with bookings_tab:
    shown = st.multiselect(
        "Status", list(STATES), default=["held", "booked", "full", "cancelled"], format_func=STATES.get
    )
    rows = [
        {
            "When": templates.when(v.slot.starts_at),
            "Type": "Group" if v.slot.is_group else "Private",
            "Status": STATES[v.state],
            "Seats": f"{v.seats_taken}/{v.slot.capacity}",
            "Clients": ", ".join(f"{NAMES.get(b.phone, b.phone)} ({b.status.value})" for b in v.bookings),
            "Waitlist": v.waiting,
        }
        for v in slot_views(today, today + timedelta(days=13))
        if v.state in shown
    ]
    if rows:
        st.dataframe(rows, width="stretch", hide_index=True)
    else:
        st.info("Nothing matches those filters yet.")

# ---- swaps: every swap request, newest first ---------------------------------------------

with swaps_tab:
    swap_rows = [
        {
            "Requested by": NAMES.get(s.requester, s.requester),
            "Offers": templates.when(s.offered.starts_at),
            "Asked": NAMES.get(s.holder, s.holder),
            "For": templates.when(s.wanted.starts_at),
            "Type": "Group" if s.wanted.is_group else "Private",
            "Status": s.request.status.value.capitalize(),
            "Answer by": templates.when(s.request.expires_at),
        }
        for s in reversed(app.booking.swap_history())
    ]
    if swap_rows:
        st.dataframe(swap_rows, width="stretch", hide_index=True)
    else:
        st.info("No swap requests yet. As a client with a lesson, text to swap it for a time someone else has.")
