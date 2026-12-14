/* MAVIS Zero-Cable Standalone KaiOS 2.5 & 3.x Studio + Direct YouTube Publishing
 * Strict ES5 for KaiOS 2.5 (Gecko 48) and KaiOS 3.x (Gecko 84) compatibility.
 */
(function () {
  "use strict";

  var DEFAULT_ENDPOINT = "http://127.0.0.1:8765";
  var YT_SCOPES = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly";
  var PRIVACY_OPTIONS = ["private", "unlisted", "public"];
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
    { id: "240p", w: 240, h: 426, fps: 1, label: "Quality: 240p Ultra (256MB RAM)" },
    { id: "360p", w: 360, h: 640, fps: 1, label: "Quality: 360p Standard (512MB RAM)" },
    { id: "480p", w: 480, h: 854, fps: 1, label: "Quality: 480p Crisp (512MB+ RAM)" }
  ];

  var state = {
    screen: "home",
    focusIndex: 0,
    endpoint: localStorage.getItem("mavis_endpoint") || DEFAULT_ENDPOINT,
    nativeOnline: false,
    profileIdx: 0,
    privacyIdx: 0,
    videosPerDay: parseInt(localStorage.getItem("mavis_vpd") || "1", 10) || 1,
    currentJob: null,
    pollTimer: null,
    ytPollTimer: null,
    playTimer: null,
    playAudio: null,
    playing: false,
    playSlideIdx: 0,
    activeLocalShort: null,
    lastAviBlob: null,
    lastAviUrl: null,
    lastWavUrl: null,
    uploading: false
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

  /* ==================== YOUTUBE CREDENTIALS STORAGE ==================== */
  function loadYtAuth() {
    try {
      var raw = localStorage.getItem("mavis_yt_auth");
      return raw ? JSON.parse(raw) : {};
    } catch (e) {
      return {};
    }
  }

  function saveYtAuth(obj) {
    try { localStorage.setItem("mavis_yt_auth", JSON.stringify(obj)); } catch (e) {}
  }

  function isYtConnected() {
    var a = loadYtAuth();
    return Boolean(a.access_token || a.refresh_token);
  }

  function formEncode(obj) {
    var parts = [];
    for (var k in obj) {
      if (obj.hasOwnProperty(k)) {
        parts.push(encodeURIComponent(k) + "=" + encodeURIComponent(obj[k]));
      }
    }
    return parts.join("&");
  }

  function postForm(url, fields, cb) {
    var xhr = makeXhr();
    xhr.open("POST", url, true);
    xhr.timeout = 15000;
    xhr.setRequestHeader("Content-Type", "application/x-www-form-urlencoded");
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      var data = null;
      try { data = JSON.parse(xhr.responseText); } catch (e) { data = { error: xhr.responseText }; }
      if (xhr.status >= 200 && xhr.status < 300) cb(null, data);
      else cb(new Error((data && (data.error_description || data.error)) || ("HTTP " + xhr.status)), data);
    };
    xhr.onerror = function () { cb(new Error("Network error reaching Google OAuth")); };
    xhr.ontimeout = function () { cb(new Error("OAuth request timed out")); };
    xhr.send(formEncode(fields));
  }

  function fetchChannelTitle(accessToken, cb) {
    var xhr = makeXhr();
    xhr.open("GET", "https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true", true);
    xhr.timeout = 10000;
    xhr.setRequestHeader("Authorization", "Bearer " + accessToken);
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      try {
        var data = JSON.parse(xhr.responseText);
        if (data && data.items && data.items.length && data.items[0].snippet) {
          cb(null, data.items[0].snippet.title);
          return;
        }
      } catch (e) {}
      cb(null, "Connected Channel");
    };
    xhr.onerror = function () { cb(null, "Connected Channel"); };
    xhr.send(null);
  }

  function ensureFreshAccessToken(cb) {
    var auth = loadYtAuth();
    var now = Math.floor(new Date().getTime() / 1000);
    if (auth.access_token && (!auth.expires_at || now < auth.expires_at - 60)) {
      cb(null, auth.access_token);
      return;
    }
    if (!auth.refresh_token || !auth.client_id) {
      if (auth.access_token) { cb(null, auth.access_token); return; }
      cb(new Error("Connect YouTube first (open YouTube Connect)."));
      return;
    }
    var fields = {
      client_id: auth.client_id,
      refresh_token: auth.refresh_token,
      grant_type: "refresh_token"
    };
    if (auth.client_secret) fields.client_secret = auth.client_secret;
    postForm("https://oauth2.googleapis.com/token", fields, function (err, res) {
      if (err || !res || !res.access_token) {
        cb(err || new Error("Could not refresh YouTube token. Reconnect YouTube."));
        return;
      }
      auth.access_token = res.access_token;
      auth.expires_at = Math.floor(new Date().getTime() / 1000) + (res.expires_in || 3500);
      saveYtAuth(auth);
      cb(null, auth.access_token);
    });
  }

  function startYoutubeDeviceFlow() {
    if (state.ytPollTimer) { clearInterval(state.ytPollTimer); state.ytPollTimer = null; }
    var clientId = ($("yt-client-id").value || "").trim();
    var clientSecret = ($("yt-client-secret").value || "").trim();
    if (!clientId) {
      setMsg("yt-msg", "Enter your Google OAuth TV/Limited-Input Client ID first.", false);
      return;
    }
    var auth = loadYtAuth();
    auth.client_id = clientId;
    auth.client_secret = clientSecret;
    saveYtAuth(auth);

    setMsg("yt-msg", "Requesting Google device code...", true);
    postForm("https://oauth2.googleapis.com/device/code", {
      client_id: clientId,
      scope: YT_SCOPES
    }, function (err, res) {
      if (err || !res || !res.user_code) {
        setMsg("yt-msg", "Device code failed: " + (err ? err.message : "check Client ID"), false);
        return;
      }
      var box = $("yt-device-box");
      box.textContent = "Go to " + (res.verification_url || "google.com/device") + " and enter code: " + res.user_code;
      box.classList.remove("hidden");
      setMsg("yt-msg", "Waiting for approval...", true);

      var intervalMs = Math.max(5000, (res.interval || 5) * 1000);
      var deviceCode = res.device_code;
      state.ytPollTimer = setInterval(function () {
        var fields = {
          client_id: clientId,
          device_code: deviceCode,
          grant_type: "urn:ietf:params:oauth:grant-type:device_code"
        };
        if (clientSecret) fields.client_secret = clientSecret;
        postForm("https://oauth2.googleapis.com/token", fields, function (tErr, tokRes) {
          if (tErr) {
            var code = tokRes && tokRes.error;
            if (code === "authorization_pending" || code === "slow_down") return;
            clearInterval(state.ytPollTimer);
            state.ytPollTimer = null;
            setMsg("yt-msg", "Auth stopped: " + tErr.message, false);
            return;
          }
          if (tokRes && tokRes.access_token) {
            clearInterval(state.ytPollTimer);
            state.ytPollTimer = null;
            auth.access_token = tokRes.access_token;
            if (tokRes.refresh_token) auth.refresh_token = tokRes.refresh_token;
            auth.expires_at = Math.floor(new Date().getTime() / 1000) + (tokRes.expires_in || 3500);
            fetchChannelTitle(auth.access_token, function (_e, title) {
              auth.channel = title;
              saveYtAuth(auth);
              box.classList.add("hidden");
              refreshYoutubeScreen();
              setMsg("yt-msg", "Connected to YouTube: " + title, true);
            });
          }
        });
      }, intervalMs);
    });
  }

  /* ==================== DIRECT MULTIPART YOUTUBE UPLOAD ==================== */
  function uploadVideoBlobToYouTube(videoBlob, mimeType, shortMeta, onProgress, onDone) {
    ensureFreshAccessToken(function (err, token) {
      if (err) { onDone(err); return; }
      var privacy = PRIVACY_OPTIONS[state.privacyIdx] || "private";
      var cleanTitle = (shortMeta.topic || "MAVIS Flip Phone Short").slice(0, 88);
      if (cleanTitle.toLowerCase().indexOf("#shorts") === -1) cleanTitle += " #Shorts";
      var snippet = {
        snippet: {
          title: cleanTitle,
          description: (shortMeta.script || "") + "\n\nProduced 100% on-device with MAVIS for KaiOS.",
          tags: ["Shorts", "MAVIS", "KaiOS"],
          categoryId: "22"
        },
        status: {
          privacyStatus: privacy,
          selfDeclaredMadeForKids: false
        }
      };

      var boundary = "-------mavis3141592653589793";
      var head =
        "--" + boundary + "\r\n" +
        "Content-Type: application/json; charset=UTF-8\r\n\r\n" +
        JSON.stringify(snippet) + "\r\n" +
        "--" + boundary + "\r\n" +
        "Content-Type: " + mimeType + "\r\n\r\n";
      var tail = "\r\n--" + boundary + "--\r\n";
      var bodyBlob = new Blob([head, videoBlob, tail], { type: "multipart/related; boundary=" + boundary });

      var xhr = makeXhr();
      xhr.open("POST", "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=multipart&part=snippet,status", true);
      xhr.timeout = 180000;
      xhr.setRequestHeader("Authorization", "Bearer " + token);
      xhr.setRequestHeader("Content-Type", "multipart/related; boundary=" + boundary);
      if (xhr.upload) {
        xhr.upload.onprogress = function (ev) {
          if (ev.lengthComputable && ev.total > 0) {
            onProgress(Math.round((ev.loaded / ev.total) * 100));
          }
        };
      }
      xhr.onreadystatechange = function () {
        if (xhr.readyState !== 4) return;
        var data = null;
        try { data = JSON.parse(xhr.responseText); } catch (e) {}
        if (xhr.status >= 200 && xhr.status < 300 && data && data.id) {
          onDone(null, data.id);
        } else {
          var msg = (data && data.error && data.error.message) ? data.error.message : ("YouTube HTTP " + xhr.status);
          onDone(new Error(msg));
        }
      };
      xhr.onerror = function () { onDone(new Error("Network error uploading to YouTube")); };
      xhr.ontimeout = function () { onDone(new Error("Upload timed out")); };
      xhr.send(bodyBlob);
    });
  }

  function triggerDirectYoutubeUpload() {
    if (state.uploading) return;
    if (!isYtConnected()) {
      setMsg("upload-msg", "Not connected to YouTube. Open YouTube Connect first.", false);
      return;
    }
    state.uploading = true;
    setMsg("upload-msg", "Preparing video for YouTube...", true);

    function finishUpload(err, videoId) {
      state.uploading = false;
      if (err) {
        setMsg("upload-msg", "Upload failed: " + err.message, false);
        return;
      }
      var link = "https://youtube.com/shorts/" + videoId;
      setMsg("upload-msg", "Uploaded! " + link, true);
      if (state.activeLocalShort) {
        state.activeLocalShort.youtubeId = videoId;
        updateLocalShort(state.activeLocalShort);
      }
    }

    if (state.activeLocalShort) {
      var blob = state.lastAviBlob || buildAviForShort(state.activeLocalShort).aviBlob;
      uploadVideoBlobToYouTube(
        blob,
        "video/x-msvideo",
        state.activeLocalShort,
        function (pct) { setMsg("upload-msg", "Uploading to YouTube... " + pct + "%", true); },
        finishUpload
      );
      return;
    }

    /* Native ARM daemon path: fetch the rendered MP4 from 127.0.0.1:8765 and upload straight to YouTube */
    var jobId = state.currentJob;
    var xhr = makeXhr();
    xhr.open("GET", state.endpoint.replace(/\/+$/, "") + "/video/" + encodeURIComponent(jobId), true);
    xhr.responseType = "blob";
    xhr.onload = function () {
      if (xhr.status >= 200 && xhr.status < 300 && xhr.response) {
        uploadVideoBlobToYouTube(
          xhr.response,
          "video/mp4",
          { topic: $("job-stage").textContent || jobId, script: $("job-script-text").textContent || "" },
          function (pct) { setMsg("upload-msg", "Uploading MP4 to YouTube... " + pct + "%", true); },
          finishUpload
        );
      } else {
        finishUpload(new Error("Could not read local MP4 (HTTP " + xhr.status + ")"));
      }
    };
    xhr.onerror = function () { finishUpload(new Error("Could not read local MP4")); };
    xhr.send(null);
  }

  /* ==================== ZERO-CABLE ON-DEVICE SHORT & AVI ENGINE ==================== */
  function getLocalDeviceCode() {
    var code = localStorage.getItem("mavis_local_devcode");
    if (code && code.length === 32) return code;
    var seed = [navigator.userAgent || "", screen.width + "x" + screen.height, String(new Date().getTime()), String(Math.random())].join("|");
    var h1 = 0x811c9dc5, h2 = 0x12345678, h3 = 0x9abcdef0, h4 = 0x0fedcba9;
    for (var i = 0; i < seed.length; i++) {
      var c = seed.charCodeAt(i);
      h1 = ((h1 ^ c) * 16777619) >>> 0;
      h2 = ((h2 + c * 31) ^ (h1 >>> 3)) >>> 0;
      h3 = ((h3 ^ (c * 131)) + h2) >>> 0;
      h4 = ((h4 * 33) ^ c ^ h3) >>> 0;
    }
    function hex8(n) { var s = (n >>> 0).toString(16); while (s.length < 8) s = "0" + s; return s; }
    code = hex8(h1) + hex8(h2) + hex8(h3) + hex8(h4);
    localStorage.setItem("mavis_local_devcode", code);
    return code;
  }

  function loadLocalShorts() {
    try {
      var raw = localStorage.getItem("mavis_local_shorts");
      var parsed = raw ? JSON.parse(raw) : [];
      return parsed && parsed.length ? parsed : [];
    } catch (e) { return []; }
  }

  function saveLocalShort(shortObj) {
    var list = loadLocalShorts();
    list.unshift(shortObj);
    if (list.length > 15) list = list.slice(0, 15);
    try { localStorage.setItem("mavis_local_shorts", JSON.stringify(list)); } catch (e) {}
  }

  function updateLocalShort(shortObj) {
    var list = loadLocalShorts();
    for (var i = 0; i < list.length; i++) {
      if (list[i].job === shortObj.job) { list[i] = shortObj; break; }
    }
    try { localStorage.setItem("mavis_local_shorts", JSON.stringify(list)); } catch (e) {}
  }

  function apiRequest(method, path, payload, cb, timeoutMs) {
    var xhr = makeXhr();
    var url = state.endpoint.replace(/\/+$/, "") + path;
    xhr.open(method, url, true);
    xhr.timeout = timeoutMs || 2500;
    if (payload !== null && payload !== undefined) xhr.setRequestHeader("Content-Type", "application/json");
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      var parsed = null;
      try { parsed = JSON.parse(xhr.responseText); } catch (e) { parsed = xhr.responseText; }
      if (xhr.status >= 200 && xhr.status < 300) cb(null, parsed);
      else cb(new Error((parsed && parsed.error) ? parsed.error : ("HTTP " + xhr.status)), parsed);
    };
    xhr.onerror = function () { cb(new Error("Offline")); };
    xhr.ontimeout = function () { cb(new Error("Timeout")); };
    xhr.send(payload ? JSON.stringify(payload) : null);
  }

  function buildScript(topic, customScript) {
    var verse = SCRIPTURE[Math.floor(Math.random() * SCRIPTURE.length)];
    var cleanCustom = (customScript || "").trim();
    if (cleanCustom.length > 0) return { text: cleanCustom, verseRef: verse.ref };
    return {
      text: topic + ". Every real craft begins with discipline and clear structure. " +
        "Even on a pocket flip phone, focused engineering beats bloated software every time. " +
        "Build with honesty, stay sharp, and finish what you start. " +
        "Remember " + verse.ref + ": " + verse.text,
      verseRef: verse.ref
    };
  }

  function splitSlides(text) {
    var words = text.replace(/\s+/g, " ").trim().split(" ");
    var slides = [], cur = "";
    for (var i = 0; i < words.length; i++) {
      var cand = cur ? (cur + " " + words[i]) : words[i];
      if (cand.length > 68 && cur) { slides.push(cur); cur = words[i]; }
      else cur = cand;
    }
    if (cur) slides.push(cur);
    if (!slides.length) slides.push("MAVIS Flip-Phone Studio");
    return slides.slice(0, 8);
  }

  function buildPcmSamples(durationSec) {
    var sr = 8000;
    var dur = Math.max(8, Math.min(28, Math.round(durationSec)));
    var samples = sr * dur;
    var out = new Uint8Array(samples);
    var notes = [220, 277.18, 329.63, 440];
    for (var i = 0; i < samples; i++) {
      var t = i / sr;
      var env = 1;
      if (t < 0.35) env = t / 0.35;
      else if (t > dur - 0.5) env = Math.max(0, (dur - t) / 0.5);
      var f = notes[Math.floor(t / 3.5) % notes.length];
      var s = 0.55 * Math.sin(6.2831853 * f * t) + 0.25 * Math.sin(6.2831853 * f * 1.5 * t);
      out[i] = Math.max(0, Math.min(255, Math.round(128 + s * env * 28)));
    }
    return { sr: sr, dur: dur, pcm: out };
  }

  function buildWavBlobFromPcm(pcmObj) {
    var sr = pcmObj.sr, pcm = pcmObj.pcm, samples = pcm.length;
    var buf = new ArrayBuffer(44 + samples);
    var view = new DataView(buf);
    function ws(off, s) { for (var i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i)); }
    ws(0, "RIFF"); view.setUint32(4, 36 + samples, true);
    ws(8, "WAVEfmt "); view.setUint32(16, 16, true);
    view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, sr, true); view.setUint32(28, sr, true);
    view.setUint16(32, 1, true); view.setUint16(34, 8, true);
    ws(36, "data"); view.setUint32(40, samples, true);
    new Uint8Array(buf, 44).set(pcm);
    return new Blob([buf], { type: "audio/wav" });
  }

  function drawSlideOnCanvas(canvas, shortObj, slideIdx) {
    if (!canvas || !canvas.getContext) return;
    var ctx = canvas.getContext("2d");
    var w = canvas.width, h = canvas.height;
    var slides = shortObj.slides || ["MAVIS"];
    var idx = Math.max(0, Math.min(slides.length - 1, slideIdx));

    ctx.fillStyle = "#c90823";
    ctx.fillRect(0, 0, w, h);

    var topH = Math.round(h * 0.14);
    ctx.fillStyle = "#910519";
    ctx.fillRect(0, 0, w, topH);
    ctx.fillStyle = "#ffffff";
    ctx.font = "bold " + Math.max(11, Math.round(w * 0.068)) + "px sans-serif";
    ctx.fillText("MAVIS STUDIO", 10, Math.round(topH * 0.52));
    ctx.fillStyle = "#ffe0e6";
    ctx.font = Math.max(9, Math.round(w * 0.045)) + "px sans-serif";
    ctx.fillText((shortObj.topic || "").slice(0, 28), 10, Math.round(topH * 0.86));

    var pad = Math.round(w * 0.06);
    var cardY = topH + Math.round(h * 0.05);
    var cardW = w - pad * 2;
    var cardH = Math.round(h * 0.58);
    ctx.fillStyle = "#087975";
    ctx.fillRect(pad - 2, cardY - 2, cardW + 4, cardH + 4);
    ctx.fillStyle = "#01cac4";
    ctx.fillRect(pad, cardY, cardW, cardH);

    var fontPx = Math.max(12, Math.round(w * 0.072));
    ctx.fillStyle = "#ffffff";
    ctx.font = "bold " + fontPx + "px sans-serif";
    var words = slides[idx].split(" ");
    var line = "", y = cardY + fontPx + 14, maxW = cardW - 18;
    for (var i = 0; i < words.length; i++) {
      var test = line ? (line + " " + words[i]) : words[i];
      if (ctx.measureText(test).width > maxW && line) {
        ctx.fillText(line, pad + 9, y);
        line = words[i];
        y += Math.round(fontPx * 1.38);
      } else line = test;
    }
    if (line) ctx.fillText(line, pad + 9, y);

    ctx.fillStyle = "#fff0f2";
    ctx.font = "bold " + Math.max(10, Math.round(w * 0.052)) + "px sans-serif";
    ctx.fillText((shortObj.verseRef || "Psalm 127:1") + "  [" + (idx + 1) + "/" + slides.length + "]", pad, cardY + cardH + Math.round(h * 0.08));

    var barY = h - 16;
    ctx.fillStyle = "#780414";
    ctx.fillRect(pad, barY, cardW, 7);
    ctx.fillStyle = "#01cac4";
    ctx.fillRect(pad, barY, Math.round(cardW * (idx + 1) / slides.length), 7);
  }

  /* Builds a real YouTube-ready .avi (MJPEG + 8kHz PCM) right on KaiOS 2.5 or 3.x */
  function buildAviForShort(shortObj) {
    var off = document.createElement("canvas");
    off.width = shortObj.width || 240;
    off.height = shortObj.height || 426;
    var slides = shortObj.slides || ["MAVIS"];
    var pcmObj = buildPcmSamples(shortObj.durationSec);
    var totalSec = pcmObj.dur;

    /* Render each unique slide once to JPEG (~6-10 KB each), then map across totalSec ticks */
    var slideJpegs = [];
    for (var s = 0; s < slides.length; s++) {
      drawSlideOnCanvas(off, shortObj, s);
      var url = off.toDataURL("image/jpeg", 0.72);
      slideJpegs.push(window.MavisAviMuxer.dataUrlToBytes(url));
    }
    var frames = [];
    for (var sec = 0; sec < totalSec; sec++) {
      var idx = Math.min(slides.length - 1, Math.floor((sec * slides.length) / totalSec));
      frames.push(slideJpegs[idx]);
    }
    var aviBytes = window.MavisAviMuxer.muxAviMjpegPcm({
      width: off.width,
      height: off.height,
      fps: 1,
      frames: frames,
      pcmBytes: pcmObj.pcm,
      sampleRate: pcmObj.sr
    });
    return {
      aviBlob: new Blob([aviBytes], { type: "video/x-msvideo" }),
      wavBlob: buildWavBlobFromPcm(pcmObj)
    };
  }

  function stopLocalPlayback() {
    state.playing = false;
    if (state.playTimer) { clearInterval(state.playTimer); state.playTimer = null; }
    if (state.playAudio) { try { state.playAudio.pause(); state.playAudio.currentTime = 0; } catch (e) {} }
    try { if (window.speechSynthesis && window.speechSynthesis.cancel) window.speechSynthesis.cancel(); } catch (e) {}
  }

  function startLocalPlayback(shortObj) {
    stopLocalPlayback();
    var canvas = $("render-canvas");
    state.playing = true;
    state.playSlideIdx = 0;
    drawSlideOnCanvas(canvas, shortObj, 0);

    var slides = shortObj.slides || ["MAVIS"];
    var msPerSlide = Math.max(1800, Math.round((shortObj.durationSec * 1000) / slides.length));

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
        $("job-stage").textContent = "READY — Replay or Upload";
        return;
      }
      drawSlideOnCanvas(canvas, shortObj, state.playSlideIdx);
    }, msPerSlide);
  }

  function producePureKaiosShort(topic, customScript, prof) {
    var built = buildScript(topic, customScript);
    var slides = splitSlides(built.text);
    var wordCount = built.text.split(/\s+/).length;
    var dur = Math.max(10, Math.min(26, Math.round(wordCount * 0.36)));
    var jobId = "phone-" + Math.floor(new Date().getTime() / 1000).toString(16);

    var shortObj = {
      job: jobId,
      topic: topic,
      script: built.text,
      verseRef: built.verseRef,
      slides: slides,
      width: prof.w,
      height: prof.h,
      fps: 1,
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
    var privBtn = $("btn-privacy");
    var ytBtn = $("btn-upload-yt");
    var dlVid = $("btn-download-video");
    var dlWav = $("btn-download-wav");

    player.classList.add("hidden");
    canvas.width = 180;
    canvas.height = 240;
    canvas.classList.remove("hidden");
    drawSlideOnCanvas(canvas, shortObj, 0);

    $("job-script-text").textContent = shortObj.script;
    $("job-script-box").classList.remove("hidden");
    setMsg("upload-msg", shortObj.youtubeId ? ("Uploaded: https://youtube.com/shorts/" + shortObj.youtubeId) : "", true);

    var muxed = buildAviForShort(shortObj);
    state.lastAviBlob = muxed.aviBlob;
    if (state.lastAviUrl) { try { URL.revokeObjectURL(state.lastAviUrl); } catch (e) {} }
    if (state.lastWavUrl) { try { URL.revokeObjectURL(state.lastWavUrl); } catch (e) {} }
    state.lastAviUrl = URL.createObjectURL(muxed.aviBlob);
    state.lastWavUrl = URL.createObjectURL(muxed.wavBlob);

    dlVid.href = state.lastAviUrl;
    dlVid.setAttribute("download", shortObj.job + ".avi");
    dlVid.textContent = "Save Video (" + Math.max(1, Math.round(muxed.aviBlob.size / 1024)) + " KB .avi)";
    dlVid.classList.remove("hidden");

    dlWav.href = state.lastWavUrl;
    dlWav.setAttribute("download", shortObj.job + ".wav");
    dlWav.classList.remove("hidden");

    playBtn.classList.remove("hidden");
    privBtn.classList.remove("hidden");
    ytBtn.classList.remove("hidden");
    updatePrivacyLabel();

    $("job-stage").textContent = "READY (Video Muxed On-Phone)";
    $("job-metrics").textContent = shortObj.width + "x" + shortObj.height + " AVI | " + Math.max(1, Math.round(muxed.aviBlob.size / 1024)) + " KB | " + shortObj.durationSec + "s";
    applyFocus(0);
  }

  function updatePrivacyLabel() {
    var p = PRIVACY_OPTIONS[state.privacyIdx] || "private";
    $("btn-privacy").textContent = "Upload Privacy: " + p.charAt(0).toUpperCase() + p.slice(1);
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
    if (name !== "youtube" && state.ytPollTimer) { clearInterval(state.ytPollTimer); state.ytPollTimer = null; }
    stopLocalPlayback();
    var screens = document.querySelectorAll(".screen");
    for (var i = 0; i < screens.length; i++) screens[i].classList.add("hidden");
    var target = $("screen-" + name);
    if (target) target.classList.remove("hidden");
    state.screen = name;
    state.focusIndex = 0;
    $("sk-left").textContent = (name === "home") ? "Refresh" : "Home";
    $("sk-right").textContent = (name === "home") ? "YouTube" : "Back";
    applyFocus(0);

    if (name === "home") refreshHome();
    else if (name === "shorts") refreshShorts();
    else if (name === "youtube") refreshYoutubeScreen();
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
    var ytAuth = loadYtAuth();
    var ytLabel = isYtConnected() ? ("YouTube: " + (ytAuth.channel || "Connected")) : "YouTube: Not connected";

    apiRequest("GET", "/health", null, function (err, data) {
      if (err || !data) {
        state.nativeOnline = false;
        badge.textContent = "STANDALONE";
        badge.className = "ok";
        var saved = loadLocalShorts();
        $("home-stage").textContent = "Ready (" + saved.length + " local shorts)";
        $("home-ram").textContent = "Engine: Zero-Cable AVI + Voice";
        $("home-engines").textContent = ytLabel;
        return;
      }
      state.nativeOnline = true;
      badge.textContent = "NATIVE ARM";
      badge.className = "ok";
      $("home-ram").textContent = "RAM Free: " + data.ram_available_mb + " / " + data.ram_total_mb + " MB";
      $("home-engines").textContent = ytLabel;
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

  function refreshYoutubeScreen() {
    var auth = loadYtAuth();
    $("yt-client-id").value = auth.client_id || "";
    $("yt-client-secret").value = auth.client_secret || "";
    if (isYtConnected()) {
      $("yt-status").textContent = "Connected: " + (auth.channel || "YouTube Account");
    } else {
      $("yt-status").textContent = "Not connected";
    }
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
        $("btn-privacy").classList.remove("hidden");
        $("btn-upload-yt").classList.remove("hidden");
        updatePrivacyLabel();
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
          var tag = item.youtubeId ? " [YT]" : "";
          btn.textContent = item.topic.slice(0, 20) + " (" + item.durationSec + "s)" + tag;
          btn.onclick = function () {
            state.currentJob = item.job;
            state.activeLocalShort = item;
            showScreen("job");
          };
          box.appendChild(btn);
          total++;
        })(localList[j]);
      }
      if (!total) setMsg("shorts-msg", "No Shorts yet. Open New Short to create one!", false);
      else { setMsg("shorts-msg", "", true); applyFocus(0); }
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
    else if (action === "go-youtube") showScreen("youtube");
    else if (action === "go-sched") showScreen("sched");
    else if (action === "go-device") showScreen("device");
    else if (action === "cycle-profile") {
      state.profileIdx = (state.profileIdx + 1) % PROFILES.length;
      $("btn-profile").textContent = PROFILES[state.profileIdx].label;
    }
    else if (action === "cycle-privacy") {
      state.privacyIdx = (state.privacyIdx + 1) % PRIVACY_OPTIONS.length;
      updatePrivacyLabel();
    }
    else if (action === "start-job") startProduction();
    else if (action === "upload-youtube") triggerDirectYoutubeUpload();
    else if (action === "yt-start-device") startYoutubeDeviceFlow();
    else if (action === "yt-save-token") {
      var tok = ($("yt-direct-token").value || "").trim();
      if (!tok) { setMsg("yt-msg", "Paste a Google OAuth Bearer access token first.", false); return; }
      var auth = loadYtAuth();
      auth.access_token = tok;
      auth.expires_at = Math.floor(new Date().getTime() / 1000) + 3300;
      fetchChannelTitle(tok, function (_e, title) {
        auth.channel = title;
        saveYtAuth(auth);
        $("yt-direct-token").value = "";
        refreshYoutubeScreen();
        setMsg("yt-msg", "Saved token for: " + title, true);
      });
    }
    else if (action === "yt-disconnect") {
      localStorage.removeItem("mavis_yt_auth");
      $("yt-device-box").classList.add("hidden");
      refreshYoutubeScreen();
      setMsg("yt-msg", "Disconnected YouTube.", true);
    }
    else if (action === "refresh-job" && state.currentJob) {
      if (state.activeLocalShort) openLocalShortOnJobScreen(state.activeLocalShort);
      else pollNativeJobOnce(state.currentJob);
    }
    else if (action === "play-video") {
      if (state.activeLocalShort) {
        if (state.playing) { stopLocalPlayback(); $("job-stage").textContent = "PAUSED"; }
        else { $("job-stage").textContent = "PLAYING ON-DEVICE..."; startLocalPlayback(state.activeLocalShort); }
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
      } else setMsg("sched-msg", "Saved " + state.videosPerDay + " / day on phone", true);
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
      } else { setMsg("dev-msg", "Activated permanently on this phone!", true); refreshDevice(); }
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
      if (state.screen === "home") showScreen("youtube");
      else showScreen("home");
    }
  });

  showScreen("home");
})();
