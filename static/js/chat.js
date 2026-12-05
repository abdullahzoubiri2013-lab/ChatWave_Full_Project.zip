(() => {
  const app = document.getElementById("chat-app");
  if (!app || typeof io === "undefined") return;

  const conversationId = Number(app.dataset.conversationId);
  const currentUserId = Number(app.dataset.currentUserId);
  const messages = document.getElementById("messages");
  const form = document.getElementById("message-form");
  const input = document.getElementById("message-input");
  const status = document.getElementById("socket-status");
  const socket = io();

  function scrollToBottom() {
    messages.scrollTop = messages.scrollHeight;
  }

  function addMessage(message) {
    const row = document.createElement("div");
    row.className = "message-row " + (Number(message.sender_id) === currentUserId ? "mine" : "theirs");

    const bubble = document.createElement("div");
    bubble.className = "bubble";

    const author = document.createElement("div");
    author.className = "message-author";
    author.textContent = Number(message.sender_id) === currentUserId ? "أنت" : message.sender;

    const body = document.createElement("div");
    body.className = "message-body";
    body.textContent = message.body;

    const time = document.createElement("time");
    time.textContent = message.created_at;

    bubble.append(author, body, time);
    row.appendChild(bubble);
    messages.appendChild(row);
    scrollToBottom();
  }

  socket.on("connect", () => {
    status.textContent = "متصل";
    status.classList.add("connected");
    socket.emit("join_conversation", { conversation_id: conversationId });
  });

  socket.on("disconnect", () => {
    status.textContent = "انقطع الاتصال؛ جارٍ إعادة المحاولة...";
    status.classList.remove("connected");
  });

  socket.on("new_message", addMessage);

  socket.on("chat_error", (data) => {
    status.textContent = data.message || "حدث خطأ في المحادثة.";
    status.classList.remove("connected");
  });

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const body = input.value.trim();
    if (!body) return;
    socket.emit("send_message", {
      conversation_id: conversationId,
      body: body
    });
    input.value = "";
    input.focus();
  });

  scrollToBottom();
})();
