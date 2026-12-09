function summarizeStartup(sessions) {
  const rows = [];
  for (const seconds of [2, 6]) {
    for (const method of ['first_video_frame', 'playing_fallback']) {
      const values = sessions
        .filter(s => s.segment_seconds === seconds && s.startup_method === method &&
          Number.isFinite(s.startup_ms) && s.startup_ms >= 0)
        .map(s => s.startup_ms)
        .sort((a, b) => a - b);
      if (!values.length) continue;
      const middle = Math.floor(values.length / 2);
      const median = values.length % 2 ? values[middle] : (values[middle - 1] + values[middle]) / 2;
      rows.push({ seconds, method, count: values.length, median });
    }
  }
  return rows;
}

function observeHlsResources(source, startedAt) {
  const summary = {
    scope: 'completed_hls_requests_started_after_play',
    status: 'unsupported', requests: 0, requests_with_sizes: 0,
    observed_transfer_bytes: null, observed_body_bytes: null,
    segment_requests_by_resolution: {}
  };
  if (typeof PerformanceObserver === 'undefined' ||
      !PerformanceObserver.supportedEntryTypes?.includes('resource')) return () => summary;

  const playlist = new URL(source, location.href);
  const cloud = playlist.pathname.startsWith('/hls/');
  if (cloud) summary.cache_requests = [];
  const directory = playlist.pathname.slice(0, playlist.pathname.lastIndexOf('/') + 1);
  function count(entries, endedAt) {
    for (const entry of entries) {
      if (entry.startTime < startedAt || entry.responseEnd > endedAt) continue;
      const url = new URL(entry.name);
      if (url.origin !== playlist.origin || !url.pathname.startsWith(directory)) continue;
      const path = url.pathname.slice(directory.length);
      if (!/\.(m3u8|ts|m4s|mp4)$/i.test(path)) continue;
      summary.requests++;
      if (cloud) {
        const timing = entry.serverTiming || [];
        const find = name => timing.find(metric => metric.name === name)?.description ?? null;
        const status = ['hit', 'miss', 'refresh'].find(value =>
          timing.some(metric => metric.name === 'cdn-cache-' + value)) || 'unknown';
        summary.cache_requests.push({ path, status, pop: find('cdn-pop'), layer: find('cdn-hit-layer'),
          browser_cache: entry.encodedBodySize > 0 && entry.transferSize === 0 });
      }
      // A nonempty body distinguishes known local-cache transfers from hidden sizes.
      if (entry.encodedBodySize > 0 && Number.isFinite(entry.transferSize)) {
        summary.requests_with_sizes++;
        summary.observed_transfer_bytes = (summary.observed_transfer_bytes ?? 0) + entry.transferSize;
        summary.observed_body_bytes = (summary.observed_body_bytes ?? 0) + entry.encodedBodySize;
      }
      const resolution = /^(\d+p)\/.*\.(ts|m4s)$/i.exec(path)?.[1];
      if (resolution) {
        const counts = summary.segment_requests_by_resolution;
        counts[resolution] = (counts[resolution] || 0) + 1;
      }
    }
  }

  const observer = new PerformanceObserver(list => count(list.getEntries(), Infinity));
  observer.observe({ type: 'resource' });
  return endedAt => {
    count(observer.takeRecords(), endedAt);
    observer.disconnect();
    summary.status = !summary.requests ? 'no_entries' :
      !summary.requests_with_sizes ? 'sizes_unavailable' :
      summary.requests_with_sizes < summary.requests ? 'partial' : 'observed';
    return summary;
  };
}

function createTrialRecorder(player, onUpdate) {
  const sessions = [];
  let active = null;
  let origin = 0;
  let video = null;
  let frameId = null;
  let stopResourceObservation;

  function record(type, detail = {}) {
    if (!active) return;
    const elapsed = Math.round(performance.now() - origin);
    const position = player.currentTime();
    active.events.push({
      event_id: active.session_id + '-' + (active.events.length + 1),
      type, elapsed_ms: elapsed,
      position_s: Number.isFinite(position) ? position : null,
      ...detail
    });
    return elapsed;
  }

  function finish(reason) {
    if (!active) return;
    active.hls_resources = stopResourceObservation(performance.now());
    record('session_end', { reason });
    active.end_reason = reason;
    if (frameId !== null) video.cancelVideoFrameCallback(frameId);
    frameId = null;
    active = null;
    onUpdate(sessions);
  }

  function firstFrame(method) {
    if (!active || active.startup_ms !== null) return;
    active.startup_ms = record(method);
    active.startup_method = method;
    onUpdate(sessions);
  }

  function start(source, seconds, details = {}) {
    finish('new_trial');
    origin = performance.now();
    active = {
      session_id: crypto.randomUUID(), started_at: new Date().toISOString(),
      source, segment_seconds: seconds, preload: 'metadata', environment: 'local',
      startup_ms: null, startup_method: null, end_reason: null, events: [], ...details
    };
    sessions.push(active);
    stopResourceObservation = observeHlsResources(source, origin);
    record('play_request');
    video = player.el().querySelector('video');
    if (video && typeof video.requestVideoFrameCallback === 'function') {
      frameId = video.requestVideoFrameCallback(() => {
        frameId = null;
        firstFrame('first_video_frame');
      });
    }
    onUpdate(sessions);
  }

  for (const type of ['play','playing','waiting','pause','seeking','seeked','ended','error']) {
    player.on(type, () => {
      if (!active) return;
      record(type, type === 'error' ? { code: player.error()?.code ?? null } : {});
      if (type === 'playing' && !video?.requestVideoFrameCallback) firstFrame('playing_fallback');
      if (type === 'ended' || type === 'error') finish(type);
      else if (!active.batch_id && active.startup_ms === null) {
        const position = player.currentTime();
        // HLS can seek to its initial presentation timestamp before playback starts.
        const startupSeek = type === 'seeking' && position >= 0 && position <= 1;
        if (type === 'pause' || (type === 'seeking' && !startupSeek)) finish('interrupted_startup');
      }
    });
  }
  document.addEventListener('visibilitychange', () => record('visibility', { state: document.visibilityState }));
  for (const type of ['online','offline']) window.addEventListener(type, () => record(type));
  return { start, finish, sessions, checkpoint: () => record('checkpoint') };
}
