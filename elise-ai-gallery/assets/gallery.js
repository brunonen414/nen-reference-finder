(function () {
  "use strict";

  var config = window.GALLERY_CONFIG || {};
  var data = window.GALLERY_DATA || {};
  var photos = (data.photos || []).slice();
  var total = photos.length;
  var body = document.body;

  photos.forEach(function (p) { p.ar = p.w && p.h ? p.w / p.h : 1.5; });

  // ---------- helpers ----------
  function enc(path) { return String(path).split("/").map(encodeURIComponent).join("/"); }
  function pad(n, len) { n = String(n); while (n.length < len) n = "0" + n; return n; }
  function ext(path) { var m = /\.([a-z0-9]+)$/i.exec(path || ""); return m ? m[1].toLowerCase() : "jpg"; }
  function downloadName(i) {
    var p = photos[i];
    return (config.downloadName || "Photo") + "-" + pad(i + 1, 3) + "." + ext(p.original || p.src);
  }
  // history.pushState can throw on file:// in some browsers; the viewer works without it.
  function hist(method, url) {
    try { history[method](null, "", url); return true; } catch (e) { return false; }
  }
  function cleanUrl() { return location.pathname + location.search; }

  // ---------- text ----------
  var text = {
    title: config.title || "Gallery",
    date: config.date || "",
    credit: config.photographer ? "Photographed by " + config.photographer : "",
    count: total ? total + (total === 1 ? " Photograph" : " Photographs") : "",
    note: config.note || ""
  };
  document.title = text.title + (text.date ? " — " + text.date : "");

  Array.prototype.forEach.call(document.querySelectorAll("[data-bind]"), function (el) {
    var key = el.getAttribute("data-bind");
    if (key === "zip") {
      if (data.zip && total) {
        el.href = enc(data.zip);
        el.setAttribute("download", "");
        el.hidden = false;
      }
      return;
    }
    el.textContent = text[key] || "";
    el.hidden = !text[key];
  });

  // ---------- cover ----------
  var coverImg = document.querySelector(".cover__img");
  var coverIndex = -1;
  if (config.cover && photos[config.cover - 1]) {
    coverIndex = config.cover - 1;
  } else {
    for (var c = 0; c < total; c++) {
      if (photos[c].ar >= 1.2) { coverIndex = c; break; }
    }
    if (coverIndex < 0 && total) coverIndex = 0;
  }
  if (coverIndex >= 0) {
    coverImg.addEventListener("load", function () { coverImg.classList.add("is-loaded"); });
    coverImg.src = enc(photos[coverIndex].src);
  }

  var readied = false;
  function ready() { if (!readied) { readied = true; body.classList.add("is-ready"); } }
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(ready);
  setTimeout(ready, 700);

  // ---------- grid ----------
  var grid = document.querySelector(".grid");

  if (!total) {
    grid.hidden = true;
    document.querySelector(".empty").hidden = false;
    return;
  }

  var tiles = photos.map(function (p, i) {
    var a = document.createElement("a");
    a.className = "tile";
    a.href = enc(p.src);
    a.setAttribute("aria-label", "Open photo " + (i + 1) + " of " + total);

    var img = document.createElement("img");
    img.alt = "";
    img.loading = "lazy";
    img.decoding = "async";
    img.width = p.w;
    img.height = p.h;
    img.addEventListener("load", function () {
      img.classList.add("is-loaded");
      // Safety net: if a rotated photo was measured sideways, trust the decoded image.
      var ar = img.naturalWidth / img.naturalHeight;
      if (ar && Math.abs(ar - p.ar) / p.ar > 0.04) { p.ar = ar; scheduleLayout(true); }
    });
    img.src = enc(p.thumb || p.src);
    a.appendChild(img);

    a.addEventListener("click", function (e) {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
      e.preventDefault();
      open(i);
    });
    return a;
  });

  var lastWidth = 0;

  function targetHeight(w) {
    if (w < 560) return 170;
    if (w < 1000) return 250;
    if (w < 1500) return 320;
    return 380;
  }

  // Justified rows: photos stay in shooting order, each row fills the width exactly.
  function layout(force) {
    var cs = getComputedStyle(grid);
    var W = grid.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    if (!force && Math.abs(W - lastWidth) < 1) return;
    lastWidth = W;

    var gap = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--gap")) || 10;
    var target = targetHeight(W);
    var frag = document.createDocumentFragment();
    var row = [];
    var sum = 0;

    function heightFor(sumAr, n) { return (W - gap * (n - 1)) / sumAr; }

    function flush(isLast) {
      if (!row.length) return;
      var h = heightFor(sum, row.length);
      var fixed = isLast && h > target * 1.1;
      if (fixed) h = target;

      var div = document.createElement("div");
      div.className = fixed ? "row row--last" : "row";
      div.style.height = h.toFixed(2) + "px";
      row.forEach(function (idx) {
        var t = tiles[idx];
        t.style.flex = fixed
          ? "0 0 " + (photos[idx].ar * h).toFixed(2) + "px"
          : photos[idx].ar + " 1 0px";
        div.appendChild(t);
      });
      frag.appendChild(div);
      row = [];
      sum = 0;
    }

    for (var i = 0; i < total; i++) {
      var ar = photos[i].ar;
      var nextSum = sum + ar;
      if (row.length && nextSum * target + gap * row.length >= W) {
        // Close the row either before or after this photo, whichever lands nearer the target height.
        var hWithout = heightFor(sum, row.length);
        var hWith = heightFor(nextSum, row.length + 1);
        if (Math.abs(Math.log(hWithout / target)) < Math.abs(Math.log(hWith / target))) {
          flush(false);
          row.push(i); sum = ar;
        } else {
          row.push(i); sum = nextSum;
          flush(false);
        }
      } else {
        row.push(i); sum = nextSum;
      }
    }
    flush(true);

    grid.textContent = "";
    grid.appendChild(frag);
  }

  var pending = false;
  var pendingForce = false;
  function scheduleLayout(force) {
    pendingForce = pendingForce || !!force;
    if (pending) return;
    pending = true;
    requestAnimationFrame(function () {
      pending = false;
      var f = pendingForce;
      pendingForce = false;
      layout(f);
    });
  }

  layout(true);
  if (window.ResizeObserver) new ResizeObserver(function () { scheduleLayout(false); }).observe(grid);
  else window.addEventListener("resize", function () { scheduleLayout(false); });

  // ---------- lightbox ----------
  var lb = document.querySelector(".lb");
  var lbImg = lb.querySelector(".lb__img");
  var lbStage = lb.querySelector(".lb__stage");
  var lbCount = lb.querySelector(".lb__count");
  var lbDownload = lb.querySelector(".lb__download");
  var btnPrev = lb.querySelector(".lb__nav--prev");
  var btnNext = lb.querySelector(".lb__nav--next");
  var btnClose = lb.querySelector(".lb__close");

  var current = -1;
  var pushed = false;
  var preloaded = {};

  function preload(i) {
    i = (i + total) % total;
    if (preloaded[i]) return;
    preloaded[i] = new Image();
    preloaded[i].src = enc(photos[i].src);
  }

  function show(i) {
    current = (i + total) % total;
    var p = photos[current];
    var src = enc(p.src);
    var shown = current;

    lbImg.classList.add("is-loading");
    var loader = new Image();
    loader.onload = loader.onerror = function () {
      if (shown !== current) return;
      lbImg.src = src;
      lbImg.classList.remove("is-loading");
    };
    loader.src = src;

    lbImg.alt = text.title + ", photo " + (current + 1) + " of " + total;
    lbCount.textContent = (current + 1) + " / " + total;
    lbDownload.href = enc(p.original || p.src);
    lbDownload.setAttribute("download", downloadName(current));

    preload(current + 1);
    preload(current - 1);
    if (!lb.hidden) hist("replaceState", "#" + (current + 1));
  }

  function open(i, fromHistory) {
    var wasHidden = lb.hidden;
    lb.hidden = false;
    body.classList.add("is-locked");
    if (wasHidden && !fromHistory) pushed = hist("pushState", "#" + (i + 1));
    show(i);
    btnClose.focus({ preventScroll: true });
  }

  function close(fromHistory) {
    if (lb.hidden) return;
    lb.hidden = true;
    body.classList.remove("is-locked");
    lbImg.removeAttribute("src");
    if (!fromHistory) {
      if (pushed) history.back();
      else hist("replaceState", cleanUrl());
    }
    pushed = false;
    var t = tiles[current];
    if (t) {
      t.focus({ preventScroll: true });
      t.scrollIntoView({ block: "nearest" });
    }
  }

  function hashIndex() {
    var n = parseInt(location.hash.replace(/^#/, ""), 10);
    return n >= 1 && n <= total ? n - 1 : -1;
  }

  btnPrev.addEventListener("click", function () { show(current - 1); });
  btnNext.addEventListener("click", function () { show(current + 1); });
  btnClose.addEventListener("click", function () { close(false); });
  lbStage.addEventListener("click", function (e) { if (e.target === lbStage) close(false); });

  document.addEventListener("keydown", function (e) {
    if (lb.hidden) return;
    if (e.key === "Escape") { e.preventDefault(); close(false); }
    else if (e.key === "ArrowRight") { e.preventDefault(); show(current + 1); }
    else if (e.key === "ArrowLeft") { e.preventDefault(); show(current - 1); }
    else if (e.key === "Tab") {
      var f = Array.prototype.filter.call(
        lb.querySelectorAll("a[href], button"),
        function (el) { return el.offsetParent !== null; }
      );
      if (!f.length) return;
      var first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });

  // Swipe on touch screens.
  var touchX = 0, touchY = 0;
  lbStage.addEventListener("touchstart", function (e) {
    touchX = e.changedTouches[0].clientX;
    touchY = e.changedTouches[0].clientY;
  }, { passive: true });
  lbStage.addEventListener("touchend", function (e) {
    var dx = e.changedTouches[0].clientX - touchX;
    var dy = e.changedTouches[0].clientY - touchY;
    if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy) * 1.3) show(current + (dx < 0 ? 1 : -1));
    else if (dy > 90 && Math.abs(dy) > Math.abs(dx) * 1.5) close(false);
  }, { passive: true });

  window.addEventListener("popstate", function () {
    var i = hashIndex();
    if (i < 0) close(true);
    else open(i, true);
  });

  // Deep link: index.html#12 opens photo 12.
  var initial = hashIndex();
  if (initial >= 0) open(initial, true);
})();
