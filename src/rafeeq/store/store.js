// The store page: login, the customer's orders, and the chat with Rafeeq.
// Every text from the server or the LLM goes in as text, never as HTML.

const DEMO_CUSTOMERS = [
  // The special cases in data/seed.py. The order is shown first.
  {
    phone: "+201000000004",
    order: 4,
    label: "عميل 4: استرداد كبير محتاج موافقة موظف",
    questions: ["الماوس في طلب رقم 4 وصل مكسور، رجّعولي فلوسي لو سمحتم", "طلبي رقم 64 فين؟"],
  },
  {
    phone: "+201000000002",
    order: 2,
    label: "عميل 2: استرداد صغير من غير موافقة موظف",
    questions: ["الكيبورد في طلب رقم 2 وصل مكسور، رجّعولي فلوسي لو سمحتم", "طلبي رقم 436 فين؟"],
  },
  {
    phone: "+966500000001",
    order: 1,
    label: "عميل 1: طلب متأخر أكتر من أسبوع",
    questions: ["طلبي رقم 1 متأخر، وأبغى أسترد فلوسي", "وين طلبي رقم 1؟"],
  },
  {
    phone: "+966500000003",
    order: 3,
    label: "عميل 3: طلب فات ميعاد استرجاعه بيوم",
    questions: ["أبغى أرجّع القميص اللي في طلب رقم 3", "كم مدة ضمان الراوتر؟"],
  },
];
// The titles of data/kb/policies, for the sources in a reply.
const POLICY_TITLES = {
  "data-requests": "طلبات البيانات الشخصية",
  "delayed-or-lost-shipments": "تأخر الشحنة أو ضياعها",
  "failed-payments": "فشل الدفع",
  invoices: "الفواتير",
  "order-tracking": "تتبع الطلب",
  "payment-methods": "طرق الدفع",
  "privacy-policy": "سياسة الخصوصية",
  "refund-approval": "حد موافقة الموظف",
  "refund-damaged-or-wrong": "المنتج التالف أو الخاطئ",
  "refund-methods-timeline": "طرق ومدة الاسترداد",
  "return-process": "خطوات الاسترجاع",
  "returns-clothing": "استرجاع الملابس",
  "returns-consumables": "المنتجات الاستهلاكية",
  "returns-electronics": "استرجاع الإلكترونيات",
  "returns-general": "سياسة الاسترجاع",
  "shipping-rates-times": "أسعار ومواعيد الشحن",
  "warranty-claims": "مطالبة الضمان",
  "warranty-electronics": "ضمان الإلكترونيات",
};
const TOOL_ACTIVITY = {
  search_policies: "بيدوّر في السياسات",
  get_order_status: "بيشوف حالة الطلب",
  list_customer_orders: "بيجيب طلباتك",
  check_return_eligibility: "بيتأكد إذا كان ينفع يترجع",
  escalate_to_human: "بيحوّلك لموظف",
};
const ORDER_STEPS = ["preparing", "shipped", "delivered"];
const ORDER_STATUS = {
  preparing: "بيتجهّز",
  shipped: "اتشحن",
  delayed: "متأخر",
  delivered: "اتسلّم",
  cancelled: "ملغي",
};
const REFUND_STAMP = {
  pending_approval: "الاسترداد مستني موافقة موظف",
  approved: "اتوافق على الاسترداد",
  rejected: "الاسترداد اترفض",
};
const CONFIRM_BUTTON = {
  create_return: "أؤكد الاسترجاع",
  request_refund: "أؤكد الاسترداد",
  create_ticket: "أؤكد فتح التذكرة",
};
const STAFF_CHECK_MS = 4000;
const LAST_CHECKS = 30; // The LLMs may take about 105 seconds to fail after a decision.
const FOCUS_MS = 4000;
const STAFF_PAGE_PORT = 8501;
const WIDE = window.matchMedia("(min-width: 60.01rem)");

const $ = (id) => document.getElementById(id);
const session = {
  get: (key) => sessionStorage.getItem(key),
  set: (key, value) => sessionStorage.setItem(key, value),
  /** The id is made here, so a reply that never arrives does not lose the chat. */
  startConversation() {
    this.set("conversation", crypto.randomUUID());
  },
};
let stamps = {}; // The last stamps on each product, to animate only a new one.
let staffTimer = null;
let ordersTimer = null;
let shownOrders = ""; // The last answer of /orders, to redraw only what changed.

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

class LoggedOut extends Error {}

async function api(path, { body, token = session.get("token") } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(path, {
    method: body ? "POST" : "GET",
    headers,
    body: body && JSON.stringify(body),
  });
  if (response.status === 401 && token) {
    leave("انتهت مدة الدخول. ادخل تاني، ومحادثتك هترجع زي ما هي.");
    throw new LoggedOut();
  }
  return response;
}

// Login

/** Take everything about the customer off the screen. */
function leave(note = "") {
  clearTimeout(staffTimer);
  clearTimeout(ordersTimer);
  shownOrders = "";
  sessionStorage.removeItem("token");
  stamps = {};
  for (const id of ["orders", "messages", "steps"]) $(id).replaceChildren();
  $("text").value = "";
  showPage(note);
}

function showPage(note = "") {
  const loggedIn = Boolean(session.get("token"));
  $("login").hidden = loggedIn;
  $("orders-section").hidden = !loggedIn;
  $("open-chat").hidden = !loggedIn;
  $("log-out").hidden = $("hello").hidden = !loggedIn;
  $("hello").textContent = loggedIn ? `أهلًا، ${session.get("name")}` : "";
  $("login-note").textContent = note;
  $("code-form").hidden = true;
  if (!loggedIn) openChat(false);
}

$("phone-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const response = await api("/login/code", { body: { phone: $("phone").value } });
  const code = response.ok ? (await response.json()).demo_code : null;
  if (!code) {
    $("login-note").textContent = response.ok
      ? "الكود اتبعت من أقل من دقيقة. استنى شوية وجرّب تاني."
      : "الدخول مقفول دلوقتي. شغّل الـ API بـ DEMO_MODE=1.";
    return;
  }
  $("login-note").textContent = "النسخة دي من غير SMS، فالكود اتكتب هنا بدل ما يوصلك.";
  $("code-form").hidden = false;
  $("code").value = code;
  $("code").focus();
});

$("code-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const body = { phone: $("phone").value, code: $("code").value };
  const response = await api("/login", { body, token: null });
  if (!response.ok) {
    $("login-note").textContent = "الكود غلط أو وقته خلص. اطلب كود جديد.";
    return;
  }
  const { token, name } = await response.json();
  if (session.get("phone") !== body.phone) sessionStorage.clear();
  session.set("phone", body.phone);
  session.set("token", token);
  session.set("name", name);
  await start();
  $("orders-title").focus();
});

$("log-out").addEventListener("click", () => {
  leave();
  sessionStorage.clear();
  location.reload(); // Drops a reply that is still on its way.
});

// Orders

function progress(order) {
  const track = element("ol", "track");
  if (order.status === "cancelled") return element("p", "cancelled", "الطلب ملغي");
  const late = order.status === "delayed";
  const reached = ORDER_STEPS.indexOf(late ? "shipped" : order.status);
  ORDER_STEPS.forEach((step, index) => {
    const isLate = late && step === "shipped";
    const item = element("li", index <= reached ? "done" : "", ORDER_STATUS[isLate ? "delayed" : step]);
    if (isLate) item.classList.add("late");
    if (index === reached) item.setAttribute("aria-current", "step");
    track.append(item);
  });
  return track;
}

function day(iso) {
  const options = { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" };
  return new Date(iso).toLocaleDateString("ar-EG-u-nu-latn", options);
}

function stampsOf(item) {
  const found = [];
  if (item.return_status) found.push(["return", "طلب استرجاع مفتوح"]);
  if (item.refund_status) found.push([item.refund_status, REFUND_STAMP[item.refund_status]]);
  return found;
}

function noteOn(item) {
  if (item.refund_status === "rejected") return `سبب الرفض: ${item.staff_note}`;
  if (item.refund_status === "approved" && item.return_status) {
    return "المبلغ بيتحوّل بعد ما المنتج يوصلنا ونفحصه.";
  }
  return "";
}

function orderCard(order) {
  const card = element("article", "waybill");
  card.id = `order-${order.order_id}`;
  const head = element("div", "waybill-head");
  const title = element("h2", "", `طلب رقم ${order.order_id}`);
  const when = order.delivered_on
    ? `اتسلّم يوم ${day(order.delivered_on)}`
    : `${order.status === "delayed" ? "كان متوقع يوصل" : "التوصيل المتوقع"} ${day(order.expected_delivery)}`;
  head.append(title);
  if (order.status !== "cancelled") head.append(element("span", "", when));
  card.append(head, progress(order));

  let changed = false;
  order.items.forEach((item, index) => {
    const row = element("div", "product");
    const name = element("span", "product-name", item.product);
    if (item.quantity > 1) name.append(element("small", "", ` × ${item.quantity}`));
    row.append(name, element("span", "price", `${item.price_sar} ريال`));
    const marks = element("div", "stamps");
    const key = `${order.order_id}:${index}`;
    const before = stamps[key];
    const now = stampsOf(item);
    stamps[key] = now.map(([, text]) => text);
    for (const [kind, text] of now) {
      const mark = element("span", `stamp ${kind}`, text);
      if (before && !before.includes(text)) {
        mark.classList.add("fresh");
        changed = true;
        announce(`طلب رقم ${order.order_id}: ${text}`);
      }
      marks.append(mark);
    }
    if (now.length) row.append(marks);
    const note = noteOn(item);
    if (note) row.append(element("p", "product-note", note));
    card.append(row);
  });

  const ask = element("button", "quiet ask", "اسأل رفيق عن الطلب ده");
  ask.addEventListener("click", () => {
    openChat(true);
    $("text").value = `بخصوص الطلب رقم ${order.order_id}: `;
  });
  card.append(ask);
  return { card, changed };
}

function pointAt(orderId) {
  const card = $(`order-${orderId}`);
  if (!card) return;
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  card.scrollIntoView({ block: "center", behavior: calm ? "auto" : "smooth" });
  card.classList.add("focus");
  setTimeout(() => card.classList.remove("focus"), FOCUS_MS);
}

/** One failed request must not end the wait for a staff decision. */
function checkOrdersLater() {
  clearTimeout(ordersTimer);
  if (!session.get("token")) return;
  ordersTimer = setTimeout(() => loadOrders().catch(checkOrdersLater), STAFF_CHECK_MS);
}

async function loadOrders() {
  clearTimeout(ordersTimer);
  const response = await api("/orders");
  if (!response.ok) {
    checkOrdersLater();
    shownOrders = "";
    $("orders").replaceChildren(element("p", "", "الطلبات ما اتحمّلتش. اعمل refresh للصفحة."));
    return;
  }
  const answer = await response.text();
  const { today, orders } = JSON.parse(answer);
  const isPending = (order) => order.items.some((i) => i.refund_status === "pending_approval");
  // Also when the customer has moved on to a new conversation.
  if (orders.some(isPending)) checkOrdersLater();
  if (answer === shownOrders) return; // Drawing again would drop the keyboard focus.
  shownOrders = answer;
  $("demo-note").textContent = `متجر تجريبي، والنهارده فيه ${day(today)}`;
  const first = demoCustomer()?.order;
  orders.sort((a, b) => (b.order_id === first) - (a.order_id === first));
  const cards = orders.map(orderCard);
  $("orders").replaceChildren(...cards.map(({ card }) => card));
  const changed = cards.findIndex((card) => card.changed);
  if (changed >= 0) pointAt(orders[changed].order_id);
}

const demoCustomer = () => DEMO_CUSTOMERS.find((c) => c.phone === session.get("phone"));

// Chat

const SOURCE = "(?:[A-Za-z]+(?:[-_][A-Za-z0-9]+)+|invoices)";
const MARKS = new RegExp(`(\\*\\*[^*]+\\*\\*|\\[\\s*${SOURCE}(?:,\\s*${SOURCE})*\\s*\\])`);

/** Bold text and source ids become elements. Everything else stays plain text. */
function fillLine(node, text) {
  for (const part of text.split(MARKS)) {
    if (part.startsWith("**")) node.append(element("strong", "", part.slice(2, -2)));
    else if (MARKS.test(part)) {
      for (const id of part.slice(1, -1).split(",").map((source) => source.trim())) {
        const title = id.startsWith("FAQ-") ? "الأسئلة الشائعة" : POLICY_TITLES[id];
        const cite = element("cite", "", title || id);
        cite.title = id;
        node.append(cite);
      }
    }
    else node.append(part);
  }
}

const cellsOf = (line) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());

/** The chat is too narrow for a table, so each row becomes a small block. */
function fillTable(node, lines) {
  const [header, ...rows] = lines.filter((l) => !/^[\s|:-]+$/.test(l)).map(cellsOf);
  for (const cells of rows) {
    const block = element("span", "row");
    cells.forEach((cell, index) => {
      const line = element("span");
      fillLine(line, header[index] ? `${header[index]}: ${cell}` : cell);
      block.append(line);
    });
    node.append(block);
  }
}

function fillReply(bubble, text) {
  bubble.replaceChildren();
  bubble.dir = directionOf(text);
  // Every second part is a table: lines that start with "|".
  text.split(/((?:^[ \t]*\|.*(?:\n|$))+)/m).forEach((part, index) => {
    if (index % 2) fillTable(bubble, part.trimEnd().split("\n"));
    else fillLine(bubble, part);
  });
}

/** Right to left if there is any Arabic, so "order 4 وصل" does not start on the left. */
const directionOf = (text) => (/[\u0600-\u06FF]/.test(text) ? "rtl" : "ltr");

function announce(text) {
  $("announce").textContent = text;
}

function addMessage(role, text) {
  const bubble = element("div", `message ${role}`);
  if (role === "assistant") fillReply(bubble, text);
  else {
    bubble.dir = directionOf(text);
    bubble.textContent = text;
  }
  $("messages").append(bubble);
  scrollDown();
  return bubble;
}

function scrollDown() {
  $("messages").scrollTop = $("messages").scrollHeight;
}

function clearTransient() {
  for (const node of $("messages").querySelectorAll(".transient")) node.remove();
  const card = $("messages").querySelector(".confirm.waiting");
  if (card) closeCard(card);
}

/** The card stays in the chat, as a receipt of what the customer was asked. */
function closeCard(card) {
  card.classList.remove("waiting");
  card.querySelector(".buttons").remove();
  card.querySelector("small").remove();
}

/** A note that goes away with the next message. */
function showNote(text, className = "activity") {
  const note = element("p", `${className} transient`, text);
  $("messages").append(note);
  scrollDown();
  if (className === "problem") announce(text);
  return note;
}

function hasOpenRequest(orderId) {
  const { orders } = JSON.parse(shownOrders || '{"orders": []}');
  const items = orders.find((order) => order.order_id === orderId)?.items ?? [];
  return items.some((item) => stampsOf(item).some(([kind]) => kind !== "rejected"));
}

function showSuggestions() {
  const box = element("div", "suggestions transient");
  box.append(element("p", "", "أقدر أساعدك في طلباتك والاسترجاع والاسترداد. ابدأ بسؤال:"));
  const { order, questions = [] } = demoCustomer() ?? {};
  // The first question asks for a return or a refund, which works only once.
  for (const text of hasOpenRequest(order) ? questions.slice(1) : questions) {
    const button = element("button", "quiet", text);
    button.addEventListener("click", () => sendMessage(text));
    box.append(button);
  }
  $("messages").append(box);
}

function showConfirmation(action) {
  const box = element("div", "confirm waiting");
  const [title, ...lines] = action.lines;
  const heading = element("h3", "", title);
  heading.tabIndex = -1;
  box.append(heading, ...lines.map((line) => element("p", "", line)));
  const yes = element("button", "main", CONFIRM_BUTTON[action.action]);
  const no = element("button", "quiet", "تراجع");
  const buttons = element("div", "buttons");
  buttons.append(yes, no);
  const hint = element("small", "", "مفيش حاجة هتتعمل قبل ما تأكد. وينفع تكتب «نعم» أو «لا».");
  box.append(buttons, hint);
  const answer = (approved) => {
    closeCard(box);
    box.append(element("p", "answer", approved ? "إنت أكّدت العملية دي" : "إنت اتراجعت"));
    heading.focus({ preventScroll: true });
    send({ confirmation: { action_id: action.action_id, approved } });
  };
  yes.addEventListener("click", () => answer(true));
  no.addEventListener("click", () => answer(false));
  $("messages").append(box);
  scrollDown();
  announce(`${title}. محتاج تأكيدك`);
  heading.focus({ preventScroll: true });
  if (action.order_id) pointAt(action.order_id);
}

function setBusy(busy) {
  $("send").querySelector("button").disabled = busy;
  $("new-chat").disabled = busy;
  $("messages").setAttribute("aria-busy", busy);
}

async function* readEvents(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value.replaceAll("\r\n", "\n");
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop();
    for (const block of blocks) {
      const lines = block.split("\n");
      const field = (name) => lines.find((l) => l.startsWith(name))?.slice(name.length).trim();
      if (field("data:")) yield [field("event:"), JSON.parse(field("data:"))];
    }
  }
}

function sendMessage(text) {
  addMessage("user", text);
  send({ message: text });
}

async function send(input) {
  const isAnswer = Boolean(input.confirmation || $("messages").querySelector(".confirm.waiting"));
  clearTransient();
  clearTimeout(staffTimer);
  setBusy(true);
  const activity = showNote("بيكتب");
  let bubble = null;
  let streamed = "";
  const last = {};
  try {
    const body = { ...input, conversation_id: session.get("conversation") };
    const response = await api("/chat", { body });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    for await (const [event, data] of readEvents(response)) {
      if (event === "tool") activity.textContent = TOOL_ACTIVITY[data.name] || "بيجهّز الطلب";
      if (event === "token") {
        activity.hidden = true;
        bubble ??= addMessage("assistant", "");
        streamed += data.text;
        fillReply(bubble, streamed);
        scrollDown();
      }
      if (event === "error") throw new Error(data.message);
      last[event] = data;
    }
    if (!last.done) throw new Error("the stream ended early");
    if (last.done.reply) {
      bubble ??= addMessage("assistant", "");
      fillReply(bubble, last.done.reply);
    }
    activity.remove();
    await refresh();
    if (bubble) announce(bubble.innerText);
    if (last.confirmation) showConfirmation(last.confirmation);
    if (last.done.status === "awaiting_approval") waitForStaff();
  } catch (error) {
    if (error instanceof LoggedOut) return;
    console.error(error);
    activity.remove();
    await explainFailure(input, isAnswer);
  } finally {
    setBusy(false);
    scrollDown();
  }
}

async function explainFailure(input, isAnswer) {
  if (!isAnswer) {
    $("text").value = input.message;
    showNote("الرد ما وصلش. رسالتك لسه عندك، ابعتها تاني.", "problem");
    return;
  }
  // The action may be saved already, so ask the server instead of asking to repeat it.
  try {
    await refresh();
    await showConversation();
  } catch (error) {
    if (error instanceof LoggedOut) return;
  }
  if (!$("messages").querySelector(".problem")) {
    showNote("الرد ما وصلش. راجع حالة الطلب في الكارت قبل ما تعيد.", "problem");
  }
}

const refresh = () => Promise.all([loadOrders(), loadSteps()]);

async function readConversation() {
  const response = await api(`/chat/${session.get("conversation")}`);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function waitForStaff() {
  clearTransient();
  showNote("الموظف بيرد خلال يوم عمل. أول ما يرد، الصفحة هتتحدّث لوحدها.");
  const conversation = session.get("conversation");
  let checksLeft = LAST_CHECKS;
  const check = async () => {
    let view;
    try {
      view = await readConversation();
      await refresh(); // The order shows the decision before the reply arrives.
    } catch (error) {
      if (error instanceof LoggedOut) return;
      view = { status: "awaiting_approval" }; // No connection: keep trying.
    }
    if (session.get("conversation") !== conversation || !session.get("token")) return;
    if (view.status === "in_progress") checksLeft -= 1;
    const waiting = ["awaiting_approval", "in_progress"].includes(view.status);
    if (waiting && checksLeft > 0) staffTimer = setTimeout(check, STAFF_CHECK_MS);
    else if (view.status === "completed") {
      // Only the new reply, so the receipt of what was confirmed stays.
      clearTransient();
      announce(addMessage("assistant", view.messages.at(-1).text).innerText);
    } else await showConversation(view);
  };
  clearTimeout(staffTimer);
  staffTimer = setTimeout(check, STAFF_CHECK_MS);
}

async function showConversation(view) {
  view ??= await readConversation();
  $("messages").replaceChildren();
  for (const message of view.messages) addMessage(message.role, message.text);
  if (view.notice) addMessage("assistant", view.notice);
  if (view.confirmation) showConfirmation(view.confirmation);
  if (view.status === "awaiting_approval") waitForStaff();
  if (view.status === "in_progress") {
    showNote("آخر رد ما وصلش. اكتب أي رسالة عشان نكمّل، وحالة الطلب عندك في الكارت.", "problem");
  }
}

async function loadSteps() {
  const response = await api(`/chat/${session.get("conversation")}/steps`);
  const demo = response.ok;
  $("toggle-behind").hidden = !demo;
  if (!demo) {
    showBehind(false);
    return;
  }
  const turns = await response.json();
  const empty = element("p", "turn", "ابعت رسالة، وهتشوف هنا كل خطوة رفيق عملها.");
  const sections = turns.map((turn) => {
    const box = element("section", "turn");
    const list = element("ul");
    list.append(...turn.lines.map((line) => element("li", "", line)));
    box.append(element("h3", "", turn.message), list);
    return box;
  });
  $("steps").replaceChildren(...(turns.length ? sections : [empty]));
  $("behind").scrollTop = $("behind").scrollHeight;
}

function showBehind(show) {
  $("behind").hidden = !show;
  $("toggle-behind").setAttribute("aria-pressed", show);
  document.body.classList.toggle("showing-behind", show);
}

function openChat(open) {
  $("chat").hidden = !open;
  $("open-chat").setAttribute("aria-expanded", open);
  document.body.classList.toggle("chatting", open);
  session.set("open", open ? "1" : "");
  if (open) $("text").focus();
  scrollDown();
}

function closeChat() {
  openChat(false);
  $("open-chat").focus();
}

$("open-chat").addEventListener("click", () => openChat(true));
$("close-chat").addEventListener("click", closeChat);
$("chat").addEventListener("keydown", (event) => {
  if (event.key === "Escape") closeChat();
});
$("toggle-behind").addEventListener("click", () => showBehind($("behind").hidden));
$("new-chat").addEventListener("click", async () => {
  clearTimeout(staffTimer);
  session.startConversation();
  $("messages").replaceChildren();
  showSuggestions();
  await refresh();
});
$("send").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = $("text").value.trim();
  if (!text || $("send").querySelector("button").disabled) return;
  $("text").value = "";
  sendMessage(text);
});
$("text").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("send").requestSubmit();
  }
});

async function start() {
  const wasOpen = session.get("open");
  showPage();
  if (!session.get("token")) return;
  if (!session.get("conversation")) session.startConversation();
  showBehind(WIDE.matches);
  if (wasOpen) openChat(true);
  await refresh();
  await showConversation();
  if (!$("messages").children.length) showSuggestions();
}

for (const { phone, label } of DEMO_CUSTOMERS) {
  const option = element("option", "", label);
  option.value = phone;
  $("phone").append(option);
}
window.addEventListener("unhandledrejection", (event) => {
  if (event.reason instanceof LoggedOut) {
    event.preventDefault(); // The login page is up.
    return;
  }
  shownOrders = "";
  $(session.get("token") ? "orders" : "login-note").textContent =
    "مفيش اتصال بالسيرفر. اعمل refresh للصفحة بعد شوية.";
});
$("staff-page").href = `http://${location.hostname}:${STAFF_PAGE_PORT}`;
start();
