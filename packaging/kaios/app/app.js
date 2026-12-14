/* MAVIS Standalone On-Device KaiOS 2.5 & 3.x Client (strict ES5 for Gecko 48 compatibility) */
(function () {
  "use strict";

  var DEFAULT_ENDPOINT = "http://127.0.0.1:8765";
  var PROFILES = [
    { id: "240p", label: "Quality: 240p Ultra (256MB RAM)" },
    { id: "360p", label: "Quality: 360p Standard (512MB RAM)" },
    { id: "480p", label: "Quality: 480p Crisp (512MB+ RAM)" }
  ];
  var PREVIEW_SLIDES = [
    "MAVIS runs natively on KaiOS 2.5 and 3.x flip phones.",
    "Sequential 1-stage execution keeps peak RAM well below 256MB.",
    "Stage 1: On-device llama.cpp (135M) or structured scripture draft.",
    "Stage 2-4: Flite TTS + C keyframe slides + 1-thread MP4 encode.",
    "Psalm 127:1 - Except the LORD build the house, they labour in vain."
  ];

  var state = {
    screen: "home",
    focusIndex: 0,
    endpoint: localStorage.getItem("mavis_endpoint") || DEFAULT_ENDPOINT,
    profileIdx: 1,
    videosPerDay: 1,
    currentJob: null,
    pollTimer: null,
    previewIdx: 0
  };

  function $(id) { return document.getElementById(id); }

  function setMsg(id, text, ok) {
    var el = $(id);
    if (!el) return;
    el.textContent = text || "";
    el.className = ok ? "msg ok" : "msg";
  }

  function makeXhr() {
    try {
      return new XMLHttpRequest({ mozSystem: true });
    } catch (e) {
      return new XMLHttpRequest();
    }
  }

  function apiRequest(method, path, payload, cb) {
    var xhr = makeXhr();
    var url = state.endpoint.replace(/\/+$/, "") + path;
    xhr.open(method, url, true);
    xhr.timeout = 8000;
    if (payload !== null && payload !== undefined) {
      xhr.setRequestHeader("Content-Type", "application/json");
    }
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      var parsed = null;
      try { parsed = JSON.parse(xhr.responseText); } catch (e) { parsed = xhr.responseText; }
      if (xhr.status >= 200 && xhr.status < 300) {
        cb(null, parsed);
      } else {
        var msg = (parsed && parsed.error) ? parsed.error : ("HTTP " + xhr.status);
        cb(new Error(msg), parsed);
      }
    };
    xhr.onerror = function () { cb(new Error("Engine offline at " + state.endpoint)); };
    xhr.ontimeout = function () { cb(new Error("Engine timeout")); };
    xhr.send(payload ? JSON.stringify(payload) : null);
  }

  function visibleNavItems() {
    var sec = $("screen-" + state.screen);
    if (!sec) return [];
    var all = sec.querySelectorAll(".nav-item");
    var list = [];
    for (var i = 0; i < all.length; i++) {
      if (all[i].className.indexOf("hidden") === -1) {
        list.push(all[i]);
      }
    }
    return list;
  }

  function applyFocus(idx) {
    var items = visibleNavItems();
    if (!items.length) return;
    if (idx < 0) idx = items.length - 1;
    if (idx >= items.length) idx = 0;
    state.focusIndex = idx;
    for (var i = 0; i < items.length; i++) {
      items[i].classList.remove("focused");
    }
    var target = items[idx];
    target.classList.add("focused");
    try { target.focus(); } catch (e) {}
    try { target.scrollIntoView(false); } catch (e) {}
  }

  function showScreen(name) {
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
    var screens = document.querySelectorAll(".screen");
    for (var i = 0; i < screens.length; i++) {
      screens[i].classList.add("hidden");
    }
    var target = $("screen-" + name);
    if (target) target.classList.remove("hidden");
    state.screen = name;
    state.focusIndex = 0;
    $("sk-left").textContent = (name === "home") ? "Refresh" : "Home";
    $("sk-right").textContent = (name === "home") ? "Device" : "Back";
    applyFocus(0);

    if (name === "home") refreshHome();
    else if (name === "shorts") refreshShorts();
    else if (name === "device") refreshDevice();
    else if (name === "preview") drawPreviewSlide();
    else if (name === "job" && state.currentJob) startJobPolling(state.currentJob);
  }

  function refreshHome() {
    var badge = $("conn-badge");
    apiRequest("GET", "/health", null, function (err, data) {
      if (err || !data) {
        badge.textContent = "OFFLINE";
        badge.className = "";
        $("home-stage").textContent = "Native daemon not running";
        $("home-ram").textContent = "Push mavis-kaiosd via ADB or use Preview";
        $("home-engines").textContent = "Endpoint: " + state.endpoint;
        return;
      }
      badge.textContent = "ON-DEVICE";
      badge.className = "ok";
      $("home-ram").textContent = "RAM Free: " + data.ram_available_mb + " / " + data.ram_total_mb + " MB (Daemon " + Math.round(data.daemon_rss_kb / 1024) + " MB)";
      var eng = data.engines || {};
      $("home-engines").textContent =
        "LLM: " + (eng.llama_cli ? "GGUF" : "LowRAM") +
        " | TTS: " + (eng.flite ? "Flite" : (eng.espeak ? "eSpeak" : "PCM")) +
        " | MP4: " + (eng.ffmpeg ? "OK" : "Missing");

      apiRequest("GET", "/overview", null, function (oErr, ov) {
        if (!oErr && ov) {
          state.videosPerDay = ov.videos_per_day || 1;
          $("sched-val").textContent = state.videosPerDay + " / day";
          if (ov.active && ov.active.job) {
            state.currentJob = ov.active.job;
            $("home-stage").textContent = ov.active.stage.toUpperCase() + ": " + (ov.active.topic || ov.active.job);
          } else {
            $("home-stage").textContent = "Ready (" + (ov.shorts ? ov.shorts.length : 0) + " shorts saved)";
          }
        }
      });
    });
  }

  function startProduction() {
    var topic = ($("job-topic").value || "").trim() || "MAVIS Flip Phone Short";
    var script = ($("job-script").value || "").trim();
    var prof = PROFILES[state.profileIdx].id;
    setMsg("new-msg", "Starting sequential on-device render...", true);
    apiRequest("POST", "/jobs", { topic: topic, script: script, profile: prof }, function (err, res) {
      if (err || !res || !res.job) {
        setMsg("new-msg", err ? err.message : "Failed to start job", false);
        return;
      }
      state.currentJob = res.job;
      setMsg("new-msg", "", true);
      showScreen("job");
    });
  }

  function pollJobOnce(jobId) {
    apiRequest("GET", "/status/" + encodeURIComponent(jobId), null, function (err, st) {
      if (err || !st) {
        $("job-stage").textContent = "Error: " + (err ? err.message : "unknown");
        return;
      }
      $("job-stage").textContent = (st.stage || "").toUpperCase() + " — " + (st.message || "");
      var rssMb = st.peak_rss_kb ? (Math.round(st.peak_rss_kb / 102.4) / 10) + " MB" : "--";
      var sec = st.elapsed_ms ? (Math.round(st.elapsed_ms / 100) / 10) + "s" : "--";
      $("job-metrics").textContent = st.width + "x" + st.height + " | Peak RAM: " + rssMb + " | Time: " + sec;

      var player = $("short-player");
      var playBtn = $("btn-play");
      if (st.ready) {
        if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; }
        var videoUrl = state.endpoint.replace(/\/+$/, "") + "/video/" + encodeURIComponent(jobId);
        if (player.getAttribute("data-job") !== jobId) {
          player.setAttribute("data-job", jobId);
          player.src = videoUrl;
        }
        player.classList.remove("hidden");
        playBtn.classList.remove("hidden");
        loadScriptText(jobId);
        applyFocus(0);
      } else if (st.failed) {
        if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; }
      } else {
        player.classList.add("hidden");
        playBtn.classList.add("hidden");
      }
    });
  }

  function loadScriptText(jobId) {
    var xhr = makeXhr();
    xhr.open("GET", state.endpoint.replace(/\/+$/, "") + "/script/" + encodeURIComponent(jobId), true);
    xhr.onreadystatechange = function () {
      if (xhr.readyState === 4 && xhr.status === 200) {
        $("job-script-text").textContent = xhr.responseText;
        $("job-script-box").classList.remove("hidden");
      }
    };
    xhr.send(null);
  }

  function startJobPolling(jobId) {
    pollJobOnce(jobId);
    state.pollTimer = setInterval(function () { pollJobOnce(jobId); }, 1000);
  }

  function refreshShorts() {
    var box = $("shorts-list");
    box.innerHTML = "";
    setMsg("shorts-msg", "Loading local shorts...", true);
    apiRequest("GET", "/overview", null, function (err, ov) {
      if (err || !ov) {
        setMsg("shorts-msg", err ? err.message : "Unable to load shorts", false);
        return;
      }
      var list = ov.shorts || [];
      if (!list.length) {
        setMsg("shorts-msg", "No Shorts rendered yet. Go to New Short!", false);
        return;
      }
      setMsg("shorts-msg", "", true);
      for (var i = 0; i < list.length; i++) {
        (function (item) {
          var btn = document.createElement("button");
          btn.type = "button";
          btn.className = "nav-item";
          btn.textContent = item.job + " (" + Math.max(1, Math.round(item.bytes / 1024)) + " KB)";
          btn.onclick = function () {
            state.currentJob = item.job;
            showScreen("job");
          };
          box.appendChild(btn);
        })(list[i]);
      }
      applyFocus(0);
    });
  }

  function refreshDevice() {
    $("host-url").value = state.endpoint;
    apiRequest("GET", "/license", null, function (err, lic) {
      if (err || !lic) {
        $("dev-code").textContent = "Daemon offline";
        $("dev-lic").textContent = "License: unavailable";
        return;
      }
      $("dev-code").textContent = lic.device_code || "--";
      $("dev-lic").textContent = "License: " + (lic.active ? "ACTIVE (Perpetual)" : "Activation required");
    });
  }

  function drawPreviewSlide() {
    var c = $("slide-canvas");
    if (!c || !c.getContext) return;
    var ctx = c.getContext("2d");
    var w = c.width, h = c.height;
    ctx.fillStyle = "#c90823";
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = "#910519";
    ctx.fillRect(0, 0, w, 28);
    ctx.fillStyle = "#ffffff";
    ctx.font = "bold 12px sans-serif";
    ctx.fillText("MAVIS FLIP-PHONE STUDIO", 10, 18);

    ctx.fillStyle = "#01cac4";
    ctx.fillRect(10, 38, w - 20, 146);
    ctx.fillStyle = "#ffffff";
    ctx.font = "bold 12px sans-serif";
    var words = PREVIEW_SLIDES[state.previewIdx].split(" ");
    var line = "";
    var y = 62;
    for (var i = 0; i < words.length; i++) {
      var test = line + (line ? " " : "") + words[i];
      if (ctx.measureText(test).width > w - 36 && line) {
        ctx.fillText(line, 18, y);
        line = words[i];
        y += 18;
      } else {
        line = test;
      }
    }
    if (line) ctx.fillText(line, 18, y);

    ctx.fillStyle = "#780414";
    ctx.fillRect(10, h - 18, w - 20, 8);
    ctx.fillStyle = "#01cac4";
    ctx.fillRect(10, h - 18, Math.round((w - 20) * (state.previewIdx + 1) / PREVIEW_SLIDES.length), 8);
  }

  function handleAction(action) {
    if (action === "go-new") showScreen("new");
    else if (action === "go-shorts") showScreen("shorts");
    else if (action === "go-sched") showScreen("sched");
    else if (action === "go-device") showScreen("device");
    else if (action === "go-preview") showScreen("preview");
    else if (action === "cycle-profile") {
      state.profileIdx = (state.profileIdx + 1) % PROFILES.length;
      $("btn-profile").textContent = PROFILES[state.profileIdx].label;
    }
    else if (action === "start-job") startProduction();
    else if (action === "refresh-job" && state.currentJob) pollJobOnce(state.currentJob);
    else if (action === "play-video") {
      var p = $("short-player");
      if (p.paused) p.play(); else p.pause();
    }
    else if (action === "sched-up") {
      state.videosPerDay = Math.min(5, state.videosPerDay + 1);
      $("sched-val").textContent = state.videosPerDay + " / day";
    }
    else if (action === "sched-down") {
      state.videosPerDay = Math.max(1, state.videosPerDay - 1);
      $("sched-val").textContent = state.videosPerDay + " / day";
    }
    else if (action === "sched-save") {
      apiRequest("POST", "/schedule", { videos_per_day: state.videosPerDay }, function (err) {
        setMsg("sched-msg", err ? err.message : "Saved " + state.videosPerDay + " / day", !err);
      });
    }
    else if (action === "activate-lic") {
      var key = ($("lic-input").value || "").trim();
      apiRequest("POST", "/activation", { license: key }, function (err) {
        setMsg("dev-msg", err ? err.message : "Activated permanently on this phone!", !err);
        if (!err) refreshDevice();
      });
    }
    else if (action === "save-endpoint") {
      var val = ($("host-url").value || "").trim() || DEFAULT_ENDPOINT;
      state.endpoint = val;
      localStorage.setItem("mavis_endpoint", val);
      setMsg("dev-msg", "Saved endpoint: " + val, true);
      refreshDevice();
    }
    else if (action === "reset-local") {
      state.endpoint = DEFAULT_ENDPOINT;
      localStorage.setItem("mavis_endpoint", DEFAULT_ENDPOINT);
      $("host-url").value = DEFAULT_ENDPOINT;
      setMsg("dev-msg", "Reset to On-Device 127.0.0.1:8765", true);
      refreshDevice();
    }
    else if (action === "next-slide") {
      state.previewIdx = (state.previewIdx + 1) % PREVIEW_SLIDES.length;
      drawPreviewSlide();
    }
  }

  document.addEventListener("click", function (ev) {
    var act = ev.target && ev.target.getAttribute && ev.target.getAttribute("data-action");
    if (act) handleAction(act);
  });

  document.addEventListener("keydown", function (ev) {
    var active = document.activeElement;
    var isInput = active && (active.tagName === "INPUT" || active.tagName === "TEXTAREA");
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      applyFocus(state.focusIndex + 1);
    } else if (ev.key === "ArrowUp") {
      ev.preventDefault();
      applyFocus(state.focusIndex - 1);
    } else if (ev.key === "Enter" && !isInput) {
      ev.preventDefault();
      var items = visibleNavItems();
      var cur = items[state.focusIndex];
      if (cur) {
        var act = cur.getAttribute("data-action");
        if (act) handleAction(act);
        else if (cur.click) cur.click();
      }
    } else if (ev.key === "SoftLeft" || ev.key === "F1") {
      ev.preventDefault();
      if (state.screen === "home") refreshHome();
      else showScreen("home");
    } else if (ev.key === "SoftRight" || ev.key === "F2" || (ev.key === "Backspace" && !isInput)) {
      ev.preventDefault();
      if (state.screen === "home") showScreen("device");
      else showScreen("home");
    }
  });

  showScreen("home");
})();
