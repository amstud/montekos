/* Continuous QR reader. One small reusable frame, one decode at a time. */
(() => {
  "use strict";
  const t = value => window.MONTEK_I18N?.[value] || value;
  const available = () => window.isSecureContext && !!navigator.mediaDevices?.getUserMedia;

  function create({video, onRead, onStatus = () => {}, onState = () => {},
    hint = "Placez le QR dans le cadre. Le dossier s’ouvre automatiquement."}) {
    const canvas = document.createElement("canvas");
    const context = canvas.getContext("2d", {willReadFrequently:true, alpha:false});
    let stream = null, timer = null, epoch = 0, pending = false, detector = null;
    let detectorChecked = false, detectorFailed = false;
    const say = value => onStatus(t(value));
    const state = () => onState({active:!!stream, pending});

    function stop() {
      epoch++;
      if (timer !== null) clearTimeout(timer);
      timer = null;
      if (stream) stream.getTracks().forEach(track => track.stop());
      stream = null;
      pending = false;
      video.srcObject = null;
      video.hidden = true;
      // Release the scratch buffer when leaving a scanner or opening another form.
      canvas.width = canvas.height = 1;
      state();
    }
    function frame(source) {
      const width = source.videoWidth || source.naturalWidth || source.width;
      const height = source.videoHeight || source.naturalHeight || source.height;
      if (!width || !height || !context) return false;
      const scale = Math.min(1, 960 / Math.max(width, height));
      const targetWidth = Math.max(1, Math.round(width * scale));
      const targetHeight = Math.max(1, Math.round(height * scale));
      if (canvas.width !== targetWidth) canvas.width = targetWidth;
      if (canvas.height !== targetHeight) canvas.height = targetHeight;
      context.drawImage(source, 0, 0, targetWidth, targetHeight);
      return true;
    }
    function decodePixels() {
      if (typeof window.jsQR !== "function") {
        if (!detector) throw new Error(t("Le lecteur QR n’a pas pu être chargé."));
        return null;
      }
      const pixels = context.getImageData(0, 0, canvas.width, canvas.height);
      const result = window.jsQR(pixels.data, pixels.width, pixels.height, {inversionAttempts:"attemptBoth"});
      return result?.data || null;
    }
    function decodeImage(source) {
      return frame(source) ? decodePixels() : null;
    }
    async function prepareDetector() {
      if (detectorChecked) return;
      detectorChecked = true;
      if (!window.BarcodeDetector) return;
      try {
        const formats = await window.BarcodeDetector.getSupportedFormats();
        if (formats.includes("qr_code")) detector = new window.BarcodeDetector({formats:["qr_code"]});
      } catch (_) { /* jsQR works on browsers without a native QR detector. */ }
    }
    async function scan(token) {
      if (token !== epoch || !stream) return;
      if (video.readyState >= 2 && frame(video)) {
        try {
          let payloads = [];
          if (detector && !detectorFailed) {
            try {
              const results = await detector.detect(canvas);
              payloads = results.map(result => result.rawValue).filter(value => typeof value === "string" && value);
            } catch (_) { detectorFailed = true; }
          }
          if (token !== epoch || !stream) return;
          for (const payload of payloads) {
            if (onRead(payload) === true) { stop(); return; }
            if (token !== epoch || !stream) return;
          }
          // Try every native result: an unrelated QR beside a dossier must not
          // mask the useful one. The bundled decoder covers native misses too.
          const decoded = decodePixels();
          if (decoded && !payloads.includes(decoded) && onRead(decoded) === true) { stop(); return; }
        } catch (error) {
          if (token !== epoch) return;
          say(error.message || "Caméra indisponible.");
          stop();
          return;
        }
      }
      if (token === epoch && stream) timer = setTimeout(() => scan(token), 180);
    }
    async function start() {
      if (pending) return;
      if (!available()) {
        stop();
        say(window.isSecureContext ? "Ce navigateur ne prend pas en charge la caméra en direct." :
          "La caméra en direct nécessite HTTPS sur téléphone.");
        return;
      }
      stop();
      const token = epoch;
      pending = true;
      state();
      say("Autorisez la caméra pour scanner le QR.");
      try {
        let result;
        try {
          result = await navigator.mediaDevices.getUserMedia({video:{
            facingMode:{ideal:"environment"}, width:{ideal:960,max:1280}, height:{ideal:720,max:960},
            frameRate:{ideal:15,max:24}
          },audio:false});
        } catch (error) {
          if (token !== epoch) return;
          if (!["OverconstrainedError","ConstraintNotSatisfiedError"].includes(error.name)) throw error;
          // Some phone cameras expose only one resolution or frame rate. The
          // decoder remains bounded even when their stream cannot be reduced.
          result = await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:"environment"},
            width:{ideal:960},height:{ideal:720},frameRate:{ideal:15}},audio:false});
        }
        if (token !== epoch) { result.getTracks().forEach(track => track.stop()); return; }
        stream = result;
        video.srcObject = result;
        video.hidden = false;
        await video.play();
        if (token !== epoch || !stream) return;
        await prepareDetector();
        if (token !== epoch || !stream) return;
        pending = false;
        state();
        say(hint);
        scan(token);
      } catch (error) {
        if (token !== epoch) return;
        stop();
        const messages = {
          NotAllowedError:"Autorisez la caméra dans les réglages du navigateur, puis réessayez.",
          NotFoundError:"Aucune caméra disponible.",
          NotReadableError:"Fermez les autres applications qui utilisent la caméra, puis réessayez.",
          OverconstrainedError:"La caméra ne prend pas en charge ce mode. Réessayez."
        };
        say(messages[error.name] || "Caméra indisponible.");
      } finally {
        if (token === epoch) { pending = false; state(); }
      }
    }
    return {start, stop, decodeImage};
  }
  window.MONTEK_QR_CAMERA = {create, available};
})();
