(function () {
  'use strict';

  var STORAGE_URL = 'mavis_kaios_url';
  var STORAGE_TOKEN = 'mavis_kaios_token';
  var STORAGE_JOB = 'mavis_kaios_job';

  var currentScreen = 'home';
  var focusIndex = 0;
  var captionsOn = true;
  var researchOn = false;
  var dailyCount = 1;
  var pollTimer = null;

  function $(id) {
    return document.getElementById(id);
  }

  function getHostUrl() {
    return (localStorage.getItem(STORAGE_URL) || '').replace(/\/+$/, '');
  }

  function getToken() {
    return (localStorage.getItem(STORAGE_TOKEN) || '').trim();
  }

  function validUrl(url) {
    return /^https?:\/\/[A-Za-z0-9.:\-_\[\]]+$/.test(url);
  }

  function setMsg(id, text, isOk) {
    var el = $(id);
    if (!el) return;
    el.textContent = text || '';
    el.className = isOk ? 'msg ok' : 'msg';
  }

  function setBadge(online) {
    var el = $('conn-badge');
    el.textContent = online ? 'Paired' : 'Offline';
    el.className = online ? 'ok' : '';
  }

  function createXhr() {
    try {
      return new XMLHttpRequest({ mozSystem: true });
    } catch (e) {
      return new XMLHttpRequest();
    }
  }

  function apiRequest(method, path, body, cb) {
    var base = getHostUrl();
    var token = getToken();
    if (!validUrl(base) || !token) {
      setBadge(false);
      cb('Not paired. Open Pair Desktop Host first.', null);
      return;
    }
    var xhr = createXhr();
    xhr.open(method, base + path, true);
    xhr.timeout = 12000;
    xhr.setRequestHeader('X-Studio-Token', token);
    if (body !== null && body !== undefined) {
      xhr.setRequestHeader('Content-Type', 'application/json');
    }
    xhr.onreadystatechange = function () {
      if (xhr.readyState !== 4) return;
      var parsed = null;
      try {
        parsed = xhr.responseText ? JSON.parse(xhr.responseText) : {};
      } catch (err) {
        parsed = null;
      }
      if (xhr.status >= 200 && xhr.status < 300 && parsed !== null) {
        setBadge(true);
        cb(null, parsed);
      } else {
        if (xhr.status === 0) setBadge(false);
        var msg = (parsed && parsed.error) ? parsed.error : ('Request failed (' + xhr.status + ')');
        cb(msg, parsed);
      }
    };
    xhr.ontimeout = function () {
      setBadge(false);
      cb('Connection timed out. Check Wi-Fi and desktop MAVIS.', null);
    };
    xhr.onerror = function () {
      setBadge(false);
      cb('Cannot reach MAVIS desktop. Check URL and Wi-Fi.', null);
    };
    xhr.send(body ? JSON.stringify(body) : null);
  }

  function getNavItems() {
    var sec = $('screen-' + currentScreen);
    if (!sec) return [];
    return sec.querySelectorAll('.nav-item');
  }

  function applyFocus(idx) {
    var items = getNavItems();
    var i;
    for (i = 0; i < items.length; i++) {
      items[i].classList.remove('focused');
    }
    if (!items.length) return;
    if (idx < 0) idx = items.length - 1;
    if (idx >= items.length) idx = 0;
    focusIndex = idx;
    var el = items[focusIndex];
    el.classList.add('focused');
    el.focus();
    if (el.scrollIntoView) {
      try { el.scrollIntoView(false); } catch (e) {}
    }
  }

  function updateSoftkeys() {
    if (currentScreen === 'home') {
      $('sk-left').textContent = 'Refresh';
      $('sk-center').textContent = 'OPEN';
      $('sk-right').textContent = 'Pair';
    } else {
      $('sk-left').textContent = 'Back';
      $('sk-center').textContent = 'SELECT';
      $('sk-right').textContent = 'Home';
    }
  }

  function showScreen(name) {
    var screens = document.querySelectorAll('.screen');
    var i;
    for (i = 0; i < screens.length; i++) {
      screens[i].classList.add('hidden');
    }
    currentScreen = name;
    var active = $('screen-' + name);
    if (active) active.classList.remove('hidden');
    $('header-title').textContent = name === 'home' ? 'MAVIS' : ('MAVIS · ' + name.toUpperCase());
    updateSoftkeys();
    applyFocus(0);
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    if (name === 'home') {
      refreshHome();
    } else if (name === 'job') {
      refreshJob();
      pollTimer = setInterval(refreshJob, 4000);
    } else if (name === 'pair') {
      $('host-url').value = getHostUrl() || 'http://192.168.1.';
      $('host-token').value = getToken();
    } else if (name === 'schedule') {
      $('sched-val').textContent = dailyCount + ' / day';
    }
  }

  function refreshHome() {
    if (!getHostUrl() || !getToken()) {
      $('home-license').textContent = 'Not paired';
      $('home-active').textContent = 'Open Pair Desktop Host';
      $('home-schedule').textContent = '--';
      setBadge(false);
      return;
    }
    setMsg('home-msg', 'Syncing...', true);
    apiRequest('GET', '/license', null, function (err, lic) {
      if (err) {
        $('home-license').textContent = 'Locked / Unreachable';
        setMsg('home-msg', err, false);
        return;
      }
      $('home-license').textContent = (lic.license_type || 'perpetual') + ' (' + (lic.license_id || 'ok').slice(0, 8) + ')';
      apiRequest('GET', '/overview', null, function (oErr, ov) {
        if (oErr) {
          setMsg('home-msg', oErr, false);
          return;
        }
        dailyCount = ov.videos_per_day || 1;
        $('home-schedule').textContent = dailyCount + ' video' + (dailyCount === 1 ? '' : 's') + '/day · ' + (ov.timezone || '');
        if (ov.active && ov.active.stage) {
          $('home-active').textContent = ov.active.stage + (ov.active.title ? ' · ' + ov.active.title : '');
        } else {
          $('home-active').textContent = 'Idle';
        }
        setMsg('home-msg', 'Connected to licensed workstation.', true);
      });
    });
  }

  function refreshJob() {
    var job = localStorage.getItem(STORAGE_JOB) || '';
    $('job-id').textContent = job || 'None';
    if (!job) {
      $('job-stage').textContent = 'No recent job';
      $('job-log').textContent = '';
      return;
    }
    apiRequest('GET', '/status/' + job, null, function (err, st) {
      if (err) {
        setMsg('job-msg', err, false);
        return;
      }
      $('job-stage').textContent = (st.stage || 'Working') + (st.ready ? ' (Ready!)' : (st.running ? ' (Running)' : ' (Stopped)'));
      $('job-log').textContent = (st.log || '').slice(-800);
      setMsg('job-msg', st.ready ? 'Video complete on desktop.' : '', true);
    });
  }

  function handleAction(action) {
    if (action === 'go-new') {
      showScreen('new');
    } else if (action === 'go-schedule') {
      showScreen('schedule');
    } else if (action === 'go-job') {
      showScreen('job');
    } else if (action === 'go-pair') {
      showScreen('pair');
    } else if (action === 'toggle-captions') {
      captionsOn = !captionsOn;
      $('opt-captions').textContent = 'Captions: ' + (captionsOn ? 'ON' : 'OFF');
    } else if (action === 'toggle-research') {
      researchOn = !researchOn;
      $('opt-research').textContent = 'Web Research: ' + (researchOn ? 'ON' : 'OFF');
    } else if (action === 'start-job') {
      var title = $('vid-title').value.trim();
      var script = $('vid-script').value.trim();
      if (!title) {
        setMsg('new-msg', 'Enter a title or topic first.', false);
        return;
      }
      setMsg('new-msg', 'Starting on desktop...', true);
      apiRequest('POST', '/jobs', {
        title: title,
        script: script,
        captions: captionsOn ? 'on' : '',
        research: researchOn ? 'on' : '',
        volume: '0.1'
      }, function (err, data) {
        if (err) {
          setMsg('new-msg', err, false);
          return;
        }
        localStorage.setItem(STORAGE_JOB, data.job);
        $('vid-title').value = '';
        $('vid-script').value = '';
        showScreen('job');
      });
    } else if (action === 'refresh-job') {
      refreshJob();
    } else if (action === 'resume-job') {
      var job = localStorage.getItem(STORAGE_JOB) || '';
      if (!job) {
        setMsg('job-msg', 'No job to resume.', false);
        return;
      }
      apiRequest('POST', '/jobs', { resume: job }, function (err) {
        if (err) {
          setMsg('job-msg', err, false);
        } else {
          setMsg('job-msg', 'Job resumed.', true);
          refreshJob();
        }
      });
    } else if (action === 'sched-up') {
      if (dailyCount < 5) dailyCount += 1;
      $('sched-val').textContent = dailyCount + ' / day';
    } else if (action === 'sched-down') {
      if (dailyCount > 1) dailyCount -= 1;
      $('sched-val').textContent = dailyCount + ' / day';
    } else if (action === 'sched-save') {
      setMsg('sched-msg', 'Saving...', true);
      apiRequest('POST', '/schedule', { videos_per_day: dailyCount }, function (err, res) {
        if (err) {
          setMsg('sched-msg', err, false);
        } else {
          dailyCount = res.videos_per_day || dailyCount;
          $('sched-val').textContent = dailyCount + ' / day';
          setMsg('sched-msg', 'Saved: ' + dailyCount + '/day.', true);
        }
      });
    } else if (action === 'save-pair') {
      var url = $('host-url').value.trim().replace(/\/+$/, '');
      var tok = $('host-token').value.trim();
      if (!validUrl(url)) {
        setMsg('pair-msg', 'Enter a valid http://LAN-IP:8765 URL.', false);
        return;
      }
      if (tok.length < 16) {
        setMsg('pair-msg', 'Enter the pairing token shown on your PC.', false);
        return;
      }
      localStorage.setItem(STORAGE_URL, url);
      localStorage.setItem(STORAGE_TOKEN, tok);
      setMsg('pair-msg', 'Testing connection...', true);
      apiRequest('GET', '/license', null, function (err) {
        if (err) {
          setMsg('pair-msg', err, false);
        } else {
          setMsg('pair-msg', 'Paired successfully!', true);
          showScreen('home');
        }
      });
    }
  }

  document.addEventListener('click', function (ev) {
    var target = ev.target;
    if (target && target.getAttribute && target.getAttribute('data-action')) {
      handleAction(target.getAttribute('data-action'));
    }
  });

  document.addEventListener('keydown', function (ev) {
    var key = ev.key;
    var tag = document.activeElement ? document.activeElement.tagName : '';
    var inText = (tag === 'INPUT' || tag === 'TEXTAREA');

    if (key === 'ArrowDown') {
      ev.preventDefault();
      applyFocus(focusIndex + 1);
    } else if (key === 'ArrowUp') {
      ev.preventDefault();
      applyFocus(focusIndex - 1);
    } else if (key === 'Enter') {
      var items = getNavItems();
      var el = items[focusIndex];
      if (el && el.getAttribute('data-action')) {
        ev.preventDefault();
        handleAction(el.getAttribute('data-action'));
      }
    } else if (key === 'SoftLeft' || key === 'F1') {
      ev.preventDefault();
      if (currentScreen === 'home') {
        refreshHome();
      } else {
        showScreen('home');
      }
    } else if (key === 'SoftRight' || key === 'F2') {
      ev.preventDefault();
      if (currentScreen === 'home') {
        showScreen('pair');
      } else {
        showScreen('home');
      }
    } else if (key === 'Backspace' && !inText && currentScreen !== 'home') {
      ev.preventDefault();
      showScreen('home');
    }
  });

  window.addEventListener('load', function () {
    showScreen(getHostUrl() && getToken() ? 'home' : 'pair');
  });
})();
