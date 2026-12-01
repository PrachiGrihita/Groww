/* Groww Facts — chat UI
   Facts-only. No advice. No PII. No client-side storage. */

(function () {
  "use strict";

  const $ = (selector, root) => (root || document).querySelector(selector);
  const messagesEl = $("#messages");
  const scrollEl = $("#chat-scroll");
  const mainEl = $(".main");
  const welcomeEl = $("#welcome");
  const form = $("#composer");
  const input = $("#message-input");
  const sendBtn = $("#send-btn");
  const clearBtn = $("#clear-btn");
  const menuBtn = $("#menu-btn");
  const sidebar = $(".sidebar");
  const healthDot = $("#health-dot");
  const healthText = $("#health-text");
  const toastEl = $("#toast");
  const template = $("#message-template");

  const ASSISTANT_AVATAR =
    '<svg viewBox="0 0 40 40" width="18" height="18" aria-hidden="true">' +
    '<path d="M9 30c6-13 15-17 23-17-1.7 10-8 17.6-19.5 19" fill="none" stroke="#fff" stroke-width="3.4" stroke-linecap="round"/></svg>';

  const STAGE_LABELS = {
    loading: "Loading",
    chunking: "Chunking",
    embedding: "Embedding",
    retrieval: "Retrieval",
    guards: "Guards",
    answer: "Answer",
  };

  let busy = false;
  let toastTimer = null;

  /* ---------------------------------------------------------------- */
  /* Helpers                                                          */
  /* ---------------------------------------------------------------- */

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function prettyUrl(url) {
    return String(url || "").replace(/^https?:\/\//, "").replace(/\/$/, "");
  }

  function scrollToBottom(behavior) {
    requestAnimationFrame(function () {
      scrollEl.scrollTo({ top: scrollEl.scrollHeight, behavior: behavior || "smooth" });
    });
  }

  function showToast(message, isError) {
    toastEl.textContent = message;
    toastEl.classList.toggle("error", !!isError);
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      toastEl.classList.remove("show");
    }, 4200);
  }

  function setBusy(value) {
    busy = value;
    sendBtn.disabled = value;
    input.disabled = value;
  }

  function looksLikePII(text) {
    var patterns = [
      /\b[A-Z]{5}[0-9]{4}[A-Z]\b/,                                   // PAN
      /\b\d{4}\s?\d{4}\s?\d{4}\b/,                                   // Aadhaar
      /\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b/,          // email
      /(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)/,                      // phone
      /\b[A-Z]{4}0[A-Z0-9]{6}\b/,                                    // IFSC
      /\b(?:otp|one[\s-]?time[\s-]?password)\b[\s:is-]*\d{4,8}\b/i,  // OTP
      /\b(?:a\/c|account|acct)\s*(?:no\.?|number|#)?\s*[:\-]?\s*\d{8,18}\b/i,
    ];
    return patterns.some(function (pattern) { return pattern.test(text); });
  }

  /* ---------------------------------------------------------------- */
  /* Rendering                                                        */
  /* ---------------------------------------------------------------- */

  function startChatView() {
    mainEl.classList.add("has-messages");
    welcomeEl.setAttribute("aria-hidden", "true");
  }

  function makeAvatar(kind) {
    var avatar = document.createElement("div");
    avatar.className = "avatar";
    avatar.setAttribute("aria-hidden", "true");
    if (kind === "user") {
      avatar.textContent = "Y";
    } else {
      avatar.innerHTML = ASSISTANT_AVATAR;
    }
    return avatar;
  }

  function appendUserMessage(text) {
    var article = document.createElement("article");
    article.className = "message user";
    article.appendChild(makeAvatar("user"));

    var body = document.createElement("div");
    body.className = "message-body";

    var meta = document.createElement("div");
    meta.className = "message-meta";
    meta.innerHTML = '<span class="message-author">You</span>';

    var content = document.createElement("div");
    content.className = "message-content";
    content.textContent = text;

    body.appendChild(meta);
    body.appendChild(content);
    article.appendChild(body);
    messagesEl.appendChild(article);
  }

  function stageValue(stage, key, data) {
    if (!data) return "—";
    switch (key) {
      case "loading":
        return "<b>" + escapeHtml(data.pages || 0) + "</b> official pages" +
          (data.mode ? " · " + escapeHtml(data.mode) : "");
      case "chunking":
        return "<b>" + escapeHtml(data.chunks || 0) + "</b> chunks stored";
      case "embedding":
        return escapeHtml(data.model || "all-MiniLM-L6-v2") +
          " · " + escapeHtml(data.dim || 384) + "-d";
      case "retrieval":
        if (data.skipped) return "Skipped (" + escapeHtml(data.reason || "greeting") + ")";
        return escapeHtml(data.intent || "general") +
          (data.scheme ? "<br><span>" + escapeHtml(data.scheme) + "</span>" : "") +
          (typeof data.top_k === "number" ? " · top " + data.top_k : "");
      case "guards":
        return data.passed
          ? "Passed · facts-only"
          : "Blocked · " + escapeHtml((data.flags || []).join(", ") || "guard");
      case "answer":
        return data.llm_used ? "Groq · grounded" : "Extractive · grounded";
      default:
        return "—";
    }
  }

  function renderTrace(container, pipeline) {
    if (!pipeline) return;
    var grid = $(".trace-grid", container);
    grid.innerHTML = "";
    Object.keys(STAGE_LABELS).forEach(function (key) {
      var data = pipeline[key];
      var card = document.createElement("div");
      card.className = "trace-stage";
      card.innerHTML =
        '<div class="trace-stage-label">' + escapeHtml(STAGE_LABELS[key]) + "</div>" +
        '<div class="trace-stage-value">' + stageValue(key, key, data || {}) + "</div>";
      grid.appendChild(card);
    });
    if (pipeline.total_ms != null) {
      var total = document.createElement("div");
      total.className = "trace-stage";
      total.innerHTML =
        '<div class="trace-stage-label">Total</div>' +
        '<div class="trace-stage-value"><b>' + escapeHtml(pipeline.total_ms) + "</b> ms</div>";
      grid.appendChild(total);
    }
  }

  function renderCitation(container, data) {
    var cit = $(".citation", container);
    if (!data.source_url) {
      cit.remove();
      return;
    }
    cit.href = data.source_url;
    cit.target = "_blank";
    cit.rel = "noopener noreferrer";
    cit.setAttribute("aria-label", "Source: " + (data.source_title || "Groww") + " (opens in a new tab)");
    cit.innerHTML =
      '<span class="citation-icon" aria-hidden="true">G</span>' +
      '<span class="citation-text">' +
      '<span class="citation-title">' + escapeHtml(data.source_title || "Official Groww page") + "</span>" +
      '<span class="citation-url">' + escapeHtml(prettyUrl(data.source_url)) + "</span>" +
      "</span>" +
      '<span class="citation-open" aria-hidden="true">↗</span>';
  }

  function appendAssistantMessage(data) {
    var node = template.content.firstElementChild.cloneNode(true);
    node.classList.add("assistant");
    if (data.refused) {
      node.dataset.refusal = data.refusal_type || "scope";
    }

    node.querySelector(".avatar").innerHTML = ASSISTANT_AVATAR;

    var author = node.querySelector(".message-author");
    author.textContent = "Groww Facts";

    var tag = node.querySelector(".message-tag");
    if (data.refused) {
      tag.textContent = data.refusal_type === "pii" ? "PII protected" : "Facts only";
      tag.classList.add(data.refusal_type === "pii" ? "pii" : "advice");
    } else {
      tag.textContent = "Cited answer";
    }

    node.querySelector(".message-content").textContent = data.answer || "";

    var body = node.querySelector(".message-body");
    renderCitation(body, data);

    var foot = node.querySelector(".message-foot");
    foot.innerHTML =
      '<span>Last updated from sources: ' + escapeHtml(data.last_updated || "—") + "</span>" +
      '<span class="dot"></span>' +
      '<span>' + (data.refused ? "No advice given" : "1 official source") + "</span>" +
      (data.llm_used ? '<span class="dot"></span><span>Groq · grounded</span>' : "");

    renderTrace(body, data.pipeline);

    messagesEl.appendChild(node);
    scrollToBottom();
  }

  function appendTyping() {
    var article = document.createElement("article");
    article.className = "message assistant typing";
    article.id = "typing-indicator";
    article.appendChild(makeAvatar("assistant"));

    var body = document.createElement("div");
    body.className = "message-body";
    body.innerHTML =
      '<span class="typing-text">Checking the official Groww pages</span>' +
      '<span class="typing-dots" aria-hidden="true"><span></span><span></span><span></span></span>';
    article.appendChild(body);
    messagesEl.appendChild(article);
    scrollToBottom();
  }

  function removeTyping() {
    var typing = $("#typing-indicator");
    if (typing) typing.remove();
  }

  function appendLocalPIIWarning() {
    appendAssistantMessage({
      answer:
        "For your privacy, please don't share PAN, Aadhaar, account numbers, OTPs, emails, " +
        "or phone numbers. No message was sent or stored. I can still answer factual questions " +
        "about HDFC Mutual Fund schemes without any personal details.",
      source_url: "https://groww.in/mutual-funds/amc/hdfc-mutual-funds",
      source_title: "HDFC Mutual Fund (AMC overview)",
      last_updated: new Date().toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" }),
      refused: true,
      refusal_type: "pii",
      llm_used: false,
      pipeline: {
        loading: { pages: 5, mode: "cached" },
        chunking: { chunks: 0 },
        embedding: { model: "all-MiniLM-L6-v2", dim: 384 },
        retrieval: { skipped: true, reason: "PII blocked before send" },
        guards: { passed: false, flags: ["pii"] },
        answer: { llm_used: false },
        total_ms: 0,
      },
    });
  }

  /* ---------------------------------------------------------------- */
  /* Sending                                                          */
  /* ---------------------------------------------------------------- */

  async function sendQuestion(rawText) {
    var text = (rawText || "").trim();
    if (!text || busy) return;

    if (looksLikePII(text)) {
      input.value = "";
      autoResize();
      startChatView();
      // Never render the raw text: it may contain a PAN, Aadhaar, or contact detail.
      appendUserMessage("Message hidden for privacy");
      appendLocalPIIWarning();
      showToast("Personal details detected. Nothing was sent or stored.", true);
      input.focus();
      return;
    }

    startChatView();
    appendUserMessage(text);
    input.value = "";
    autoResize();
    setBusy(true);
    appendTyping();

    try {
      var response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text }),
      });

      removeTyping();

      if (!response.ok) {
        var detail = "Something went wrong. Please try again.";
        try {
          var payload = await response.json();
          if (payload && payload.detail) detail = payload.detail;
        } catch (ignored) { /* keep default */ }
        throw new Error(detail);
      }

      var data = await response.json();
      appendAssistantMessage(data);
    } catch (error) {
      removeTyping();
      showToast(error.message || "Network error. Is the server running?", true);
      appendAssistantMessage({
        answer:
          "I couldn't reach the answer service just now. Please retry in a moment — " +
          "the five official Groww pages are still linked in the sidebar.",
        source_url: "https://groww.in/mutual-funds/amc/hdfc-mutual-funds",
        source_title: "HDFC Mutual Fund (AMC overview)",
        last_updated: new Date().toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" }),
        refused: true,
        refusal_type: "scope",
        llm_used: false,
        pipeline: null,
      });
    } finally {
      setBusy(false);
      input.focus();
    }
  }

  /* ---------------------------------------------------------------- */
  /* Init: sources, health, examples                                  */
  /* ---------------------------------------------------------------- */

  function renderSources(schemes) {
    var list = $("#source-list");
    list.innerHTML = "";
    (schemes || []).forEach(function (scheme) {
      var link = document.createElement("a");
      link.className = "source-item";
      link.href = scheme.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.dataset.kind = scheme.kind;
      link.title = "Open the official Groww page";

      var initials = scheme.kind === "amc"
        ? "AMC"
        : (scheme.category || scheme.short_name || "MF").slice(0, 3).toUpperCase();

      link.innerHTML =
        '<span class="source-bullet" aria-hidden="true">' + escapeHtml(initials) + "</span>" +
        '<span class="source-meta">' +
        '<span class="source-name">' + escapeHtml(scheme.short_name || scheme.name) + "</span>" +
        '<span class="source-category">' + escapeHtml(scheme.category || "") + " · Groww</span>" +
        "</span>";
      list.appendChild(link);
    });
  }

  async function loadSources() {
    try {
      var response = await fetch("/api/schemes");
      if (!response.ok) throw new Error("schemes unavailable");
      renderSources(await response.json());
    } catch (error) {
      renderSources([
        { key: "amc", short_name: "HDFC Mutual Fund (AMC)", category: "AMC overview", kind: "amc", url: "https://groww.in/mutual-funds/amc/hdfc-mutual-funds" },
        { key: "hdfc-large-cap", short_name: "HDFC Large Cap Fund", category: "Large Cap", kind: "scheme", url: "https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth" },
        { key: "hdfc-flexi-cap", short_name: "HDFC Flexi Cap Fund", category: "Flexi Cap", kind: "scheme", url: "https://groww.in/mutual-funds/hdfc-equity-fund-direct-growth" },
        { key: "hdfc-elss", short_name: "HDFC ELSS Tax Saver Fund", category: "ELSS", kind: "scheme", url: "https://groww.in/mutual-funds/hdfc-elss-tax-saver-fund-direct-plan-growth" },
        { key: "hdfc-mid-cap", short_name: "HDFC Mid Cap Fund", category: "Mid Cap", kind: "scheme", url: "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth" },
      ]);
    }
  }

  async function loadHealth() {
    try {
      var response = await fetch("/api/health");
      if (!response.ok) throw new Error("health unavailable");
      var data = await response.json();
      if (data.index_present) {
        healthDot.className = "status-dot ok";
        healthText.textContent =
          "Index ready · " + data.chunk_count + " chunks" +
          (data.llm_configured ? " · Groq" : " · extractive mode");
      } else {
        healthDot.className = "status-dot warn";
        healthText.textContent = "Index is building…";
      }
    } catch (error) {
      healthDot.className = "status-dot warn";
      healthText.textContent = "API offline";
    }
  }

  /* ---------------------------------------------------------------- */
  /* Events                                                           */
  /* ---------------------------------------------------------------- */

  function autoResize() {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 140) + "px";
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    sendQuestion(input.value);
  });

  input.addEventListener("input", autoResize);

  input.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      sendQuestion(input.value);
    }
  });

  examplesInit();
  function examplesInit() {
    document.querySelectorAll("[data-question]").forEach(function (button) {
      button.addEventListener("click", function () {
        sendQuestion(button.dataset.question);
      });
    });
  }

  clearBtn.addEventListener("click", function () {
    if (busy) return;
    messagesEl.innerHTML = "";
    mainEl.classList.remove("has-messages");
    welcomeEl.removeAttribute("aria-hidden");
    scrollEl.scrollTo({ top: 0, behavior: "smooth" });
    input.focus();
  });

  menuBtn.addEventListener("click", function () {
    var open = sidebar.classList.toggle("open");
    menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
  });

  document.addEventListener("click", function (event) {
    if (
      sidebar.classList.contains("open") &&
      !sidebar.contains(event.target) &&
      !menuBtn.contains(event.target)
    ) {
      sidebar.classList.remove("open");
      menuBtn.setAttribute("aria-expanded", "false");
    }
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && sidebar.classList.contains("open")) {
      sidebar.classList.remove("open");
      menuBtn.setAttribute("aria-expanded", "false");
      menuBtn.focus();
    }
  });

  /* ---------------------------------------------------------------- */
  /* Boot                                                             */
  /* ---------------------------------------------------------------- */

  loadSources();
  loadHealth();
  input.focus();
})();
