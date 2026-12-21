(function () {
  'use strict';

  const root = document.getElementById('finly-root');
  if (!root) return;

  const launcher = document.getElementById('finly-launcher');
  const panel = document.getElementById('finly-panel');
  const closeBtn = document.getElementById('finly-close');
  const clearBtn = document.getElementById('finly-clear');
  const messagesEl = document.getElementById('finly-messages');
  const suggestionsEl = document.getElementById('finly-suggestions');
  const loadingEl = document.getElementById('finly-loading');
  const errorEl = document.getElementById('finly-error');
  const form = document.getElementById('finly-form');
  const input = document.getElementById('finly-input');
  const sendBtn = document.getElementById('finly-send');
  const consentCheckbox = document.getElementById('finly-consent-checkbox');

  const apiUrl = root.dataset.apiUrl;
  const WELCOME_MESSAGE = "Hi! I'm Finly, your personal finance assistant. How can I help you today?";
  const MAX_HISTORY_TURNS = 12;

  let history = [];
  let isSending = false;

  function csrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.content : '';
  }

  function scrollToBottom() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function showError(text) {
    if (!text) {
      errorEl.textContent = '';
      errorEl.hidden = true;
      return;
    }
    errorEl.textContent = text;
    errorEl.hidden = false;
  }

  function setLoading(active) {
    isSending = active;
    loadingEl.hidden = !active;
    sendBtn.disabled = active;
    input.disabled = active;
    if (active) {
      scrollToBottom();
    }
  }

  function appendMessage(role, text) {
    const bubble = document.createElement('div');
    bubble.className = 'finly-msg ' + (role === 'user' ? 'finly-msg-user' : 'finly-msg-bot');
    bubble.textContent = text;
    if (suggestionsEl && suggestionsEl.parentNode === messagesEl) {
      messagesEl.insertBefore(bubble, suggestionsEl);
    } else {
      messagesEl.appendChild(bubble);
    }
    scrollToBottom();
  }

  function resetConversation() {
    history = [];
    showError('');
    const existing = messagesEl.querySelectorAll('.finly-msg');
    existing.forEach((node) => node.remove());
    appendMessage('model', WELCOME_MESSAGE);
    if (suggestionsEl) {
      suggestionsEl.hidden = false;
    }
    scrollToBottom();
  }

  function openPanel() {
    panel.hidden = false;
    launcher.setAttribute('aria-expanded', 'true');
    scrollToBottom();
    input.focus();
  }

  function closePanel() {
    panel.hidden = true;
    launcher.setAttribute('aria-expanded', 'false');
    launcher.focus();
  }

  async function sendMessage(rawText) {
    const text = (rawText || '').trim();
    if (!text || isSending || !apiUrl) return;
    if (text.length > 1000) {
      showError('Message must be 1000 characters or fewer.');
      return;
    }

    showError('');
    if (suggestionsEl) {
      suggestionsEl.hidden = true;
    }
    appendMessage('user', text);
    input.value = '';
    setLoading(true);

    const requestHistory = history.slice(-MAX_HISTORY_TURNS);
    const consent = Boolean(consentCheckbox && consentCheckbox.checked);

    try {
      const response = await fetch(apiUrl, {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrfToken(),
        },
        body: JSON.stringify({
          message: text,
          history: requestHistory,
          consent: consent,
        }),
      });

      const contentType = response.headers.get('content-type') || '';
      if (!contentType.includes('application/json')) {
        if (response.status === 403) {
          showError('Security check failed. Please refresh the page and try again.');
        } else {
          showError('Your session may have expired. Please refresh the page and log in again.');
        }
        return;
      }

      const data = await response.json();
      if (!response.ok) {
        if (response.status === 429 && data.error === 'rate_limited') {
          showError('Too many messages sent. Please wait a minute and try again.');
        } else {
          showError(data.error || 'Finly could not respond right now. Please try again.');
        }
        return;
      }

      const reply = (data.reply || '').trim();
      if (!reply) {
        showError('Finly returned an empty response. Please try again.');
        return;
      }

      appendMessage('model', reply);
      history.push({ role: 'user', text: text });
      history.push({ role: 'model', text: reply });
      if (history.length > MAX_HISTORY_TURNS) {
        history = history.slice(-MAX_HISTORY_TURNS);
      }
    } catch (_err) {
      showError('Network error while contacting Finly. Please check your connection and try again.');
    } finally {
      setLoading(false);
      if (!panel.hidden) {
        input.focus();
      }
    }
  }

  launcher.addEventListener('click', () => {
    if (panel.hidden) {
      openPanel();
    } else {
      closePanel();
    }
  });

  closeBtn.addEventListener('click', closePanel);
  clearBtn.addEventListener('click', resetConversation);

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    sendMessage(input.value);
  });

  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      sendMessage(input.value);
    }
  });

  if (suggestionsEl) {
    suggestionsEl.querySelectorAll('.finly-chip').forEach((chip) => {
      chip.addEventListener('click', () => {
        sendMessage(chip.dataset.question || chip.textContent);
      });
    });
  }

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !panel.hidden) {
      closePanel();
    }
  });
})();
