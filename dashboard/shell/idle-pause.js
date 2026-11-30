// Idle pause: inlined into Streamlit's index.html by docker-entrypoint-dashboard.sh.
//
// An open Streamlit tab keeps a websocket open to the server, and Cloud Run bills
// the instance for the whole time any request (websocket included) is open, even
// when nobody is looking. A tab forgotten overnight kept the dashboard billed
// ~24 h/day (Nov 2026: 577 instance-hours, ~$45). After a stretch with no
// interaction this sends the tab to a static page, which closes the websocket so
// the instance can scale to zero. paused.html sends the visitor back on return.
//
// Plain ES5 with double quotes only: the entrypoint inlines this file as-is.
(function () {
  var HIDDEN_MS = 5 * 60 * 1000;   // tab in the background
  var IDLE_MS = 30 * 60 * 1000;    // tab visible but nobody touching it
  var EVENTS = ["pointerdown", "pointermove", "keydown", "wheel", "touchstart", "scroll"];
  var last = Date.now();

  function touch() { last = Date.now(); }

  function listen(target) {
    for (var i = 0; i < EVENTS.length; i++) {
      target.addEventListener(EVENTS[i], touch, { passive: true, capture: true });
    }
  }

  // Map and other components are same-origin iframes; their events do not reach
  // this window, so watch each one as it appears.
  function listenToFrames() {
    var frames = document.getElementsByTagName("iframe");
    for (var i = 0; i < frames.length; i++) {
      var f = frames[i];
      if (f.getAttribute("data-idle-watch")) continue;
      try {
        if (f.contentWindow && f.contentWindow.document.readyState !== "loading") {
          listen(f.contentWindow);
          f.setAttribute("data-idle-watch", "1");
        }
      } catch (e) {
        f.setAttribute("data-idle-watch", "x");  // cross-origin: cannot watch
      }
    }
  }

  function check() {
    listenToFrames();
    var limit = document.hidden ? HIDDEN_MS : IDLE_MS;
    if (Date.now() - last < limit) return;
    var next = location.pathname + location.search + location.hash;
    location.replace("/paused.html?next=" + encodeURIComponent(next));
  }

  listen(window);
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden) touch();
  });
  setInterval(check, 30 * 1000);
})();
