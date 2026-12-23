"""Staff page: decide on the refunds above the limit, and read the open cases.

Run the API first, then:
uv run --group ui python -m streamlit run ui/staff.py --server.address 127.0.0.1
"""

from datetime import datetime

import httpx
import streamlit as st

from rafeeq.api.labels import REASONS
from ui.api_client import decide_refund, get_list, log_in

# The page runs from right to left. Inside it, each paragraph takes its direction from
# its first letter, so an English reply still reads from left to right.
RTL_CSS = """
<style>
[data-testid="stMain"], [data-testid="stSidebarUserContent"] { direction: rtl; }
[data-testid="stHeading"] * { text-align: right; }
[data-testid="stMarkdownContainer"] p, [data-testid="stCaptionContainer"] p, [data-testid="stChatInput"] textarea {
    unicode-bidi: plaintext;
    text-align: start;
}
</style>
"""

st.set_page_config(page_title="موافقات رفيق", page_icon="✅")
st.markdown(RTL_CSS, unsafe_allow_html=True)
st.title("شغل الموظفين")

login = st.session_state.get("staff_login")
if login is None:
    with st.form("staff-login-form"):
        username = st.text_input("اسم المستخدم", max_chars=40)
        password = st.text_input("كلمة السر", type="password")
        submitted = st.form_submit_button("دخول", type="primary")
    if submitted and username and password:
        login = log_in(username, password)
        if login is None:
            st.error("الاسم أو كلمة السر غلط، أو الحساب مقفول لمدة ربع ساعة.")
        else:
            st.session_state.staff_login = login
            st.rerun()
    st.stop()

with st.sidebar:
    st.write(f"أهلًا، {login['name']}")
    st.button("تحديث")
    if st.button("خروج"):
        del st.session_state.staff_login
        st.rerun()

try:
    refunds = get_list(login["token"], "/approvals")
    cases = get_list(login["token"], "/approvals/cases")
except httpx.HTTPStatusError as error:
    if error.response.status_code != 401:
        raise
    del st.session_state.staff_login  # The login expired.
    st.rerun()

if result := st.session_state.pop("last_result", None):
    st.success(result)
st.header("استردادات مستنية موافقة")
if not refunds:
    st.write("مفيش طلبات مستنية.")

for refund in refunds:
    refund_id = refund["refund_id"]
    with st.container(border=True):
        st.subheader(f"{refund['amount_sar']} ريال")
        st.markdown(
            f"استرداد رقم {refund_id}، الطلب رقم {refund['order_id']}  \n"
            f"العميل: {refund['customer_name']} (رقم {refund['customer_id']})  \n"
            f"المنتج: {'، '.join(refund['products'])}  \n"
            f"السبب: {REASONS.get(refund['reason'], refund['reason'])}"
        )
        if refund["earlier_rejection"]:
            st.warning("اترفض قبل كده على نفس الطلب:")
            st.text(refund["earlier_rejection"])
        note = st.text_input("ملاحظة (مطلوبة للرفض)", key=f"note-{refund_id}")
        approve, reject = st.columns(2)
        approved = approve.button(
            "موافقة", key=f"yes-{refund_id}", type="primary", width="stretch"
        )
        rejected = reject.button("رفض", key=f"no-{refund_id}", width="stretch")
        if rejected and not note.strip():
            st.warning("اكتب سبب الرفض، لأنه بيوصل للعميل.")
        elif approved or rejected:
            decision = {"approved": approved, "note": note or None}
            response = decide_refund(login["token"], refund_id, decision)
            if response.status_code == 409:
                text = "موظف تاني رد على الطلب ده قبلك."
            else:
                response.raise_for_status()
                text = f"اتسجّل القرار على الاسترداد رقم {refund_id}."
            st.session_state.last_result = text
            st.rerun()

st.header("محادثات وتذاكر محتاجة متابعة")
if not cases:
    st.write("مفيش حاجة مفتوحة.")
for case in cases:
    kind = "تذكرة" if case["kind"] == "ticket" else "تحويل لموظف"
    order = f"، الطلب رقم {case['order_id']}" if case["order_id"] else ""
    with st.container(border=True):
        st.markdown(
            f"**{kind} رقم {case['case_id']}**{order}  \n"
            f"العميل: {case['customer_name']} (رقم {case['customer_id']})  \n"
            f"الموبايل: \u2066{case['customer_phone']}\u2069  \n"
            f"من: {datetime.fromisoformat(case['created_at']):%Y-%m-%d %H:%M} UTC"
        )
        st.text(case["text"])
