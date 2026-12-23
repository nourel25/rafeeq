"""Staff page: approve or reject the refunds above the limit."""

import httpx
import streamlit as st

from ui.api_client import decide_refund, log_in, pending_refunds
from ui.labels import REASONS, RTL_CSS

st.set_page_config(page_title="موافقات رفيق", page_icon="✅")
st.markdown(RTL_CSS, unsafe_allow_html=True)
st.title("طلبات استرداد مستنية موافقة")

login = st.session_state.get("staff_login")
if login is None:
    with st.form("staff-login-form"):
        username = st.text_input("اسم المستخدم", max_chars=40)
        password = st.text_input("كلمة السر", type="password")
        submitted = st.form_submit_button("دخول", type="primary")
    if submitted and username and password:
        body = {"username": username, "password": password}
        login = log_in("/login/staff", body)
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
    refunds = pending_refunds(login["token"])
except httpx.HTTPStatusError as error:
    if error.response.status_code != 401:
        raise
    del st.session_state.staff_login  # The login expired.
    st.rerun()

if result := st.session_state.pop("last_result", None):
    st.success(result)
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
