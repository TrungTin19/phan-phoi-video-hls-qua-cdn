const view = document.querySelector('#view');
const join = document.querySelector('#join');
const play = document.querySelector('#play');
const stop = document.querySelector('#stop');
const next = document.querySelector('#next');
const ratings = document.querySelector('#rate');
const status = document.querySelector('#status');
const retry = document.querySelector('#retry');
const exportButton = document.querySelector('#export');
let config, participant, session, queueKey, draftsKey, timer, expiry, startupExpiry, sending;
let outbox = [];
let drafts = {};

function persist() {
  try {
    localStorage.setItem(queueKey, JSON.stringify(outbox));
    localStorage.setItem(draftsKey, JSON.stringify(drafts));
  } catch {
    status.textContent = 'Không lưu được bản sao trên trình duyệt. Hãy tải nhật ký để giữ dữ liệu.';
  }
}

function submitSnapshot(phase, send = true) {
  const revision = phase === 'start' ? 0 : session.events.length;
  if (phase === 'final') delete drafts[session.study_trial];
  const record = { phase, revision, session: JSON.parse(JSON.stringify(session)) };
  outbox.push(record);
  persist();
  retry.hidden = false;
  exportButton.hidden = false;
  if (send) void flush();
  return record;
}

async function flush() {
  if (!participant || sending || !outbox.length) return;
  sending = true;
  try {
    while (outbox.length) {
      const record = outbox[0];
      const response = await fetch(config.endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...record, token: participant.token }),
        signal: AbortSignal.timeout(10000)
      });
      if (response.status !== 204) throw new Error(String(response.status));
      outbox.shift();
      persist();
    }
    retry.hidden = true;
    status.textContent = 'Đã gửi dữ liệu của lượt hiện tại.';
  } catch (error) {
    status.textContent = error.message === '403'
      ? 'Mã truy cập bị từ chối. Hãy tải bản sao và báo nhóm nghiên cứu.'
      : 'Dữ liệu đang chờ gửi. Hãy thử lại khi có mạng hoặc tải bản sao.';
  } finally {
    sending = false;
  }
}

function recover(key, fallback) {
  try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; }
}

function markNext() {
  participant.index++;
  try { localStorage.setItem(queueKey + ':index', String(participant.index)); } catch {}
  session = null;
  next.hidden = true;
  ratings.hidden = true;
  stop.hidden = true;
  document.querySelector('#trial').textContent = participant.index < 3
    ? 'Lượt ' + (participant.index + 1) + '/3' : 'Đã thực hiện đủ ba lượt.';
  play.hidden = participant.index >= 3;
  play.disabled = false;
}

if (typeof videojs !== 'function') {
  status.textContent = 'Không tải được trình phát. Hãy kiểm tra kết nối và tải lại trang.';
  join.querySelector('button').disabled = true;
} else {
  const player = videojs('lecture', { fluid: true, aspectRatio: '16:9', controls: false, preload: 'none',
    html5: { vhs: { overrideNative: true }, nativeAudioTracks: false, nativeVideoTracks: false } });
  const recorder = createTrialRecorder(player, sessions => {
    const latest = sessions.at(-1);
    if (latest !== session) return;
    if (!latest.end_reason) {
      if (latest.startup_ms !== null) {
        clearTimeout(startupExpiry);
        void flush();
      }
      return;
    }
    clearInterval(timer);
    clearTimeout(expiry);
    clearTimeout(startupExpiry);
    player.controls(false);
    stop.hidden = true;
    if (latest.end_reason === 'ended') {
      drafts[session.study_trial] = session;
      submitSnapshot('completed');
      ratings.hidden = false;
    } else {
      submitSnapshot('final');
      next.hidden = latest.end_reason === 'withdrawn' || participant.index === 2;
      if (next.hidden) document.querySelector('#trial').textContent = 'Lượt xem đã dừng.';
    }
  });

  join.addEventListener('submit', async event => {
    event.preventDefault();
    const button = join.querySelector('button');
    button.disabled = true;
    const fields = new FormData(join);
    try {
      const response = await fetch('study-config.json', { cache: 'no-store', signal: AbortSignal.timeout(10000) });
      if (!response.ok) throw new Error();
      config = await response.json();
      const code = fields.get('code').trim().toUpperCase();
      const order = config.assignments[code];
      if (!/^[PS]\d{2}$/.test(code) || typeof order !== 'string' || !/^(?!.*(.).*\1)[ABC]{3}$/.test(order)) {
        status.textContent = 'Mã tham gia chưa được phân cho đợt này.';
        return;
      }
      const token = fields.get('token').trim();
      const admission = await fetch(config.endpoint, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ phase: 'join', code, token }), signal: AbortSignal.timeout(10000)
      });
      if (admission.status === 403) {
        status.textContent = 'Mã truy cập chưa khớp với mã tham gia.';
        return;
      }
      if (admission.status !== 204) throw new Error();
      participant = { code, order, carrier: fields.get('carrier'), token, index: -1 };
      queueKey = 'hls:' + config.endpoint + ':' + config.phase + ':' + config.version + ':' + code;
      draftsKey = queueKey + ':ratings';
      outbox = recover(queueKey, []);
      drafts = recover(draftsKey, {});
      const index = Number(recover(queueKey + ':index', 0));
      const latestFinal = outbox.filter(row => row.phase === 'final').at(-1)?.session.study_trial ?? 0;
      participant.index = Math.min(3, Math.max(0, index, latestFinal)) - 1;
      join.reset();
      view.hidden = false;
      join.hidden = true;
      if (config.phase === 'rehearsal') {
        document.querySelector('h1').textContent = 'Diễn tập HLS cục bộ';
      }
      markNext();
      session = drafts[participant.index + 1];
      if (session) {
        play.hidden = true;
        ratings.hidden = false;
      }
      exportButton.hidden = !outbox.length && !session;
      if (outbox.length) void flush();
    } catch {
      status.textContent = 'Không mở được cấu hình thử nghiệm. Hãy thử lại.';
    } finally {
      button.disabled = false;
    }
  });

  play.addEventListener('click', () => {
    play.hidden = true;
    stop.hidden = false;
    player.reset();
    const configuration = participant.order[participant.index];
    const source = '/hls/' + config.version + '/' + configuration + '/master.m3u8';
    recorder.start(source, configuration === 'C' ? 2 : 6, {
      preload: 'none', environment: 'field_' + config.phase, configuration,
      participant_code: participant.code, carrier: participant.carrier,
      study_order: participant.order, study_trial: participant.index + 1
    });
    session = recorder.sessions.at(-1);
    // Defer the API call so it cannot compete with the initial HLS download.
    submitSnapshot('start', false);
    player.src({ src: source, type: 'application/x-mpegURL' });
    player.controls(true);
    const attempt = session;
    player.play()?.catch(error => {
      if (session !== attempt || attempt.end_reason) return;
      attempt.play_error = error.name;
      recorder.finish('play_rejected');
    });
    if (attempt.end_reason) return;
    if (attempt.startup_ms === null) {
      startupExpiry = setTimeout(() => {
        recorder.finish('view_timeout');
        player.pause();
      }, 30000);
    }
    expiry = setTimeout(() => {
      if (session && !session.end_reason) {
        recorder.finish('view_timeout');
        player.pause();
      }
    }, 600000);
    timer = setInterval(() => {
      recorder.checkpoint();
      submitSnapshot('progress');
    }, 30000);
  });
  stop.addEventListener('click', () => {
    recorder.finish('withdrawn');
    player.pause();
  });
  next.addEventListener('click', markNext);
  ratings.addEventListener('submit', event => {
    event.preventDefault();
    const fields = new FormData(ratings);
    session.smoothness = Number(fields.get('smoothness'));
    session.clarity = Number(fields.get('clarity'));
    submitSnapshot('final');
    ratings.reset();
    markNext();
  });
  window.addEventListener('pagehide', () => {
    if (session && !session.end_reason) {
      recorder.checkpoint();
      const body = JSON.stringify({ ...submitSnapshot('progress', false), token: participant.token });
      if (new Blob([body]).size <= 48000) {
        void fetch(config.endpoint, { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body, keepalive: true }).catch(() => {});
      }
    }
  });
}

window.addEventListener('online', flush);
retry.addEventListener('click', flush);
exportButton.addEventListener('click', () => {
  const url = URL.createObjectURL(new Blob([JSON.stringify({ outbox, drafts }, null, 2)], { type: 'application/json' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'hls-chua-dong-bo.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
