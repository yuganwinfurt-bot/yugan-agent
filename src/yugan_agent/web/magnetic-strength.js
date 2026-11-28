/* Continuous pointer preview; the existing range remains the three-value form control. */
(() => {
  const instances = new WeakMap();
  window.YuganMagneticStrength = (input) => {
    if (instances.has(input)) return instances.get(input);
    const surface = input.closest('.magnetic-strength-slider');
    const rail = surface.querySelector('.magnetic-strength-track');
    const labels = ['低', '标准', '高'];
    const clamp = (value) => Math.max(0, Math.min(1, value));
    const nearest = (value) => Math.round(clamp(value) * 2);
    let committed = nearest(Number(input.value) / 2);
    let position = committed / 2;
    let pointer = null, grabOffset = 0, lastX = 0, lastY = 0, rawPosition = position;
    let pauseTimer = 0, frame = 0, target = position, committing = false;
    const state = (value) => { surface.dataset.state = value; };
    const clearPointerFocus = () => surface.removeAttribute('data-pointer-focus');
    const paint = (value) => {
      position = clamp(value);
      surface.style.setProperty('--strength-progress', `${position * 100}%`);
    };
    const clearPause = () => { clearTimeout(pauseTimer); pauseTimer = 0; };
    const stopMotion = () => { cancelAnimationFrame(frame); frame = 0; };
    const point = (clientX) => {
      const box = rail.getBoundingClientRect();
      return clamp((clientX - box.left - grabOffset) / Math.max(1, box.width));
    };
    const snap = (level) => {
      const destination = level / 2;
      clearPause();
      if (frame && target === destination) return;
      stopMotion(); target = destination;
      if (Math.abs(position - target) < 0.00001) { paint(target); state('Settled'); return; }
      const start = position;
      const started = performance.now();
      const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
      state('Snapping');
      const tick = (now) => {
        const elapsed = (now - started) / 1000;
        if (elapsed >= 0.24) { frame = 0; paint(target); state('Settled'); return; }
        // Analytic damped spring: stable even after a slow or skipped animation frame.
        const omega = 38, damping = 0.82;
        const frequency = omega * Math.sqrt(1 - damping * damping);
        const decay = reduced ? Math.exp(-45 * elapsed) * (1 + 45 * elapsed)
          : Math.exp(-damping * omega * elapsed) * (Math.cos(frequency * elapsed)
            + damping * omega / frequency * Math.sin(frequency * elapsed));
        paint(target + (start - target) * decay);
        frame = requestAnimationFrame(tick);
      };
      frame = requestAnimationFrame(tick);
    };
    const pause = () => {
      clearPause();
      pauseTimer = setTimeout(() => {
        if (pointer === null || input.disabled) return;
        state('Pausing');
        pauseTimer = setTimeout(() => {
          if (pointer !== null && !input.disabled) snap(nearest(rawPosition));
        }, 118);
      }, 32);
    };
    const release = () => {
      const captured = pointer;
      pointer = null;
      if (captured !== null && surface.hasPointerCapture(captured)) surface.releasePointerCapture(captured);
    };
    const abort = () => {
      clearPause(); stopMotion(); release();
      paint(committed / 2); state('Idle');
    };
    const sync = () => {
      input.setAttribute('aria-valuetext', labels[nearest(Number(input.value) / 2)]);
      if (committing) return;
      const level = nearest(Number(input.value) / 2);
      if (input.disabled || level !== committed || pointer === null && !frame) {
        clearPause(); stopMotion(); release();
        committed = level; paint(level / 2); state('Idle');
      }
    };
    const commit = (level) => {
      committed = level;
      committing = true;
      input.value = String(level);
      try {
        // Preview/pause never emits these events; the existing form handles only confirmation.
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.dispatchEvent(new Event('change', { bubbles: true }));
      } finally { committing = false; }
    };
    const down = (event) => {
      if (input.disabled || pointer !== null || !event.isPrimary || event.button !== 0) return;
      event.preventDefault();
      clearPause(); stopMotion();
      pointer = event.pointerId; lastX = event.clientX; lastY = event.clientY;
      const box = rail.getBoundingClientRect();
      const center = box.left + position * box.width;
      const onThumb = Math.abs(event.clientX - center) <= 14;
      grabOffset = onThumb ? event.clientX - center : 0;
      rawPosition = point(event.clientX);
      // Scripted focus may inherit :focus-visible from the preceding keyboard interaction.
      surface.setAttribute('data-pointer-focus', '');
      input.focus({ preventScroll: true });
      surface.setPointerCapture(pointer);
      if (onThumb) { state('Dragging'); pause(); }
      else snap(nearest(rawPosition));
    };
    const move = (event) => {
      if (event.pointerId !== pointer || input.disabled || event.clientX === lastX && event.clientY === lastY) return;
      event.preventDefault();
      lastX = event.clientX; lastY = event.clientY;
      clearPause(); stopMotion(); state('Dragging');
      rawPosition = point(event.clientX);
      paint(rawPosition); pause();
    };
    const up = (event) => {
      if (event.pointerId !== pointer) return;
      if (input.disabled) { abort(); return; }
      // Use the pointer's final coordinate, not its paused visual magnet position.
      rawPosition = point(event.clientX);
      const level = nearest(rawPosition);
      clearPause(); release(); snap(level); commit(level);
    };
    const lost = (event) => { if (event.pointerId === pointer) abort(); };
    const key = (event) => {
      clearPointerFocus();
      if (input.disabled) return;
      const directions = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 };
      if (!(event.key in directions) && !['Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      clearPause(); stopMotion(); release();
      const level = event.key === 'Home' ? 0 : event.key === 'End' ? 2
        : Math.max(0, Math.min(2, committed + directions[event.key]));
      snap(level); commit(level);
    };
    const changed = () => { if (!committing) { abort(); sync(); } };
    const hidden = () => { if (document.hidden) abort(); };
    surface.addEventListener('pointerdown', down);
    surface.addEventListener('pointermove', move);
    surface.addEventListener('pointerup', up);
    surface.addEventListener('pointercancel', lost);
    surface.addEventListener('lostpointercapture', lost);
    input.addEventListener('keydown', key);
    input.addEventListener('blur', clearPointerFocus);
    input.addEventListener('input', changed);
    const observer = new MutationObserver(sync);
    observer.observe(input, { attributes: true, attributeFilter: ['disabled'] });
    document.addEventListener('visibilitychange', hidden);
    window.addEventListener('blur', abort);
    const controller = { sync, destroy() {
      abort(); observer.disconnect();
      surface.removeEventListener('pointerdown', down);
      surface.removeEventListener('pointermove', move);
      surface.removeEventListener('pointerup', up);
      surface.removeEventListener('pointercancel', lost);
      surface.removeEventListener('lostpointercapture', lost);
      input.removeEventListener('keydown', key);
      input.removeEventListener('blur', clearPointerFocus);
      clearPointerFocus();
      input.removeEventListener('input', changed);
      document.removeEventListener('visibilitychange', hidden);
      window.removeEventListener('blur', abort);
      instances.delete(input);
    } };
    instances.set(input, controller); paint(position); sync();
    return controller;
  };
})();
