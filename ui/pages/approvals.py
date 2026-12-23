"""Staff page: approve or reject the refunds above the limit."""

import httpx
import streamlit as st

from ui.api_client import decide_refund, pending_refunds
from ui.labels import REASONS

st.set_page_config(page_title="موافقات رفيق", page_icon="✅")
st.title("طلبات استرداد مستنية موافقة")

with st.sidebar:
    staff = st.text_input("اسم الموظف", max_chars=40)
    # The page never fills the key in by itself: the customer chat runs in the
    # same demo app, and anyone who opens it can open this page too.
    staff_key = st.text_input("مفتاح الموظفين", type="password")
    st.button("تحديث")

if not staff or not staff_key:
    st.info("اكتب اسمك ومفتاح الموظفين (STAFF_API_KEY في ملف .env).")
    st.stop()

try:
    refunds = pending_refunds(staff_key)
except httpx.HTTPStatusError as error:
    if error.response.status_code != 401:
        raise
    st.error("المفتاح غلط.")
    st.stop()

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
            decision = {"approved": approved, "staff": staff, "note": note or None}
            response = decide_refund(staff_key, refund_id, decision)
            if response.status_code == 409:
                text = "موظف تاني رد على الطلب ده قبلك."
            else:
                response.raise_for_status()
                text = f"اتسجّل القرار على الاسترداد رقم {refund_id}."
            st.session_state.last_result = text
            st.rerun()
