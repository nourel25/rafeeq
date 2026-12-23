"""Customer chat page for the demo. The staff page is in ui/pages/.

Run the API first, then:
uv run --group ui python -m streamlit run ui/chat.py --server.address 127.0.0.1
"""

import streamlit as st

from ui.api_client import chat_events, get_conversation
from ui.labels import confirmation_lines

DEMO_CUSTOMERS = {
    1: "عميل 1: طلب رقم 1 متأخر أكتر من أسبوع",
    2: "عميل 2: طلب رقم 2 اتسلّم من يومين",
    3: "عميل 3: طلب رقم 3 فات ميعاد استرجاعه بيوم",
    4: "عميل 4: طلب رقم 4 بمبلغ أكبر من حد الموافقة",
}
TOOL_LABELS = {
    "search_policies": "بدوّر في السياسات...",
    "get_order_status": "بشوف حالة الطلب...",
    "list_customer_orders": "بجيب طلباتك...",
    "check_return_eligibility": "بتأكد إذا كان ينفع يترجع...",
    "escalate_to_human": "بحوّلك لموظف...",
}
# Each paragraph takes its direction from its first letter, so Arabic reads
# right to left and English left to right.
BIDI_CSS = """
<style>
[data-testid="stChatMessageContent"], [data-testid="stChatInput"] textarea,
[data-testid="stMarkdownContainer"] {
    unicode-bidi: plaintext;
    text-align: start;
}
</style>
"""
state = st.session_state


def start_new_conversation() -> None:
    state.messages = []
    state.conversation_id = None
    state.status = "completed"
    state.confirmation = None


def send(**body) -> None:
    """Send a message or a confirmation, and show the reply as it streams."""
    state.confirmation = None
    final = {}
    with st.chat_message("assistant"):
        activity = st.empty()

        def reply_tokens():
            events = chat_events(
                customer_id, {"conversation_id": state.conversation_id, **body}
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

        streamed = st.write_stream(reply_tokens())
    reply = final.get("reply", streamed)
    if reply:
        state.messages.append(("assistant", reply))
    st.rerun()


@st.fragment(run_every=5)
def wait_for_staff() -> None:
    """Check for the staff decision, and show the reply that follows it."""
    st.caption("⏳ في انتظار رد الموظف. الصفحة بتتحدّث لوحدها.")
    view = get_conversation(customer_id, state.conversation_id)
    if view["status"] in {"awaiting_approval", "in_progress"}:
        return
    state.status = view["status"]
    state.confirmation = view["confirmation"]
    if view["messages"][-1]["role"] == "assistant":
        state.messages.append(("assistant", view["messages"][-1]["text"]))
    st.rerun()


st.set_page_config(page_title="رفيق", page_icon="💬")
st.markdown(BIDI_CSS, unsafe_allow_html=True)
if "messages" not in state:
    start_new_conversation()

with st.sidebar:
    customer_id = st.selectbox(
        "العميل",
        options=list(DEMO_CUSTOMERS),
        format_func=DEMO_CUSTOMERS.get,
        on_change=start_new_conversation,
    )
    st.button("محادثة جديدة", on_click=start_new_conversation)

st.title("رفيق")
st.caption("خدمة عملاء متجر رفيق")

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
