"""Customer chat page for the demo.

Run the API first, then: uv run --group ui streamlit run ui/chat.py
"""

import os

import streamlit as st

from ui.api_client import chat_events

API_URL = os.environ.get("RAFEEQ_API_URL", "http://localhost:8000")
DEMO_CUSTOMERS = {
    1: "عميل 1: طلب رقم 1 متأخر أكتر من أسبوع",
    2: "عميل 2: طلب رقم 2 اتسلّم من يومين",
    3: "عميل 3: طلب رقم 3 فات ميعاد استرجاعه بيوم",
}
TOOL_LABELS = {
    "search_policies": "بدوّر في السياسات...",
    "get_order_status": "بشوف حالة الطلب...",
    "list_customer_orders": "بجيب طلباتك...",
    "check_return_eligibility": "بتأكد إذا كان ينفع يترجع...",
}
# Each paragraph takes its direction from its first letter, so Arabic reads
# right to left and English left to right.
BIDI_CSS = """
<style>
[data-testid="stChatMessageContent"], [data-testid="stChatInput"] textarea {
    unicode-bidi: plaintext;
    text-align: start;
}
</style>
"""


def start_new_conversation() -> None:
    st.session_state.messages = []
    st.session_state.conversation_id = None


st.set_page_config(page_title="رفيق", page_icon="💬")
st.markdown(BIDI_CSS, unsafe_allow_html=True)
if "messages" not in st.session_state:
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

for role, text in st.session_state.messages:
    st.chat_message(role).markdown(text)

if message := st.chat_input("اكتب رسالتك..."):
    st.chat_message("user").markdown(message)
    st.session_state.messages.append(("user", message))

    with st.chat_message("assistant"):
        status = st.empty()

        def reply_tokens():
            events = chat_events(
                API_URL, customer_id, message, st.session_state.conversation_id
            )
            for event, data in events:
                if event == "tool":
                    status.caption(TOOL_LABELS.get(data["name"], "لحظة..."))
                elif event == "token":
                    status.empty()
                    yield data["text"]
                elif event == "done":
                    st.session_state.conversation_id = data["conversation_id"]
                elif event == "error":
                    yield "حصلت مشكلة، جرّب تاني بعد شوية."

        reply = st.write_stream(reply_tokens())
    st.session_state.messages.append(("assistant", reply))
