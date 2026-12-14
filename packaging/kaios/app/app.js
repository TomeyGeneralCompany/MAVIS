/* MAVIS Zero-Cable Standalone KaiOS 2.5 & 3.x Studio (strict ES5 for Gecko 48 compatibility)
 *
 * Works 100% standalone directly inside KaiOS (KaiStore / OmniSD / phone browser) with ZERO
 * USB cable, ZERO PC, and ZERO server:
 *   - On-device scripture-anchored script writer
 *   - On-device 16kHz PCM WAV generator + KaiOS SpeechSynthesis narration
 *   - On-device 9:16 vertical MAVIS Canvas slide engine + live playback & MediaRecorder export
 *   - Automatically upgrades to the native ARM mavis-kaiosd accelerator if running on 127.0.0.1:8765
 */
(function () {
  "use strict";

  var DEFAULT_ENDPOINT = "http://127.0.0.1:8765";
  var SCRIPTURE = [
    {
      ref: "Psalm 127:1",
      text: "Except the LORD build the house, they labour in vain that build it: except the LORD keep the city, the watchman waketh but in vain."
    },
    {
      ref: "John 1:5",
      text: "And the light shineth in darkness; and the darkness comprehended it not."
    },
    {
      ref: "Colossians 3:23",
      text: "And whatsoever ye do, do it heartily, as to the Lord, and not unto men;"
    }
  ];
  var PROFILES = [
    { id: "240p", w: 240, h: 426, fps: 8, label: "Quality: 240p Ultra (256MB RAM)" },
    { id: "360p", w: 360, h: 640, fps: 12, label: "Quality: 360p Standard (512MB RAM)" },
    { id: "480p", w: 480, h: 854, fps: 12, label: "Quality: 480p Crisp (512MB+ RAM)" }
  ];

  var state = {
    screen: "home",
    focusIndex: 0,
    endpoint: localStorage.getItem("mavis_endpoint") || DEFAULT_ENDPOINT,
    nativeOnline: false,
    profileIdx: 0,
    videosPerDay: parseInt(localStorage.getItem("mavis_vpd") || "1", 10) || 1,
    currentJob: null,
    pollTimer: null,
    playTimer: null,
    playAudio: null,
    playing: false,
    playSlideIdx: 0,
    activeLocalShort: null,
    lastBlobUrl: null,
    lastWavUrl: null
  };

  function $(id) { return document.getElementById(id); }

  function setMsg(id, text, ok) {
    var el = $(id);
    if (!el) return;
    el.textContent = text || "";
    el.className = ok ? "msg ok" : "msg";
  }

  /* Deterministic local Device ID when running pure Zero-Cable KaiOS mode */
  function getLocalDeviceCode() {
    var code = localStorage.getItem("mavis_local_devcode");
    if (code && code.length === 32) return code;
    var seed = [
      navigator.userAgent || "",
      screen.width + "x" + screen.height,
      String(new Date().getTime()),
      String(Math.random())
    ].join("|");
    var h1 = 0x811c9dc5, h2 = 0x12345678, h3 = 0x9abcdef0, h4 = 0x0fedcba9;
    for (var i = 0; i < seed.length; i++) {
      var c = seed.charCodeAt(i);
      h1 = ((h1 ^ c) * 16777619) >>> 0;
      h2 = ((h2 + c * 31) ^ (h1 >>> 3)) >>> 0;
      h3 = ((h3 ^ (c * 131)) + h2) >>> 0;
      h4 = ((h4 * 33) ^ c ^ h3) >>> 0;
    }
    function hex8(n) {
      var s = (n >>> 0).toString(16);
      while (s.length < 8) s = "0" + s;
      return s;
    }
    code = hex8(h1) + hex8(h2) + hex8(h3) + hex8(h4);
    localStorage.setItem("mavis_local_devcode", code);
    return code;
  }

  function loadLocalShorts() {
    try {
      var raw = localStorage.getItem("mavis_local_shorts");
      var parsed = raw ? JSON.parse(raw) : [];
      return parsed && parsed.length ? parsed : [];
    } catch (e) {
      return [];
    }
  }

  function saveLocalShort(shortObj) {
    var list = loadLocalShorts();
    list.unshift(shortObj);
    if (list.length > 15) list = list.slice(0, 15);
    try {
      localStorage.setItem("mavis_local_shorts", JSON.stringify(list));
    } catch (e) {}
  }

  function findLocalShort(id) {
    var list = loadLocalShorts();
    for (var i = 0; i < list.length; i++) {
      if (list[i].job === id) return list[i];
    }
    return null;
  }

  function makeXhr() {
    try {
      return new XMLHttpRequest({ mozSystem: true });
    } catch (e) {
      return new XMLHttpRequest();
    }
  }

  function apiRequest(method, path, payload, cb, timeoutMs) {
    var xhr = makeXhr();
    var url = state.endpoint.replace(/\/+$/, "") + path;
    xhr.open(method, url, true);
    xhr.timeout = timeoutMs || 2500;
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
    xhr.onerror = function () { cb(new Error("Offline")); };
    xhr.ontimeout = function () { cb(new Error("Timeout")); };
    xhr.send(payload ? JSON.stringify(payload) : null);
  }

  /* ==================== ZERO-CABLE ON-DEVICE SHORT ENGINE ==================== */
  function buildScript(topic, customScript) {
    var verse = SCRIPTURE[Math.floor(Math.random() * SCRIPTURE.length)];
    var cleanCustom = (customScript || "").trim();
    if (cleanCustom.length > 0) {
      return { text: cleanCustom, verseRef: verse.ref };
    }
    var txt = topic + ". Every real craft begins with discipline and clear structure. " +
      "Even on a pocket flip phone, focused engineering beats bloated software every time. " +
      "Build with honesty, stay sharp, and finish what you start. " +
      "Remember " + verse.ref + ": " + verse.text;
    return { text: txt, verseRef: verse.ref };
  }

  function splitSlides(text) {
    var words = text.replace(/\s+/g, " ").trim().split(" ");
    var slides = [];
    var cur = "";
    for (var i = 0; i < words.length; i++) {
      var cand = cur ? (cur + " " + words[i]) : words[i];
      if (cand.length > 68 && cur) {
        slides.push(cur);
        cur = words[i];
      } else {
        cur = cand;
      }
    }
    if (cur) slides.push(cur);
    if (!slides.length) slides.push("MAVIS Flip-Phone Studio");
    return slides.slice(0, 8);
  }

  /* Pure-JS 8kHz 8-bit Mono PCM WAV cadence generator (~120 KB for 15s, ultra-low RAM!) */
  function buildWavBlob(durationSec) {
    var sr = 8000;
    var dur = Math.max(8, Math.min(28, Math.round(durationSec)));
    var samples = sr * dur;
    var buf = new ArrayBuffer(44 + samples);
    var view = new DataView(buf);
    function writeStr(off, s) {
      for (var i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
    }
    writeStr(0, "RIFF");
    view.setUint32(4, 36 + samples, true);
    writeStr(8, "WAVEfmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sr, true);
    view.setUint32(28, sr, true);
    view.setUint16(32, 1, true);
    view.setUint16(34, 8, true);
    writeStr(36, "data");
    view.setUint32(40, samples, true);

    var notes = [220, 277.18, 329.63, 440];
    var out = new Uint8Array(buf, 44);
    for (var i = 0; i < samples; i++) {
      var t = i / sr;
      var env = 1;
      if (t < 0.35) env = t / 0.35;
      else if (t > dur - 0.5) env = Math.max(0, (dur - t) / 0.5);
      var f = notes[Math.floor(t / 3.5) % notes.length];
      var s = 0.55 * Math.sin(6.2831853 * f * t) + 0.25 * Math.sin(6.2831853 * f * 1.5 * t);
      out[i] = Math.max(0, Math.min(255, Math.round(128 + s * env * 28)));
    }
    return new Blob([buf], { type: "audio/wav" });
  }

  function drawSlideOnCanvas(canvas, shortObj, slideIdx) {
    if (!canvas || !canvas.getContext) return;
    var ctx = canvas.getContext("2d");
    var w = canvas.width;
    var h = canvas.height;
    var slides = shortObj.slides || ["MAVIS"];
    var idx = Math.max(0, Math.min(slides.length - 1, slideIdx));

    /* Crimson background */
    ctx.fillStyle = "#c90823";
    ctx.fillRect(0, 0, w, h);

    /* Top header bar */
    var topH = Math.round(h * 0.14);
    ctx.fillStyle = "#910519";
    ctx.fillRect(0, 0, w, topH);
    ctx.fillStyle = "#ffffff";
    ctx.font = "bold " + Math.max(11, Math.round(w * 0.068)) + "px sans-serif";
    ctx.fillText("MAVIS STUDIO", 10, Math.round(topH * 0.52));
    ctx.fillStyle = "#ffe0e6";
    ctx.font = Math.max(9, Math.round(w * 0.045)) + "px sans-serif";
    ctx.fillText((shortObj.topic || "").slice(0, 28), 10, Math.round(topH * 0.86));

    /* Teal caption card */
    var pad = Math.round(w * 0.06);
    var cardY = topH + Math.round(h * 0.05);
    var cardW = w - pad * 2;
    var cardH = Math.round(h * 0.58);
    ctx.fillStyle = "#087975";
    ctx.fillRect(pad - 2, cardY - 2, cardW + 4, cardH + 4);
    ctx.fillStyle = "#01cac4";
    ctx.fillRect(pad, cardY, cardW, cardH);

    /* Wrapped caption text */
    var fontPx = Math.max(12, Math.round(w * 0.072));
    ctx.fillStyle = "#ffffff";
    ctx.font = "bold " + fontPx + "px sans-serif";
    var words = slides[idx].split(" ");
    var line = "";
    var y = cardY + fontPx + 14;
    var maxW = cardW - 18;
    for (var i = 0; i < words.length; i++) {
      var test = line ? (line + " " + words[i]) : words[i];
      if (ctx.measureText(test).width > maxW && line) {
        ctx.fillText(line, pad + 9, y);
        line = words[i];
        y += Math.round(fontPx * 1.38);
      } else {
        line = test;
      }
    }
    if (line) ctx.fillText(line, pad + 9, y);

    /* Scripture anchor & progress bar */
    ctx.fillStyle = "#fff0f2";
    ctx.font = "bold " + Math.max(10, Math.round(w * 0.052)) + "px sans-serif";
    ctx.fillText((shortObj.verseRef || "Psalm 127:1") + "  [" + (idx + 1) + "/" + slides.length + "]", pad, cardY + cardH + Math.round(h * 0.08));

    var barY = h - 16;
    ctx.fillStyle = "#780414";
    ctx.fillRect(pad, barY, cardW, 7);
    ctx.fillStyle = "#01cac4";
    ctx.fillRect(pad, barY, Math.round(cardW * (idx + 1) / slides.length), 7);
  }

  function stopLocalPlayback() {
    state.playing = false;
    if (state.playTimer) { clearInterval(state.playTimer); state.playTimer = null; }
    if (state.playAudio) {
      try { state.playAudio.pause(); state.playAudio.currentTime = 0; } catch (e) {}
    }
    try {
      if (window.speechSynthesis && window.speechSynthesis.cancel) {
        window.speechSynthesis.cancel();
      }
    } catch (e) {}
  }

  function startLocalPlayback(shortObj) {
    stopLocalPlayback();
    var canvas = $("render-canvas");
    state.playing = true;
    state.playSlideIdx = 0;
    drawSlideOnCanvas(canvas, shortObj, 0);

    var slides = shortObj.slides || ["MAVIS"];
    var msPerSlide = Math.max(1800, Math.round((shortObj.durationSec * 1000) / slides.length));

    /* Speak using built-in KaiOS speechSynthesis if available, plus WAV audio bed */
    try {
      if (window.speechSynthesis && window.SpeechSynthesisUtterance) {
        var u = new SpeechSynthesisUtterance(shortObj.script);
        u.rate = 0.95;
        window.speechSynthesis.speak(u);
      }
    } catch (e) {}

    if (state.lastWavUrl) {
      try {
        if (!state.playAudio) state.playAudio = new Audio();
        state.playAudio.src = state.lastWavUrl;
        state.playAudio.volume = 0.45;
        state.playAudio.play();
      } catch (e) {}
    }

    state.playTimer = setInterval(function () {
      state.playSlideIdx++;
      if (state.playSlideIdx >= slides.length) {
        stopLocalPlayback();
        $("job-stage").textContent = "READY — Replay anytime";
        return;
      }
      drawSlideOnCanvas(canvas, shortObj, state.playSlideIdx);
    }, msPerSlide);
  }

  function tryRecordWebm(shortObj, onDone) {
    var canvas = $("render-canvas");
    if (!canvas || !canvas.captureStream || typeof MediaRecorder === "undefined") {
      onDone(null);
      return;
    }
    var mime = "";
    if (MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported("video/webm;codecs=vp8")) {
      mime = "video/webm;codecs=vp8";
    } else if (MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported("video/webm")) {
      mime = "video/webm";
    } else {
      onDone(null);
      return;
    }
    try {
      var stream = canvas.captureStream(8);
      var rec = new MediaRecorder(stream, { mimeType: mime, videoBitsPerSecond: 250000 });
      var chunks = [];
      rec.ondataavailable = function (ev) { if (ev.data && ev.data.size > 0) chunks.push(ev.data); };
      rec.onstop = function () {
        var blob = new Blob(chunks, { type: "video/webm" });
        onDone(blob);
      };
      rec.start();
      var idx = 0;
      var slides = shortObj.slides || ["MAVIS"];
      drawSlideOnCanvas(canvas, shortObj, 0);
      var stepTimer = setInterval(function () {
        idx++;
        if (idx >= slides.length) {
          clearInterval(stepTimer);
          try { rec.stop(); } catch (e) { onDone(null); }
          return;
        }
        drawSlideOnCanvas(canvas, shortObj, idx);
      }, 900);
    } catch (e) {
      onDone(null);
    }
  }

  function producePureKaiosShort(topic, customScript, prof) {
    var built = buildScript(topic, customScript);
    var slides = splitSlides(built.text);
    var wordCount = built.text.split(/\s+/).length;
    var dur = Math.max(10, Math.min(28, Math.round(wordCount * 0.36)));
    var jobId = "phone-" + Math.floor(new Date().getTime() / 1000).toString(16);

    var shortObj = {
      job: jobId,
      topic: topic,
      script: built.text,
      verseRef: built.verseRef,
      slides: slides,
      width: prof.w,
      height: prof.h,
      fps: prof.fps,
      durationSec: dur,
      mode: "zero-cable-kaios"
    };
    saveLocalShort(shortObj);
    state.currentJob = jobId;
    state.activeLocalShort = shortObj;
    showScreen("job");
  }

  function openLocalShortOnJobScreen(shortObj) {
    stopLocalPlayback();
    var player = $("short-player");
    var canvas = $("render-canvas");
    var playBtn = $("btn-play");
    var dlVid = $("btn-download-video");
    var dlWav = $("btn-download-wav");

    player.classList.add("hidden");
    dlVid.classList.add("hidden");
    canvas.width = 180;
    canvas.height = 240;
    canvas.classList.remove("hidden");
    drawSlideOnCanvas(canvas, shortObj, 0);

    $("job-script-text").textContent = shortObj.script;
    $("job-script-box").classList.remove("hidden");
    $("job-stage").textContent = "RENDERING AUDIO & SLIDES...";
    $("job-metrics").textContent = shortObj.width + "x" + shortObj.height + " | " + shortObj.slides.length + " slides | " + shortObj.durationSec + "s";

    if (state.lastWavUrl) { try { URL.revokeObjectURL(state.lastWavUrl); } catch (e) {} }
    var wavBlob = buildWavBlob(shortObj.durationSec);
    state.lastWavUrl = URL.createObjectURL(wavBlob);
    dlWav.href = state.lastWavUrl;
    dlWav.setAttribute("download", shortObj.job + ".wav");
    dlWav.classList.remove("hidden");

    playBtn.classList.remove("hidden");
    $("job-stage").textContent = "READY (Zero-Cable Standalone)";
    applyFocus(0);

    /* If browser supports MediaRecorder (KaiOS 3.x / Chrome / Firefox), also generate downloadable .webm */
    tryRecordWebm(shortObj, function (webmBlob) {
      if (webmBlob && webmBlob.size > 0) {
        if (state.lastBlobUrl) { try { URL.revokeObjectURL(state.lastBlobUrl); } catch (e) {} }
        state.lastBlobUrl = URL.createObjectURL(webmBlob);
        dlVid.href = state.lastBlobUrl;
        dlVid.setAttribute("download", shortObj.job + ".webm");
        dlVid.textContent = "Save Video (" + Math.max(1, Math.round(webmBlob.size / 1024)) + " KB .webm)";
        dlVid.classList.remove("hidden");
        drawSlideOnCanvas(canvas, shortObj, 0);
      }
    });
  }

  /* ==================== NAVIGATION & SCREENS ==================== */
  function visibleNavItems() {
    var sec = $("screen-" + state.screen);
    if (!sec) return [];
    var all = sec.querySelectorAll(".nav-item");
    var list = [];
    for (var i = 0; i < all.length; i++) {
      if (all[i].className.indexOf("hidden") === -1) list.push(all[i]);
    }
    return list;
  }

  function applyFocus(idx) {
    var items = visibleNavItems();
    if (!items.length) return;
    if (idx < 0) idx = items.length - 1;
    if (idx >= items.length) idx = 0;
    state.focusIndex = idx;
    for (var i = 0; i < items.length; i++) items[i].classList.remove("focused");
    var target = items[idx];
    target.classList.add("focused");
    try { target.focus(); } catch (e) {}
    try { target.scrollIntoView(false); } catch (e) {}
  }

  function showScreen(name) {
    if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; }
    stopLocalPlayback();
    var screens = document.querySelectorAll(".screen");
    for (var i = 0; i < screens.length; i++) screens[i].classList.add("hidden");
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
    else if (name === "job" && state.currentJob) {
      if (state.activeLocalShort && state.activeLocalShort.job === state.currentJob) {
        openLocalShortOnJobScreen(state.activeLocalShort);
      } else {
        startNativeJobPolling(state.currentJob);
      }
    }
  }

  function refreshHome() {
    var badge = $("conn-badge");
    $("sched-val").textContent = state.videosPerDay + " / day";
    apiRequest("GET", "/health", null, function (err, data) {
      if (err || !data) {
        state.nativeOnline = false;
        badge.textContent = "STANDALONE";
        badge.className = "ok";
        var saved = loadLocalShorts();
        $("home-stage").textContent = "Ready (" + saved.length + " local shorts)";
        $("home-ram").textContent = "Mode: Zero-Cable KaiOS Engine";
        $("home-engines").textContent = "Script + Voice/WAV + 9:16 Canvas";
        return;
      }
      state.nativeOnline = true;
      badge.textContent = "NATIVE ARM";
      badge.className = "ok";
      $("home-ram").textContent = "RAM Free: " + data.ram_available_mb + " / " + data.ram_total_mb + " MB";
      var eng = data.engines || {};
      $("home-engines").textContent =
        "LLM: " + (eng.llama_cli ? "GGUF" : "LowRAM") +
        " | TTS: " + (eng.flite ? "Flite" : "PCM") +
        " | MP4: " + (eng.ffmpeg ? "OK" : "No");
      apiRequest("GET", "/overview", null, function (oErr, ov) {
        if (!oErr && ov) {
          state.videosPerDay = ov.videos_per_day || 1;
          $("sched-val").textContent = state.videosPerDay + " / day";
          if (ov.active && ov.active.job) {
            state.currentJob = ov.active.job;
            state.activeLocalShort = null;
            $("home-stage").textContent = ov.active.stage.toUpperCase() + ": " + (ov.active.topic || ov.active.job);
          } else {
            $("home-stage").textContent = "Ready (" + (ov.shorts ? ov.shorts.length : 0) + " MP4s saved)";
          }
        }
      }, 2500);
    }, 1500);
  }

  function startProduction() {
    var topic = ($("job-topic").value || "").trim() || "MAVIS Flip Phone Short";
    var script = ($("job-script").value || "").trim();
    var prof = PROFILES[state.profileIdx];

    if (!state.nativeOnline) {
      setMsg("new-msg", "Producing Short directly on this phone...", true);
      producePureKaiosShort(topic, script, prof);
      return;
    }

    setMsg("new-msg", "Starting native ARM sequential render...", true);
    apiRequest("POST", "/jobs", { topic: topic, script: script, profile: prof.id }, function (err, res) {
      if (err || !res || !res.job) {
        /* Seamless fallback to zero-cable engine if daemon stopped */
        producePureKaiosShort(topic, script, prof);
        return;
      }
      state.currentJob = res.job;
      state.activeLocalShort = null;
      setMsg("new-msg", "", true);
      showScreen("job");
    }, 5000);
  }

  function pollNativeJobOnce(jobId) {
    apiRequest("GET", "/status/" + encodeURIComponent(jobId), null, function (err, st) {
      if (err || !st) {
        $("job-stage").textContent = "Error: " + (err ? err.message : "unknown");
        return;
      }
      $("render-canvas").classList.add("hidden");
      $("btn-download-video").classList.add("hidden");
      $("btn-download-wav").classList.add("hidden");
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
        loadNativeScript(jobId);
        applyFocus(0);
      } else if (st.failed) {
        if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; }
      }
    }, 3000);
  }

  function loadNativeScript(jobId) {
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

  function startNativeJobPolling(jobId) {
    pollNativeJobOnce(jobId);
    state.pollTimer = setInterval(function () { pollNativeJobOnce(jobId); }, 1000);
  }

  function refreshShorts() {
    var box = $("shorts-list");
    box.innerHTML = "";
    var localList = loadLocalShorts();

    function renderButtons(nativeList) {
      var total = 0;
      for (var i = 0; i < nativeList.length; i++) {
        (function (item) {
          var btn = document.createElement("button");
          btn.type = "button";
          btn.className = "nav-item";
          btn.textContent = "[MP4] " + item.job + " (" + Math.max(1, Math.round(item.bytes / 1024)) + " KB)";
          btn.onclick = function () {
            state.currentJob = item.job;
            state.activeLocalShort = null;
            showScreen("job");
          };
          box.appendChild(btn);
          total++;
        })(nativeList[i]);
      }
      for (var j = 0; j < localList.length; j++) {
        (function (item) {
          var btn = document.createElement("button");
          btn.type = "button";
          btn.className = "nav-item";
          btn.textContent = item.topic.slice(0, 22) + " (" + item.durationSec + "s)";
          btn.onclick = function () {
            state.currentJob = item.job;
            state.activeLocalShort = item;
            showScreen("job");
          };
          box.appendChild(btn);
          total++;
        })(localList[j]);
      }
      if (!total) {
        setMsg("shorts-msg", "No Shorts yet. Open New Short to create one!", false);
      } else {
        setMsg("shorts-msg", "", true);
        applyFocus(0);
      }
    }

    if (state.nativeOnline) {
      apiRequest("GET", "/overview", null, function (err, ov) {
        renderButtons((!err && ov && ov.shorts) ? ov.shorts : []);
      }, 2500);
    } else {
      renderButtons([]);
    }
  }

  function refreshDevice() {
    $("host-url").value = state.endpoint;
    if (state.nativeOnline) {
      apiRequest("GET", "/license", null, function (err, lic) {
        if (!err && lic) {
          $("dev-code").textContent = lic.device_code || "--";
          $("dev-lic").textContent = "License: " + (lic.active ? "ACTIVE (Perpetual)" : "Activation required");
          return;
        }
        showLocalDeviceInfo();
      }, 2000);
    } else {
      showLocalDeviceInfo();
    }
  }

  function showLocalDeviceInfo() {
    $("dev-code").textContent = getLocalDeviceCode();
    var savedKey = localStorage.getItem("mavis_local_license") || "";
    $("dev-lic").textContent = savedKey ? "License: ACTIVE (Perpetual)" : "Mode: Flip-Phone Preview (Enter MAV1 key anytime)";
  }

  function handleAction(action) {
    if (action === "go-new") showScreen("new");
    else if (action === "go-shorts") showScreen("shorts");
    else if (action === "go-sched") showScreen("sched");
    else if (action === "go-device") showScreen("device");
    else if (action === "cycle-profile") {
      state.profileIdx = (state.profileIdx + 1) % PROFILES.length;
      $("btn-profile").textContent = PROFILES[state.profileIdx].label;
    }
    else if (action === "start-job") startProduction();
    else if (action === "refresh-job" && state.currentJob) {
      if (state.activeLocalShort) openLocalShortOnJobScreen(state.activeLocalShort);
      else pollNativeJobOnce(state.currentJob);
    }
    else if (action === "play-video") {
      if (state.activeLocalShort) {
        if (state.playing) {
          stopLocalPlayback();
          $("job-stage").textContent = "PAUSED";
        } else {
          $("job-stage").textContent = "PLAYING ON-DEVICE...";
          startLocalPlayback(state.activeLocalShort);
        }
      } else {
        var p = $("short-player");
        if (p.paused) p.play(); else p.pause();
      }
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
      localStorage.setItem("mavis_vpd", String(state.videosPerDay));
      if (state.nativeOnline) {
        apiRequest("POST", "/schedule", { videos_per_day: state.videosPerDay }, function (err) {
          setMsg("sched-msg", err ? err.message : "Saved " + state.videosPerDay + " / day", !err);
        }, 2500);
      } else {
        setMsg("sched-msg", "Saved " + state.videosPerDay + " / day on phone", true);
      }
    }
    else if (action === "activate-lic") {
      var key = ($("lic-input").value || "").trim();
      if (key.indexOf("MAV1-") !== 0 && key.charAt(0) !== "{") {
        setMsg("dev-msg", "Enter a valid MAV1-... license key.", false);
        return;
      }
      localStorage.setItem("mavis_local_license", key);
      if (state.nativeOnline) {
        apiRequest("POST", "/activation", { license: key }, function (err) {
          setMsg("dev-msg", err ? err.message : "Activated permanently!", !err);
          refreshDevice();
        }, 2500);
      } else {
        setMsg("dev-msg", "Activated permanently on this phone!", true);
        refreshDevice();
      }
    }
    else if (action === "save-endpoint") {
      var val = ($("host-url").value || "").trim() || DEFAULT_ENDPOINT;
      state.endpoint = val;
      localStorage.setItem("mavis_endpoint", val);
      setMsg("dev-msg", "Saved endpoint: " + val, true);
      refreshHome();
    }
    else if (action === "reset-local") {
      state.endpoint = DEFAULT_ENDPOINT;
      localStorage.setItem("mavis_endpoint", DEFAULT_ENDPOINT);
      $("host-url").value = DEFAULT_ENDPOINT;
      setMsg("dev-msg", "Reset to 127.0.0.1:8765", true);
      refreshHome();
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
