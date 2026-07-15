(() => {
  const $ = (id) => document.getElementById(id);

  // Heartbeat / reconnect tuning — keep well under typical proxy idle
  // timeouts (Tailscale Funnel, mobile carriers often ~30–60s).
  const HEARTBEAT_MS = 15000;
  const PONG_TIMEOUT_MS = 12000;
  const RECONNECT_BASE_MS = 1000;
  const RECONNECT_MAX_MS = 20000;

  // localStorage keys (migrate from old ToolRemoteAI trai_* keys)
  (function migrateStorageKeys() {
    const map = [
      ["trai_token", "drai_token"],
      ["trai_client_id", "drai_client_id"],
      ["trai_cwd", "drai_cwd"],
      ["trai_conv_id", "drai_conv_id"],
    ];
    for (const [oldK, newK] of map) {
      try {
        if (!localStorage.getItem(newK) && localStorage.getItem(oldK)) {
          localStorage.setItem(newK, localStorage.getItem(oldK));
        }
      } catch (_) {}
    }
  })();

  const store = {
    get token() { return localStorage.getItem("drai_token") || ""; },
    set token(v) { localStorage.setItem("drai_token", v || ""); },
    get clientId() {
      let id = localStorage.getItem("drai_client_id");
      if (!id) {
        id = "web-" + Math.random().toString(36).slice(2, 10);
        localStorage.setItem("drai_client_id", id);
      }
      return id;
    },
    set clientId(v) { localStorage.setItem("drai_client_id", v || "web-default"); },
    get cwd() { return localStorage.getItem("drai_cwd") || ""; },
    set cwd(v) { localStorage.setItem("drai_cwd", v || ""); },
    get conversationId() { return localStorage.getItem("drai_conv_id") || ""; },
    set conversationId(v) {
      if (v) localStorage.setItem("drai_conv_id", v);
      else localStorage.removeItem("drai_conv_id");
    },
  };

  let ws = null;
  let busy = false;
  let streamEl = null;
  let intentionalClose = false;
  let reconnectTimer = null;
  let reconnectAttempt = 0;
  let heartbeatTimer = null;
  let pongTimer = null;
  let lastPongAt = 0;
  let connectGeneration = 0;
  let defaultHostCwd = "";
  let folderBrowsePath = "";
  let folderSelectedPath = "";

  const loginPanel = $("loginPanel");
  const chatPanel = $("chatPanel");
  const messages = $("messages");
  const activity = $("activity");
  const statusLine = $("statusLine");
  const input = $("input");
  const btnSend = $("btnSend");
  const loginError = $("loginError");
  const cwdLabel = $("cwdLabel");
  const folderDialog = $("folderDialog");
  const folderList = $("folderList");
  const folderPathEl = $("folderPath");
  const folderPathInput = $("folderPathInput");
  const folderError = $("folderError");
  const btnFolderUse = $("btnFolderUse");

  function setStatus(text, ok) {
    statusLine.textContent = text;
    statusLine.style.color = ok ? "var(--accent)" : "var(--muted)";
  }

  function shortPath(p) {
    if (!p) return "";
    const s = String(p);
    if (s.length <= 42) return s;
    return "…" + s.slice(-40);
  }

  function effectiveCwd() {
    return store.cwd || defaultHostCwd || "";
  }

  function updateCwdLabel() {
    if (!cwdLabel) return;
    const cwd = effectiveCwd();
    cwdLabel.textContent = cwd
      ? "Workspace: " + cwd
      : "Workspace: (mặc định host)";
    cwdLabel.title = cwd || "Chạm để chọn thư mục trên PC";
  }

  function authHeaders(json) {
    const h = { Authorization: `Bearer ${store.token}` };
    if (json) h["Content-Type"] = "application/json";
    return h;
  }

  function setFolderError(msg) {
    if (!folderError) return;
    if (!msg) {
      folderError.textContent = "";
      folderError.classList.add("hidden");
      return;
    }
    folderError.textContent = msg;
    folderError.classList.remove("hidden");
  }

  function makeFolderItem(entry, { disabled = false } = {}) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "folder-item " + (entry.type || "dir");
    btn.setAttribute("role", "listitem");
    const icon =
      entry.type === "drive"
        ? "💾"
        : entry.type === "special"
          ? "⭐"
          : entry.type === "file"
            ? "📄"
            : "📁";
    btn.innerHTML =
      `<span class="fi-icon">${icon}</span>` +
      `<span class="fi-name"></span>`;
    btn.querySelector(".fi-name").textContent = entry.name;
    if (disabled || entry.type === "file") {
      btn.classList.add("file");
      btn.disabled = true;
      return btn;
    }
    btn.addEventListener("click", () => {
      loadFolder(entry.path);
    });
    return btn;
  }

  function renderFolderView(data) {
    folderBrowsePath = data.path || "";
    folderSelectedPath = data.is_root ? "" : data.path || "";
    if (folderPathEl) {
      folderPathEl.textContent = data.is_root
        ? "Ổ đĩa & thư mục nhanh trên PC"
        : data.path || "—";
    }
    if (folderPathInput) {
      folderPathInput.value = data.is_root ? "" : data.path || "";
    }
    btnFolderUse.disabled = !folderSelectedPath;
    setFolderError(data.error || "");

    folderList.innerHTML = "";

    if (data.is_root) {
      if (data.specials && data.specials.length) {
        const sec = document.createElement("div");
        sec.className = "folder-section";
        sec.textContent = "Thư mục thường dùng";
        folderList.appendChild(sec);
        data.specials.forEach((e) => folderList.appendChild(makeFolderItem(e)));
      }
      if (data.drives && data.drives.length) {
        const sec = document.createElement("div");
        sec.className = "folder-section";
        sec.textContent = "Ổ đĩa";
        folderList.appendChild(sec);
        data.drives.forEach((e) => folderList.appendChild(makeFolderItem(e)));
      }
      if (
        (!data.drives || !data.drives.length) &&
        (!data.specials || !data.specials.length)
      ) {
        const empty = document.createElement("div");
        empty.className = "folder-empty";
        empty.textContent = "Không thấy ổ đĩa nào.";
        folderList.appendChild(empty);
      }
      return;
    }

    const entries = data.entries || [];
    if (!entries.length && !data.error) {
      const empty = document.createElement("div");
      empty.className = "folder-empty";
      empty.textContent = "Thư mục trống (hoặc không có quyền xem).";
      folderList.appendChild(empty);
      return;
    }
    entries.forEach((e) => {
      folderList.appendChild(makeFolderItem(e, { disabled: e.type === "file" }));
    });
  }

  async function loadFolder(path) {
    if (!store.token) return;
    folderList.innerHTML = '<div class="folder-empty">Đang tải…</div>';
    setFolderError("");
    try {
      const q = new URLSearchParams();
      if (path != null && path !== "") q.set("path", path);
      const res = await fetch("/api/fs/browse?" + q.toString(), {
        headers: authHeaders(),
      });
      if (!res.ok) {
        const t = await res.text();
        throw new Error(t || "HTTP " + res.status);
      }
      const data = await res.json();
      renderFolderView(data);
    } catch (e) {
      folderList.innerHTML = "";
      setFolderError(e.message || "Không tải được danh sách thư mục");
    }
  }

  function openFolderPicker(startPath) {
    if (!store.token) return;
    if (folderDialog && typeof folderDialog.showModal === "function") {
      folderDialog.showModal();
    }
    const start =
      startPath != null
        ? startPath
        : store.cwd || defaultHostCwd || "";
    loadFolder(start || "");
  }

  async function applyWorkspace(path, { reconnect = true } = {}) {
    const target = (path || "").trim();
    if (!target) {
      store.cwd = "";
      updateCwdLabel();
      addMessage("system", "Workspace: dùng mặc định host.");
      if (reconnect && store.token && !chatPanel.classList.contains("hidden")) {
        reconnectAttempt = 0;
        connect();
      }
      return true;
    }
    try {
      const res = await fetch("/api/workspace", {
        method: "POST",
        headers: authHeaders(true),
        body: JSON.stringify({
          path: target,
          conversation_id: store.conversationId || null,
          client_id: store.clientId,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const detail = data.detail || data.error || "Không đặt được workspace";
        throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
      }
      store.cwd = data.cwd || target;
      if (data.conversation_id) store.conversationId = data.conversation_id;
      updateCwdLabel();
      addMessage(
        "system",
        "Đã chuyển workspace → " + store.cwd +
          "\nSession agent sẽ bắt đầu mới trong folder này (không resume project cũ)."
      );
      if (reconnect && store.token && !chatPanel.classList.contains("hidden")) {
        reconnectAttempt = 0;
        connect();
      }
      return true;
    } catch (e) {
      addMessage("system", "⚠️ " + (e.message || e));
      return false;
    }
  }

  function showChat(show) {
    loginPanel.classList.toggle("hidden", show);
    chatPanel.classList.toggle("hidden", !show);
  }

  function addMessage(role, text, { streaming = false } = {}) {
    const el = document.createElement("div");
    el.className = `msg ${role}` + (streaming ? " streaming" : "");
    const roleLabel = role === "user" ? "Bạn" : role === "assistant" ? "Grok Agent" : "Hệ thống";
    el.innerHTML = `<span class="role">${roleLabel}</span>`;
    const body = document.createElement("div");
    body.className = "body";
    body.textContent = text || "";
    el.appendChild(body);
    messages.appendChild(el);
    messages.scrollTop = messages.scrollHeight;
    return el;
  }

  function setActivity(text) {
    if (!text) {
      activity.classList.add("hidden");
      activity.textContent = "";
      return;
    }
    activity.classList.remove("hidden");
    activity.textContent = text;
  }

  function setBusy(v) {
    busy = v;
    btnSend.disabled = v || !input.value.trim();
    input.disabled = v;
  }

  function wsUrl() {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const params = new URLSearchParams({
      token: store.token,
      client_id: store.clientId,
    });
    if (store.conversationId) params.set("conversation_id", store.conversationId);
    if (store.cwd) params.set("cwd", store.cwd);
    return `${proto}//${location.host}/ws/chat?${params.toString()}`;
  }

  function clearHeartbeat() {
    if (heartbeatTimer) {
      clearInterval(heartbeatTimer);
      heartbeatTimer = null;
    }
    if (pongTimer) {
      clearTimeout(pongTimer);
      pongTimer = null;
    }
  }

  function clearReconnect() {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  }

  function stopWs({ intentional = false } = {}) {
    intentionalClose = intentional;
    clearHeartbeat();
    clearReconnect();
    if (ws) {
      try {
        ws.onopen = null;
        ws.onclose = null;
        ws.onerror = null;
        ws.onmessage = null;
        ws.close();
      } catch (_) {}
      ws = null;
    }
  }

  function scheduleReconnect(reason) {
    if (intentionalClose || !store.token) return;
    if (chatPanel.classList.contains("hidden")) return;
    if (reconnectTimer) return;

    const delay = Math.min(
      RECONNECT_MAX_MS,
      RECONNECT_BASE_MS * Math.pow(1.7, reconnectAttempt)
    );
    const jitter = Math.floor(Math.random() * 400);
    reconnectAttempt += 1;
    setStatus(`mất kết nối · thử lại sau ${Math.round((delay + jitter) / 1000)}s…`, false);
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      if (intentionalClose || !store.token) return;
      if (chatPanel.classList.contains("hidden")) return;
      // Skip if already open / connecting
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
        return;
      }
      connect();
    }, delay + jitter);
  }

  function startHeartbeat(generation) {
    clearHeartbeat();
    lastPongAt = Date.now();
    heartbeatTimer = setInterval(() => {
      if (generation !== connectGeneration) return;
      if (!ws || ws.readyState !== WebSocket.OPEN) return;
      // Tab hidden: browsers throttle timers; rely on server keepalive +
      // visibilitychange reconnect instead of forcing dead detection.
      if (document.hidden) return;
      try {
        ws.send(JSON.stringify({ type: "ping", t: Date.now() }));
      } catch (_) {
        scheduleReconnect("ping-send-failed");
        return;
      }
      if (pongTimer) clearTimeout(pongTimer);
      pongTimer = setTimeout(() => {
        if (generation !== connectGeneration) return;
        if (document.hidden) return;
        // No pong in time → force close so onclose reconnects
        if (Date.now() - lastPongAt > PONG_TIMEOUT_MS) {
          setStatus("mất heartbeat…", false);
          try { ws && ws.close(); } catch (_) {}
        }
      }, PONG_TIMEOUT_MS);
    }, HEARTBEAT_MS);
  }

  function connect() {
    if (!store.token) return;

    clearReconnect();
    clearHeartbeat();
    intentionalClose = false;
    const generation = ++connectGeneration;

    if (ws) {
      try {
        ws.onopen = null;
        ws.onclose = null;
        ws.onerror = null;
        ws.onmessage = null;
        ws.close();
      } catch (_) {}
      ws = null;
    }

    setStatus(reconnectAttempt > 0 ? "đang kết nối lại…" : "đang kết nối…", false);

    let socket;
    try {
      socket = new WebSocket(wsUrl());
    } catch (e) {
      setStatus("không tạo được websocket", false);
      scheduleReconnect("construct-failed");
      return;
    }
    ws = socket;

    socket.onopen = () => {
      if (generation !== connectGeneration || ws !== socket) return;
      reconnectAttempt = 0;
      lastPongAt = Date.now();
      setStatus("đã kết nối", true);
      startHeartbeat(generation);
    };

    socket.onclose = (ev) => {
      if (generation !== connectGeneration) return;
      clearHeartbeat();
      if (ws === socket) ws = null;

      if (ev.code === 4401) {
        setStatus("token sai / unauthorized", false);
        setBusy(false);
        streamEl = null;
        showChat(false);
        loginError.textContent = "Token không hợp lệ.";
        loginError.classList.add("error");
        return;
      }

      if (intentionalClose) {
        setStatus("đã ngắt", false);
        return;
      }

      // If we were mid-stream, mark UI recoverable
      if (busy) {
        setActivity("Mất kết nối — đang khôi phục…");
      }
      setBusy(false);
      streamEl = null;
      scheduleReconnect("close");
    };

    socket.onerror = () => {
      if (generation !== connectGeneration || ws !== socket) return;
      setStatus("lỗi websocket", false);
    };

    socket.onmessage = (ev) => {
      if (generation !== connectGeneration || ws !== socket) return;
      let data;
      try { data = JSON.parse(ev.data); } catch { return; }
      handleEvent(data);
    };
  }

  function handleEvent(data) {
    const type = data.type;

    if (type === "pong") {
      lastPongAt = Date.now();
      if (pongTimer) {
        clearTimeout(pongTimer);
        pongTimer = null;
      }
      return;
    }

    if (type === "ready") {
      if (data.cwd) defaultHostCwd = data.cwd;
      updateCwdLabel();
      const show = shortPath(effectiveCwd() || data.cwd || "?");
      setStatus(
        `online · ${show} · yolo ${data.yolo ? "on" : "off"}`,
        true
      );
      return;
    }

    if (type === "job_start") {
      if (data.conversation_id) store.conversationId = data.conversation_id;
      if (data.cwd) {
        store.cwd = data.cwd;
        updateCwdLabel();
      }
      streamEl = addMessage("assistant", "", { streaming: true });
      const where = data.cwd ? shortPath(data.cwd) : "…";
      setActivity(
        data.fresh_session
          ? `Agent (session mới) · ${where}`
          : `Agent đang chạy · ${where}`
      );
      setBusy(true);
      return;
    }

    if (type === "text" && streamEl) {
      const body = streamEl.querySelector(".body");
      body.textContent += data.data || "";
      messages.scrollTop = messages.scrollHeight;
      return;
    }

    if (type === "thought") {
      setActivity("Thinking…");
      return;
    }

    if (type === "tool") {
      setActivity("Tool: " + (data.data || "…"));
      return;
    }

    if (type === "status") {
      if (data.data && data.data !== "running") setActivity(String(data.data));
      return;
    }

    if (type === "error") {
      if (streamEl) {
        streamEl.classList.remove("streaming");
        const body = streamEl.querySelector(".body");
        if (!body.textContent) body.textContent = "⚠️ " + (data.data || "error");
        streamEl = null;
      } else {
        addMessage("system", "⚠️ " + (data.data || "error"));
      }
      setActivity("");
      setBusy(false);
      return;
    }

    if (type === "end" || type === "job_done") {
      if (streamEl) {
        streamEl.classList.remove("streaming");
        const body = streamEl.querySelector(".body");
        if (!body.textContent && data.text) body.textContent = data.text;
        if (!body.textContent) body.textContent = "(empty response)";
        streamEl = null;
      }
      if (data.conversation_id) store.conversationId = data.conversation_id;
      setActivity("");
      setBusy(false);
      return;
    }

    if (type === "reset_ok") {
      messages.innerHTML = "";
      if (data.conversation_id) store.conversationId = data.conversation_id;
      addMessage("system", "Đã reset hội thoại.");
      setBusy(false);
      return;
    }
  }

  function sendMessage() {
    const text = input.value.trim();
    if (!text || busy) return;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      setStatus("chưa kết nối — đang thử lại…", false);
      scheduleReconnect("send-while-down");
      return;
    }
    addMessage("user", text);
    const payload = {
      type: "chat",
      message: text,
      client_id: store.clientId,
    };
    if (store.conversationId) payload.conversation_id = store.conversationId;
    if (store.cwd) payload.cwd = store.cwd;
    try {
      ws.send(JSON.stringify(payload));
    } catch (_) {
      addMessage("system", "⚠️ Gửi thất bại — mất kết nối, đang kết nối lại…");
      scheduleReconnect("send-failed");
      return;
    }
    input.value = "";
    input.style.height = "auto";
    btnSend.disabled = true;
  }

  async function verifyToken(token) {
    const res = await fetch("/api/me", {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) throw new Error("Token không hợp lệ");
    return res.json();
  }

  // --- UI wiring ---
  $("btnLogin").addEventListener("click", async () => {
    const token = $("tokenInput").value.trim();
    loginError.textContent = "";
    loginError.classList.remove("error");
    if (!token) {
      loginError.textContent = "Nhập token.";
      loginError.classList.add("error");
      return;
    }
    try {
      const me = await verifyToken(token);
      store.token = token;
      if (me && me.cwd) defaultHostCwd = me.cwd;
      reconnectAttempt = 0;
      showChat(true);
      updateCwdLabel();
      connect();
      if (!messages.childElementCount) {
        addMessage(
          "system",
          "Đã đăng nhập. Dùng 📁 hoặc thanh thư mục để chọn ổ/folder trên PC."
        );
      }
    } catch (e) {
      loginError.textContent = e.message || "Lỗi đăng nhập";
      loginError.classList.add("error");
    }
  });

  $("tokenInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") $("btnLogin").click();
  });

  $("composer").addEventListener("submit", (e) => {
    e.preventDefault();
    sendMessage();
  });

  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 160) + "px";
    btnSend.disabled = busy || !input.value.trim();
  });

  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });

  $("btnNew").addEventListener("click", () => {
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      setStatus("chưa kết nối", false);
      scheduleReconnect("reset-while-down");
      return;
    }
    store.conversationId = "";
    ws.send(JSON.stringify({ type: "reset" }));
  });

  function openFolderFromUi() {
    openFolderPicker(store.cwd || defaultHostCwd || "");
  }

  $("btnFolder").addEventListener("click", openFolderFromUi);
  $("cwdBar").addEventListener("click", openFolderFromUi);

  $("btnFolderClose").addEventListener("click", () => {
    if (folderDialog.open) folderDialog.close();
  });

  $("btnFolderRoots").addEventListener("click", () => loadFolder(""));

  $("btnFolderUp").addEventListener("click", () => {
    if (!folderBrowsePath) {
      loadFolder("");
      return;
    }
    // Ask server for parent via current path; roots if already at drive root
    fetch("/api/fs/browse?" + new URLSearchParams({ path: folderBrowsePath }), {
      headers: authHeaders(),
    })
      .then((r) => r.json())
      .then((data) => {
        if (data.parent === "" || data.parent == null) loadFolder("");
        else loadFolder(data.parent);
      })
      .catch(() => loadFolder(""));
  });

  $("btnFolderGo").addEventListener("click", () => {
    const p = (folderPathInput.value || "").trim();
    loadFolder(p || "");
  });

  folderPathInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      $("btnFolderGo").click();
    }
  });

  $("btnFolderUse").addEventListener("click", async () => {
    if (!folderSelectedPath) return;
    btnFolderUse.disabled = true;
    const ok = await applyWorkspace(folderSelectedPath);
    if (ok && folderDialog.open) folderDialog.close();
    else btnFolderUse.disabled = !folderSelectedPath;
  });

  $("btnSettings").addEventListener("click", () => {
    $("clientIdInput").value = store.clientId;
    $("cwdInput").value = store.cwd;
    $("settingsDialog").showModal();
  });

  $("btnBrowseFromSettings").addEventListener("click", () => {
    if ($("settingsDialog").open) $("settingsDialog").close();
    openFolderFromUi();
  });

  $("settingsDialog").querySelector("form").addEventListener("submit", async (e) => {
    store.clientId = $("clientIdInput").value.trim() || store.clientId;
    const typed = $("cwdInput").value.trim();
    if (typed !== store.cwd) {
      e.preventDefault();
      const ok = await applyWorkspace(typed);
      if (ok && $("settingsDialog").open) $("settingsDialog").close();
      return;
    }
    updateCwdLabel();
    if (store.token && !chatPanel.classList.contains("hidden")) {
      reconnectAttempt = 0;
      connect();
    }
  });

  $("btnLogout").addEventListener("click", () => {
    store.token = "";
    store.conversationId = "";
    stopWs({ intentional: true });
    setBusy(false);
    streamEl = null;
    showChat(false);
    if ($("settingsDialog").open) $("settingsDialog").close();
    if (folderDialog.open) folderDialog.close();
    $("tokenInput").value = "";
    setStatus("chưa kết nối", false);
    updateCwdLabel();
  });

  // Resume when phone tab wakes / network returns
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    if (!store.token || chatPanel.classList.contains("hidden")) return;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      reconnectAttempt = 0;
      connect();
      return;
    }
    // Nudge immediately after wake
    try {
      ws.send(JSON.stringify({ type: "ping", t: Date.now(), wake: true }));
    } catch (_) {
      scheduleReconnect("wake-ping-failed");
    }
  });

  window.addEventListener("online", () => {
    if (!store.token || chatPanel.classList.contains("hidden")) return;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      reconnectAttempt = 0;
      connect();
    }
  });

  // Boot — QR deep links:
  //   preferred: https://host/j/JOINCODE   (short, reliable scan)
  //   legacy:    https://host/?token=... or ?c=...
  function consumeQueryAuth() {
    let fromQr = false;

    // 1) Path join code: /j/ABC12XYZ
    const pathMatch = location.pathname.match(/^\/j\/([A-Za-z0-9_-]+)\/?$/);
    if (pathMatch) {
      store.token = pathMatch[1].toUpperCase();
      fromQr = true;
      try {
        history.replaceState({}, "", "/");
      } catch (_) {}
    }

    // 2) Query params
    const params = new URLSearchParams(location.search);
    const qToken = (params.get("token") || params.get("t") || params.get("c") || "").trim();
    if (qToken) {
      store.token = qToken;
      fromQr = true;
      params.delete("token");
      params.delete("t");
      params.delete("c");
      const qs = params.toString();
      const clean = "/" + (qs ? `?${qs}` : "") + location.hash;
      try {
        history.replaceState({}, "", clean);
      } catch (_) {}
    }

    return fromQr;
  }

  async function tryAutoLogin() {
    const fromQr = consumeQueryAuth();
    if (!store.token) {
      showChat(false);
      updateCwdLabel();
      return;
    }
    $("tokenInput").value = store.token;
    try {
      const me = await verifyToken(store.token);
      if (me && me.cwd) defaultHostCwd = me.cwd;
      showChat(true);
      updateCwdLabel();
      connect();
      if (fromQr && !messages.childElementCount) {
        addMessage(
          "system",
          "Đã vào qua QR. Dùng 📁 để chọn folder/ổ đĩa trên PC."
        );
      }
    } catch (err) {
      console.error("auto-login failed", err);
      store.token = "";
      $("tokenInput").value = "";
      showChat(false);
      if (fromQr) {
        loginError.textContent =
          "Mã QR không hợp lệ hoặc host đã đổi mã. Mở lại app Host → quét QR mới (hoặc gõ token thủ công).";
        loginError.classList.add("error");
      }
    }
  }

  tryAutoLogin().catch((e) => {
    console.error(e);
    showChat(false);
    loginError.textContent = "Lỗi khởi động UI: " + (e && e.message ? e.message : e);
    loginError.classList.add("error");
  });
})();
