/* Drawn signatures stay in the form as bounded, normalized stroke coordinates. */
(() => {
  const MAX_STROKES = 100;
  const MAX_POINTS = 1000;
  const MAX_CANVAS_PIXELS = 1500000;
  const SIGNATURE_RATIO = 1000 / 300;
  let expandedPad = null;
  let orientationOwner = null;
  let fullscreenOwner = null;
  let editorSequence = 0;
  const clamp = value => Math.max(0, Math.min(1, value));
  const round = value => Math.round(value * 1000) / 1000;

  function meaningful(strokes) {
    let distance = 0;
    for (const stroke of strokes) {
      for (let i = 1; i < stroke.length; i++) {
        distance += Math.hypot(stroke[i][0] - stroke[i - 1][0], stroke[i][1] - stroke[i - 1][1]);
      }
    }
    return distance >= 0.025;
  }

  function readStrokes(value) {
    if (!value) return [];
    try {
      const strokes = JSON.parse(value);
      if (!Array.isArray(strokes) || strokes.length > MAX_STROKES) return [];
      let count = 0;
      const valid = strokes.every(stroke => Array.isArray(stroke) && stroke.length >= 2 && stroke.every(point => {
        count++;
        return Array.isArray(point) && point.length === 2 && point.every(number => typeof number === "number" && Number.isFinite(number) && number >= 0 && number <= 1);
      }));
      return valid && count <= MAX_POINTS ? strokes : [];
    } catch (_) { return []; }
  }

  function compact(strokes) {
    let total = strokes.reduce((sum, stroke) => sum + stroke.length, 0);
    while (total > MAX_POINTS) {
      strokes.forEach((stroke, i) => {
        if (stroke.length <= 2) return;
        strokes[i] = stroke.filter((_, index) => index % 2 === 0 || index === stroke.length - 1);
      });
      const nextTotal = strokes.reduce((sum, stroke) => sum + stroke.length, 0);
      if (nextTotal === total) break;
      total = nextTotal;
    }
  }

  function initializePad(pad) {
    const canvas = pad.querySelector("canvas");
    const field = pad.querySelector("[data-signature-value]");
    const clear = pad.querySelector("[data-signature-clear]");
    const state = pad.querySelector("[data-signature-state]");
    const stage = pad.querySelector("[data-signature-stage]");
    const expand = pad.querySelector("[data-signature-expand]");
    const close = pad.querySelector("[data-signature-close]");
    const done = pad.querySelector("[data-signature-done]");
    const footer = pad.querySelector("[data-signature-footer]");
    const context = canvas && canvas.getContext("2d");
    if (!context || !field) return;
    let strokes = readStrokes(field.value), active = null, pointerId = null, drawingRect = null;
    let size = { width: 0, height: 0 }, expanded = false, restoredFocus = null;
    let landscapeFallback = false, drawingRotated = false, viewportSession = null;
    let background = [], scrollState = null, placeholder = null, formAssociation = null;
    const form = field.form;

    function paintStyle() {
      context.strokeStyle = "#19243a";
      context.lineWidth = 2.3;
      context.lineCap = "round";
      context.lineJoin = "round";
    }

    function redraw() {
      context.clearRect(0, 0, size.width, size.height);
      paintStyle();
      for (const stroke of strokes) {
        if (stroke.length < 2) continue;
        context.beginPath();
        context.moveTo(stroke[0][0] * size.width, stroke[0][1] * size.height);
        for (let i = 1; i < stroke.length; i++) context.lineTo(stroke[i][0] * size.width, stroke[i][1] * size.height);
        context.stroke();
      }
    }

    function sync() {
      field.value = meaningful(strokes) ? JSON.stringify(strokes) : "";
      if (state) state.textContent = field.value ? pad.dataset.signedLabel : pad.dataset.emptyLabel;
      pad.classList.toggle("signature-invalid", false);
      field.dispatchEvent(new Event("change", { bubbles: true }));
    }

    function point(event) {
      const rect = drawingRect || canvas.getBoundingClientRect();
      // A CSS-rotated editor has a vertical client rectangle but stores its
      // horizontal, unrotated drawing coordinates for the form and receipt.
      if (drawingRect ? drawingRotated : landscapeFallback) {
        return [round(clamp((event.clientY - rect.top) / rect.height)), round(clamp(1 - (event.clientX - rect.left) / rect.width))];
      }
      return [round(clamp((event.clientX - rect.left) / rect.width)), round(clamp((event.clientY - rect.top) / rect.height))];
    }

    function releasePointer() {
      const id = pointerId;
      pointerId = null;
      drawingRect = null;
      drawingRotated = false;
      if (id !== null && canvas.hasPointerCapture(id)) {
        try { canvas.releasePointerCapture(id); } catch (_) { /* A cancelled touch may already be released. */ }
      }
    }

    function commit() {
      if (active && active.length >= 2) strokes.push(active);
      active = null;
      releasePointer();
      compact(strokes);
      sync();
    }

    function layoutExpanded() {
      if (!expanded) return;
      const viewport = window.visualViewport;
      const width = viewport && viewport.width || window.innerWidth || document.documentElement.clientWidth;
      const height = viewport && viewport.height || window.innerHeight || document.documentElement.clientHeight;
      const left = viewport && viewport.offsetLeft || 0;
      const top = viewport && viewport.offsetTop || 0;
      pad.style.setProperty("--signature-viewport-width", width + "px");
      pad.style.setProperty("--signature-viewport-height", height + "px");
      pad.style.setProperty("--signature-viewport-left", left + "px");
      pad.style.setProperty("--signature-viewport-top", top + "px");
      const rotated = Boolean(width && height && height > width);
      if (rotated !== landscapeFallback && active) commit();
      landscapeFallback = rotated;
      pad.classList.toggle("signature-landscape-fallback", rotated);
      if (rotated) {
        pad.style.setProperty("--signature-landscape-width", height + "px");
        pad.style.setProperty("--signature-landscape-height", width + "px");
        pad.style.setProperty("--signature-screen-left", (left + width / 2) + "px");
        pad.style.setProperty("--signature-screen-top", (top + height / 2) + "px");
      }
    }

    function resizeCanvas() {
      layoutExpanded();
      if (expanded && stage) {
        const available = stage.getBoundingClientRect();
        const stageWidth = landscapeFallback ? available.height : available.width;
        const stageHeight = landscapeFallback ? available.width : available.height;
        const width = Math.max(0, Math.min(stageWidth - 2, (stageHeight - 2) * SIGNATURE_RATIO));
        canvas.style.width = width + "px";
        canvas.style.height = width / SIGNATURE_RATIO + "px";
      }
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const logicalWidth = landscapeFallback ? rect.height : rect.width;
      const logicalHeight = landscapeFallback ? rect.width : rect.height;
      const ratio = Math.min(window.devicePixelRatio || 1, 2, Math.sqrt(MAX_CANVAS_PIXELS / (logicalWidth * logicalHeight)));
      const width = Math.max(1, Math.floor(logicalWidth * ratio));
      const height = Math.max(1, Math.floor(logicalHeight * ratio));
      if (logicalWidth === size.width && logicalHeight === size.height && canvas.width === width && canvas.height === height) return;
      if (active) commit();
      size = { width: logicalWidth, height: logicalHeight };
      if (canvas.width !== width || canvas.height !== height) {
        // Release the previous backing surface before allocating its replacement.
        canvas.width = 0;
        canvas.height = height;
        canvas.width = width;
      }
      context.setTransform(width / logicalWidth, 0, 0, height / logicalHeight, 0, 0);
      redraw();
    }

    function appendPoint(event) {
      const next = point(event), last = active[active.length - 1];
      if (Math.hypot(next[0] - last[0], next[1] - last[1]) < 0.002) return;
      active.push(next);
      if (active.length > MAX_POINTS) active = active.filter((_, index) => index % 2 === 0 || index === active.length - 1);
      // Only paint the new segment: no canvas allocation or full signature replay while drawing.
      context.beginPath();
      context.moveTo(last[0] * size.width, last[1] * size.height);
      context.lineTo(next[0] * size.width, next[1] * size.height);
      context.stroke();
    }

    canvas.addEventListener("pointerdown", event => {
      if (pointerId !== null || event.button > 0 || strokes.length >= MAX_STROKES) return;
      drawingRect = canvas.getBoundingClientRect();
      if (!drawingRect.width || !drawingRect.height) { drawingRect = null; return; }
      drawingRotated = landscapeFallback;
      event.preventDefault();
      // A stroke belongs to the canvas, never to navigation or touch gestures
      // registered on an ancestor. Pointer capture remains on this canvas only.
      event.stopPropagation();
      pointerId = event.pointerId;
      active = [point(event)];
      canvas.setPointerCapture(pointerId);
    });

    canvas.addEventListener("pointermove", event => {
      if (pointerId !== event.pointerId || !active) return;
      event.preventDefault();
      event.stopPropagation();
      const samples = typeof event.getCoalescedEvents === "function" ? event.getCoalescedEvents() : [];
      // Keep each pointer event bounded even when a device supplies many coalesced samples.
      samples.slice(-8).forEach(appendPoint);
      appendPoint(event);
    });

    function finish(event) {
      if (pointerId !== event.pointerId || !active) return;
      event.stopPropagation();
      if (event.type === "pointerup") appendPoint(event);
      commit();
    }

    canvas.addEventListener("pointerup", finish);
    canvas.addEventListener("pointercancel", finish);
    canvas.addEventListener("lostpointercapture", event => {
      if (pointerId !== event.pointerId || !active) return;
      event.stopPropagation();
      commit();
    });
    canvas.addEventListener("click", event => {
      event.preventDefault();
      event.stopPropagation();
    });
    if (clear) clear.addEventListener("click", () => {
      strokes = [];
      active = null;
      releasePointer();
      sync();
      redraw();
      canvas.focus();
    });

    function exitNativeFullscreen(session) {
      if (fullscreenOwner !== session) return;
      // Keep ownership of a pending request so its late resolution can release
      // fullscreen after the user has already closed the editor.
      if (document.fullscreenElement !== document.documentElement) {
        if (!session.requestPending) fullscreenOwner = null;
        return;
      }
      fullscreenOwner = null;
      if (typeof document.exitFullscreen !== "function") return;
      try { Promise.resolve(document.exitFullscreen()).catch(() => {}); } catch (_) { /* The browser may already be leaving fullscreen. */ }
    }

    function releaseOrientation(session) {
      if (orientationOwner !== session) return;
      orientationOwner = null;
      const orientation = window.screen && window.screen.orientation;
      try { if (orientation && typeof orientation.unlock === "function") orientation.unlock(); } catch (_) { /* Unsupported or already unlocked. */ }
    }

    async function enterNativeLandscape(session) {
      // Tablets already have ample browser space. Keep the editor inside that
      // viewport instead of taking over the OS display or changing its mode.
      if ((window.innerWidth || document.documentElement.clientWidth) > 760) return;
      // Fullscreen must be requested by the opening click. Orientation locking
      // is optional: the rotated editor works while awaiting it or if denied.
      // Browsers force transform:none on the fullscreen element. Use the root
      // as the native surface, leaving the signature editor free to rotate.
      const target = document.documentElement;
      if (typeof target.requestFullscreen !== "function" || document.fullscreenElement) return;
      fullscreenOwner = session;
      session.requestPending = true;
      try {
        await target.requestFullscreen();
        session.requestPending = false;
        if (viewportSession !== session) {
          exitNativeFullscreen(session);
          return;
        }
        session.nativeEntered = document.fullscreenElement === target && fullscreenOwner === session;
        const orientation = window.screen && window.screen.orientation;
        if (session.nativeEntered && orientation && typeof orientation.lock === "function") {
          orientationOwner = session;
          await orientation.lock("landscape");
          if (viewportSession !== session) releaseOrientation(session);
        }
      } catch (_) {
        session.requestPending = false;
        if (fullscreenOwner === session && document.fullscreenElement !== target) fullscreenOwner = null;
        /* Portrait browsers retain the landscape CSS fallback. */
      }
      if (viewportSession === session) resizeCanvas();
    }

    function closeExpanded() {
      if (!expanded) return;
      commit();
      const session = viewportSession;
      viewportSession = null;
      expanded = false;
      expandedPad = null;
      releaseOrientation(session);
      exitNativeFullscreen(session);
      landscapeFallback = false;
      pad.classList.remove("is-expanded", "signature-landscape-fallback");
      ["--signature-landscape-width", "--signature-landscape-height", "--signature-screen-left", "--signature-screen-top",
        "--signature-viewport-width", "--signature-viewport-height", "--signature-viewport-left", "--signature-viewport-top"].forEach(property => pad.style.removeProperty(property));
      pad.removeAttribute("role");
      pad.removeAttribute("aria-modal");
      pad.removeAttribute("aria-labelledby");
      expand.hidden = false;
      expand.setAttribute("aria-expanded", "false");
      if (close) close.hidden = true;
      if (footer) footer.hidden = true;
      background.forEach(({ element, inert, ariaHidden }) => {
        element.inert = inert;
        if (ariaHidden === null) element.removeAttribute("aria-hidden");
        else element.setAttribute("aria-hidden", ariaHidden);
      });
      background = [];
      // Return the editor to its form before restoring focus or validating it.
      if (placeholder?.parentNode) {
        placeholder.parentNode.insertBefore(pad, placeholder);
        placeholder.remove();
      }
      placeholder = null;
      if (formAssociation) {
        if (formAssociation.fieldAttribute === null) field.removeAttribute("form");
        else field.setAttribute("form", formAssociation.fieldAttribute);
        if (formAssociation.generatedId && form.id === formAssociation.generatedId) form.removeAttribute("id");
      }
      formAssociation = null;
      document.documentElement.classList.remove("signature-screen-open");
      if (scrollState) {
        Object.entries(scrollState.styles).forEach(([property, value]) => { document.body.style[property] = value; });
        const previousBehavior = document.documentElement.style.scrollBehavior;
        document.documentElement.style.scrollBehavior = "auto";
        window.scrollTo(scrollState.left, scrollState.top);
        document.documentElement.style.scrollBehavior = previousBehavior;
        scrollState = null;
      }
      canvas.style.removeProperty("width");
      canvas.style.removeProperty("height");
      // Reallocate down to the small inline surface immediately, before a photo can be opened.
      resizeCanvas();
      if (restoredFocus && restoredFocus.isConnected !== false) restoredFocus.focus({ preventScroll: true });
    }

    function openExpanded() {
      if (expanded) return;
      if (expandedPad) expandedPad();
      commit();
      // Safari does not always focus a button tapped while a text input is active.
      // Returning to that input would reopen the keyboard after signing.
      restoredFocus = expand || document.activeElement;
      expanded = true;
      viewportSession = { nativeEntered: false };
      expandedPad = closeExpanded;
      // Safari clips fixed descendants of animated panels. Mount at body level,
      // retaining the hidden value's form owner while the editor is detached.
      placeholder = document.createComment("signature-editor");
      pad.parentNode.insertBefore(placeholder, pad);
      if (form) {
        formAssociation = {fieldAttribute:field.getAttribute("form"),generatedId:null};
        if (!form.id) {
          let id;
          do { id = "signature-form-" + (++editorSequence); } while (document.getElementById(id));
          form.id = id; formAssociation.generatedId = id;
        }
        field.setAttribute("form", form.id);
      }
      document.body.appendChild(pad);
      Array.from(document.body.children).forEach(element => {
        if (element === pad || ["SCRIPT", "STYLE", "LINK"].includes(element.tagName)) return;
        background.push({element, inert:element.inert, ariaHidden:element.getAttribute("aria-hidden")});
        element.inert = true;
        element.setAttribute("aria-hidden", "true");
      });
      scrollState = { top: window.scrollY || 0, left: window.scrollX || 0, styles: {} };
      ["position", "top", "left", "width"].forEach(property => { scrollState.styles[property] = document.body.style[property]; });
      document.body.style.position = "fixed";
      document.body.style.top = -scrollState.top + "px";
      document.body.style.left = -scrollState.left + "px";
      document.body.style.width = "100%";
      document.documentElement.classList.add("signature-screen-open");
      pad.classList.add("is-expanded");
      pad.setAttribute("role", "dialog");
      pad.setAttribute("aria-modal", "true");
      pad.setAttribute("aria-labelledby", canvas.getAttribute("aria-labelledby"));
      expand.hidden = true;
      expand.setAttribute("aria-expanded", "true");
      if (close) close.hidden = false;
      if (footer) footer.hidden = false;
      resizeCanvas();
      canvas.focus({ preventScroll: true });
      enterNativeLandscape(viewportSession);
    }

    if (expand) expand.addEventListener("click", openExpanded);
    if (close) close.addEventListener("click", closeExpanded);
    if (done) done.addEventListener("click", closeExpanded);
    pad.addEventListener("keydown", event => {
      if (!expanded) return;
      if (event.key === "Escape") { event.preventDefault(); closeExpanded(); }
      if (event.key === "Tab") {
        const controls = [clear, close, canvas, done].filter(element => element && !element.hidden && !element.disabled);
        const first = controls[0], last = controls[controls.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
      }
    });
    document.addEventListener("focusin", event => {
      if (expanded && !pad.contains(event.target)) canvas.focus({ preventScroll: true });
    });
    document.addEventListener("fullscreenchange", () => {
      if (!expanded || !viewportSession) return;
      if (document.fullscreenElement === document.documentElement && fullscreenOwner === viewportSession) {
        viewportSession.nativeEntered = true;
        resizeCanvas();
      } else if (viewportSession.nativeEntered) closeExpanded();
    });

    if (form) form.addEventListener("submit", event => {
      if (active) commit();
      if (expanded) closeExpanded();
      if (pad.dataset.required === "true" && !meaningful(strokes)) {
        event.preventDefault();
        pad.classList.add("signature-invalid");
        if (state) state.textContent = pad.dataset.requiredMessage;
        canvas.focus();
      }
    });

    sync();
    resizeCanvas();
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(resizeCanvas).observe(stage || canvas);
    window.addEventListener("resize", resizeCanvas);
    const orientation = window.screen && window.screen.orientation;
    if (orientation && typeof orientation.addEventListener === "function") orientation.addEventListener("change", resizeCanvas);
    if (window.visualViewport) {
      window.visualViewport.addEventListener("resize", resizeCanvas);
      window.visualViewport.addEventListener("scroll", resizeCanvas);
    }
    window.addEventListener("pagehide", closeExpanded);
  }

  function initializeIntake(form) {
    const section = form.querySelector("[data-intake-device]");
    if (!section) return;
    function update() {
      const choice = form.querySelector('input[name="completion"]:checked');
      const full = choice && choice.value === "customer";
      section.hidden = false;
      section.querySelectorAll("input,select,textarea,button").forEach(field => { field.disabled = false; });
      section.querySelectorAll("[data-intake-required]").forEach(field => { field.required = Boolean(full); });
      window.dispatchEvent(new Event("resize"));
    }
    form.querySelectorAll('input[name="completion"]').forEach(choice => choice.addEventListener("change", update));
    update();
  }

  document.querySelectorAll("[data-signature-pad]").forEach(initializePad);
  document.querySelectorAll("[data-intake-form]").forEach(initializeIntake);
})();
