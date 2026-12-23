"""Customer chat page for the demo. The staff page is in ui/pages/.

Run the API first, then:
uv run --group ui python -m streamlit run ui/chat.py --server.address 127.0.0.1
"""

import httpx
import streamlit as st

from ui.api_client import (
    chat_events,
    get_conversation,
    get_steps,
    log_in,
    send_code,
)
from ui.labels import RTL_CSS, confirmation_lines
from ui.steps import turn_lines

# Phone numbers from data/seed.py.
DEMO_CUSTOMERS = {
    "+966500000001": "عميل 1: طلب رقم 1 متأخر أكتر من أسبوع",
    "+201000000002": "عميل 2: طلب رقم 2 اتسلّم من يومين",
    "+966500000003": "عميل 3: طلب رقم 3 فات ميعاد استرجاعه بيوم",
    "+201000000004": "عميل 4: طلب رقم 4 بمبلغ أكبر من حد الموافقة",
}
TOOL_LABELS = {
    "search_policies": "بدوّر في السياسات...",
    "get_order_status": "بشوف حالة الطلب...",
    "list_customer_orders": "بجيب طلباتك...",
    "check_return_eligibility": "بتأكد إذا كان ينفع يترجع...",
    "escalate_to_human": "بحوّلك لموظف...",
}
state = st.session_state


def start_new_conversation() -> None:
    state.messages = []
    state.conversation_id = None
    state.status = "completed"
    state.confirmation = None


def log_out() -> None:
    start_new_conversation()
    state.login = state.demo_code = None


def show_login() -> None:
    st.subheader("تسجيل الدخول")
    phone = st.selectbox(
        "رقم الموبايل",
        options=list(DEMO_CUSTOMERS),
        format_func=lambda number: f"{DEMO_CUSTOMERS[number]} ({number})",
    )
    if st.button("ابعت الكود"):
        state.demo_code = send_code(phone)
        if state.demo_code is None:
            st.warning("الكود اتبعت من أقل من دقيقة. استنى شوية وجرّب تاني.")
    if state.demo_code:
        st.info(f"نسخة تجريبية من غير SMS. الكود بتاعك: {state.demo_code}")
    with st.form("login-form"):
        code = st.text_input("الكود", max_chars=6)
        submitted = st.form_submit_button("دخول", type="primary")
    if submitted and code:
        login = log_in("/login", {"phone": phone, "code": code})
        if login is None:
            st.error("الكود غلط أو وقته خلص.")
        else:
            state.login = login
            st.rerun()


def send(**body) -> None:
    """Send a message or a confirmation, and show the reply as it streams."""
    state.confirmation = None
    final = {}
    with st.chat_message("assistant"):
        activity = st.empty()

        def reply_tokens():
            events = chat_events(
                state.login["token"],
                {"conversation_id": state.conversation_id, **body},
            )
            for event, data in events:
                if event == "tool":
                    activity.caption(TOOL_LABELS.get(data["name"], "لحظة..."))
                elif event == "token":
                    activity.empty()
                    yield data["text"]
                elif event == "confirmation":
                    state.confirmation = data
                elif event == "done":
                    state.conversation_id = data["conversation_id"]
                    state.status = data["status"]
                    final["reply"] = data["reply"]
                elif event == "error":
                    yield "حصلت مشكلة، جرّب تاني بعد شوية."

        try:
            streamed = st.write_stream(reply_tokens())
        except httpx.HTTPStatusError as error:
            if error.response.status_code != 401:
                raise
            log_out()  # The login expired.
            st.rerun()
    reply = final.get("reply", streamed)
    if reply:
        state.messages.append(("assistant", reply))
    st.rerun()


@st.fragment(run_every=5)
def wait_for_staff() -> None:
    """Check for the staff decision, and show the reply that follows it."""
    st.caption("⏳ في انتظار رد الموظف. الصفحة بتتحدّث لوحدها.")
    view = get_conversation(state.login["token"], state.conversation_id)
    if view["status"] in {"awaiting_approval", "in_progress"}:
        return
    state.status = view["status"]
    state.confirmation = view["confirmation"]
    if view["messages"][-1]["role"] == "assistant":
        state.messages.append(("assistant", view["messages"][-1]["text"]))
    st.rerun()


def show_steps() -> None:
    """What happened behind the last reply, and behind the earlier ones when opened."""
    turns = get_steps(state.login["token"], state.conversation_id)
    if not turns:
        return
    st.subheader("ورا الكواليس")
    *earlier, last = turns
    st.markdown("\n\n".join(turn_lines(last)))
    for turn in reversed(earlier):
        with st.expander(turn["message"][:40]):
            st.markdown("\n\n".join(turn_lines(turn)))


st.set_page_config(page_title="رفيق", page_icon="💬")
st.markdown(RTL_CSS, unsafe_allow_html=True)
if "login" not in state:
    log_out()

st.title("رفيق")
st.caption("خدمة عملاء متجر رفيق")
if state.login is None:
    show_login()
    st.stop()

with st.sidebar:
    st.write(f"أهلًا، {state.login['name']}")
    st.button("محادثة جديدة", on_click=start_new_conversation)
    st.button("خروج", on_click=log_out)
    if state.conversation_id:
        show_steps()

for role, text in state.messages:
    st.chat_message(role).markdown(text)

message = st.chat_input("اكتب رسالتك...")

if state.confirmation and not message:
    action = state.confirmation
    with st.container(border=True):
        st.markdown("  \n".join(confirmation_lines(action)))
        yes, no = st.columns(2)
        approved = yes.button("أؤكد", type="primary", width="stretch")
        declined = no.button("إلغاء", width="stretch")
    if approved or declined:
        state.messages.append(("user", "أؤكد" if approved else "إلغاء"))
        send(confirmation={"action_id": action["action_id"], "approved": approved})

if message:
    st.chat_message("user").markdown(message)
    state.messages.append(("user", message))
    send(message=message)

if state.status == "awaiting_approval":
    wait_for_staff()
