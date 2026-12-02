/* Quiet for two hours and the session is over; and a session that is closed while
   someone is still working has to say so on the page they are on, not at the login
   form they cannot reach. */

(function () {
    "use strict";

    var IDLE_MS = 2 * 60 * 60 * 1000;      /* two hours without a move */
    var POLL_MS = 15 * 1000;               /* check the session every few seconds */

    var timeoutDialog = document.querySelector("[data-timeout-dialog]");
    var blockedDialog = document.querySelector("[data-blocked-dialog]");
    if (!timeoutDialog && !blockedDialog) {
        return;
    }

    var idleTimer = null;
    var stopped = false;

    function show(dialog) {
        if (!dialog || stopped) {
            return;
        }
        dialog.hidden = false;
        document.body.classList.add("modal-open");
    }

    function signInAgain() {
        stopped = true;
        var meta = document.querySelector('meta[name="csrf-token"]');
        var token = meta ? meta.content : "";
        fetch("/auth/logout", {
            method: "POST",
            headers: { "X-CSRFToken": token, "Accept": "application/json" },
            credentials: "same-origin"
        }).catch(function () { /* the redirect below matters more */ })
          .then(function () { window.location.href = "/auth/login"; });
    }

    function restartIdle() {
        if (stopped) {
            return;
        }
        clearTimeout(idleTimer);
        idleTimer = setTimeout(function () {
            show(timeoutDialog);
        }, IDLE_MS);
    }

    ["mousemove", "mousedown", "keydown", "scroll", "touchstart"].forEach(function (name) {
        document.addEventListener(name, restartIdle, { passive: true });
    });
    restartIdle();

    timeoutDialog && timeoutDialog.addEventListener("click", function (event) {
        if (event.target.closest("[data-timeout-close]")) {
            signInAgain();
        }
    });

    blockedDialog && blockedDialog.addEventListener("click", function (event) {
        if (event.target.closest("[data-blocked-close]")) {
            signInAgain();
        }
    });

    function check() {
        if (stopped) {
            return;
        }
        fetch("/auth/state", { headers: { "Accept": "application/json" }, credentials: "same-origin" })
            .then(function (response) { return response.json(); })
            .then(function (data) {
                if (data.authenticated) {
                    return;
                }
                if (data.active === false) {
                    var name = blockedDialog.querySelector("[data-blocked-name]");
                    var summary = blockedDialog.querySelector("[data-blocked-summary]");
                    if (name) { name.textContent = data.name; }
                    if (summary) { summary.textContent = data.name + " · " + data.email; }
                    show(blockedDialog);
                }
            })
            .catch(function () { /* offline: try again next round */ });
    }

    if (document.querySelector(".site-user")) {
        setInterval(check, POLL_MS);
        check();
    }
}());