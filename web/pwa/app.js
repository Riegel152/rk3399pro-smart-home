(function () {
  var TOKEN_KEY = "smartHomeRemoteToken";
  var token = "";
  var pollingTimer = null;
  var lastStatus = null;

  var authView = document.getElementById("authView");
  var controlView = document.getElementById("controlView");
  var authForm = document.getElementById("authForm");
  var tokenInput = document.getElementById("tokenInput");
  var authMessage = document.getElementById("authMessage");
  var onlineState = document.getElementById("onlineState");
  var toastText = document.getElementById("toastText");
  var llmToggleBtn = document.getElementById("llmToggleBtn");
  var securityToggleBtn = document.getElementById("securityToggleBtn");
  var volumeSlider = document.getElementById("volumeSlider");
  var volumeText = document.getElementById("volumeText");

  function init() {
    token = tokenFromUrl() || localStorage.getItem(TOKEN_KEY) || "";
    if (tokenFromUrl()) {
      localStorage.setItem(TOKEN_KEY, token);
      cleanTokenFromUrl();
    }

    authForm.addEventListener("submit", function (event) {
      event.preventDefault();
      token = tokenInput.value.trim();
      localStorage.setItem(TOKEN_KEY, token);
      connect();
    });

    document.querySelectorAll("[data-action]").forEach(function (button) {
      button.addEventListener("click", function () {
        runButtonAction(button);
      });
    });

    volumeSlider.addEventListener("change", function () {
      runAction("volume_set", {
        value: Number(volumeSlider.value),
        preview: true
      });
    });

    document.addEventListener("visibilitychange", function () {
      if (!document.hidden && token) {
        refreshStatus();
      }
    });

    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(function () {});
    }

    if (token) {
      connect();
    } else {
      showAuth("");
    }
  }

  function tokenFromUrl() {
    var params = new URLSearchParams(window.location.search);
    return params.get("token") || "";
  }

  function cleanTokenFromUrl() {
    var url = new URL(window.location.href);
    url.searchParams.delete("token");
    window.history.replaceState({}, "", url.pathname + url.search + url.hash);
  }

  function showAuth(message) {
    stopPolling();
    authView.classList.remove("hidden");
    controlView.classList.add("hidden");
    authMessage.textContent = message || "";
    tokenInput.value = token;
  }

  function showControl() {
    authView.classList.add("hidden");
    controlView.classList.remove("hidden");
  }

  function connect() {
    setOnlineState("连接中", "");
    api("/api/health")
      .then(function () {
        showControl();
        refreshStatus();
        startPolling();
      })
      .catch(function (error) {
        showAuth(error.message || "连接失败，请检查口令和网络");
      });
  }

  function startPolling() {
    stopPolling();
    pollingTimer = window.setInterval(refreshStatus, 2500);
  }

  function stopPolling() {
    if (pollingTimer) {
      window.clearInterval(pollingTimer);
      pollingTimer = null;
    }
  }

  function api(path, options) {
    options = options || {};
    var headers = options.headers || {};
    headers["X-Smart-Home-Token"] = token;
    if (options.body && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    return fetch(path, {
      method: options.method || "GET",
      headers: headers,
      body: options.body
    }).then(function (response) {
      return response.json().catch(function () {
        return {};
      }).then(function (payload) {
        if (response.status === 401) {
          localStorage.removeItem(TOKEN_KEY);
          throw new Error("口令错误，请重新输入");
        }
        if (!response.ok || payload.ok === false) {
          throw new Error(payload.error || payload.message || "请求失败");
        }
        return payload;
      });
    });
  }

  function refreshStatus() {
    api("/api/status")
      .then(function (payload) {
        lastStatus = payload.data || {};
        renderStatus(lastStatus);
        setOnlineState("在线", "online");
      })
      .catch(function (error) {
        setOnlineState("离线", "offline");
        showToast(error.message || "状态同步失败");
      });
  }

  function runButtonAction(button) {
    var action = button.dataset.action;
    if (action === "door_open") {
      var confirmed = window.confirm("确认要远程开门吗？开门后会自动关闭。");
      if (!confirmed) {
        return;
      }
    }

    button.classList.add("loading");
    runAction(action, {})
      .finally(function () {
        window.setTimeout(function () {
          button.classList.remove("loading");
        }, 260);
      });
  }

  function runAction(action, extra) {
    var body = Object.assign({ action: action }, extra || {});
    return api("/api/action", {
      method: "POST",
      body: JSON.stringify(body)
    }).then(function (payload) {
      showToast(payload.message || "操作成功");
      if (payload.status) {
        renderStatus(payload.status);
      } else {
        refreshStatus();
      }
      return payload;
    }).catch(function (error) {
      showToast(error.message || "操作失败");
      throw error;
    });
  }

  function renderStatus(data) {
    var devices = data.devices || {};
    var sensors = data.sensors || {};
    var voice = data.voice || {};
    var llm = data.llm || {};
    var security = data.security || {};
    var hotspot = data.hotspot || {};

    document.getElementById("versionText").textContent = data.version || "--";
    renderTime(data.time || "");
    renderDevice("livingStatus", devices.living_light);
    renderDevice("bedroomStatus", devices.bedroom_light);
    renderDevice("bathroomStatus", devices.bathroom_light);
    renderDevice("fanStatus", devices.fan);
    renderDevice("doorStatus", devices.door);
    renderBody(sensors.body_detected);
    renderDevice("securityStatus", security.enabled);
    renderHotspot(hotspot);

    document.getElementById("temperatureText").textContent = formatNumber(sensors.temperature, "℃", "未检测");
    document.getElementById("humidityText").textContent = formatNumber(sensors.humidity, "%", "--");
    document.getElementById("lightText").textContent = sensors.light === null || sensors.light === undefined ? "--" : String(sensors.light);
    document.getElementById("voiceText").textContent = voiceText(voice, llm);

    volumeSlider.value = data.volume === undefined ? 100 : data.volume;
    volumeText.textContent = volumeSlider.value + "%";
    renderLlmButton(llm);
    renderSecurityButton(security);
  }

  function renderHotspot(hotspot) {
    var count = Number(hotspot.count || 0);
    var clients = hotspot.clients || [];
    document.getElementById("hotspotStatus").textContent = String(count);

    var names = clients.map(function (client, index) {
      return "用户" + (index + 1) + "：" + (client.name || client.ip || "未知设备");
    });
    var text = "热点：" + (hotspot.ssid || "--");
    if (hotspot.active === false) {
      text += "（未开启）";
    }
    text += "；地址：" + (hotspot.ip || "--") + "；热点连接设备数 " + count;
    if (names.length) {
      text += "；" + names.join("   ");
    }
    if (hotspot.error) {
      text += "；" + hotspot.error;
    }
    document.getElementById("hotspotText").textContent = text;
  }

  function renderTime(value) {
    if (!value) {
      return;
    }
    var parts = value.split(" ");
    document.getElementById("dateText").textContent = parts[0] || value;
    document.getElementById("timeText").textContent = parts[1] || "--:--:--";
  }

  function renderDevice(id, enabled) {
    var element = document.getElementById(id);
    element.textContent = enabled ? "开启" : "关闭";
    element.parentElement.classList.toggle("on", Boolean(enabled));
  }

  function renderBody(enabled) {
    var element = document.getElementById("bodyStatus");
    element.textContent = enabled ? "有人" : "无人";
    element.parentElement.classList.toggle("on", Boolean(enabled));
  }

  function renderLlmButton(llm) {
    if (!llmToggleBtn) {
      return;
    }
    if (!llm.available) {
      llmToggleBtn.dataset.action = "llm_start";
      llmToggleBtn.querySelector("span").textContent = "小智未启用";
      llmToggleBtn.disabled = true;
      return;
    }
    llmToggleBtn.disabled = Boolean(llm.starting);
    if (llm.starting) {
      llmToggleBtn.dataset.action = "llm_start";
      llmToggleBtn.querySelector("span").textContent = "小智启动中";
    } else if (llm.enabled) {
      llmToggleBtn.dataset.action = "llm_stop";
      llmToggleBtn.querySelector("span").textContent = "关闭小智";
    } else {
      llmToggleBtn.dataset.action = "llm_start";
      llmToggleBtn.querySelector("span").textContent = "启动小智";
    }
  }

  function renderSecurityButton(security) {
    if (!securityToggleBtn) {
      return;
    }
    var label = securityToggleBtn.querySelector("span");
    if (security.enabled) {
      label.textContent = "关闭安保";
      securityToggleBtn.classList.add("armed");
    } else {
      label.textContent = "开启安保";
      securityToggleBtn.classList.remove("armed");
    }
  }

  function formatNumber(value, suffix, fallback) {
    if (value === null || value === undefined || value === "") {
      return fallback;
    }
    var number = Number(value);
    if (Number.isNaN(number)) {
      return fallback;
    }
    return number.toFixed(1).replace(".0", "") + suffix;
  }

  function voiceText(voice, llm) {
    var state = voice.state || "idle";
    var detail = voice.detail || "";
    var text = "语音：" + state;
    if (detail) {
      text += " / " + detail;
    }
    if (voice.last_text) {
      text += "；上次识别：" + voice.last_text;
    }
    if (llm.starting) {
      text += "；智能小智启动中";
    } else if (llm.enabled) {
      text += "；智能小智已开启";
    }
    return text;
  }

  function setOnlineState(text, className) {
    onlineState.textContent = text;
    onlineState.className = "online-pill" + (className ? " " + className : "");
  }

  function showToast(message) {
    toastText.textContent = message;
    if (message) {
      window.setTimeout(function () {
        if (toastText.textContent === message) {
          toastText.textContent = "";
        }
      }, 2600);
    }
  }

  init();
})();
