/* Any form that needs a last look asks in the site dialog first. Without this
   script the form submits straight away, as it did before. */

(function () {
    "use strict";

    var dialog = document.querySelector("[data-confirm-dialog]");
    if (!dialog) {
        return;
    }

    var summary = dialog.querySelector("[data-confirm-summary]");
    var heading = dialog.querySelector("[data-confirm-heading]");
    var note = dialog.querySelector("[data-confirm-note]");
    var confirmButton = dialog.querySelector("[data-confirm-submit]");
    var backButton = dialog.querySelector("[data-confirm-back]");
    var pending = null;
    var agreed = false;

    // Pages that need several questions keep one dialog and hand it the copy
    // through data attributes; without them the markup above is used as is.
    var defaults = {
        heading: heading ? heading.innerHTML : "",
        note: note ? note.innerHTML : "",
        label: confirmButton.textContent,
        className: confirmButton.className
    };

    function applyCopy(form) {
        if (heading) {
            heading.innerHTML = form.dataset.confirmHeading || defaults.heading;
        }
        if (note) {
            note.innerHTML = form.dataset.confirmNote || defaults.note;
        }
        confirmButton.textContent = form.dataset.confirmLabel || defaults.label;
        var tone = form.dataset.confirmTone;
        confirmButton.className = tone === "danger" ? "btn btn--danger"
            : tone === "ok" ? "btn btn--ok"
            : tone === "primary" ? "btn btn--primary"
            : defaults.className;
    }

    function open(form) {
        pending = form;
        agreed = false;
        if (summary) {
            summary.textContent = form.dataset.summary || "";
        }
        applyCopy(form);
        dialog.hidden = false;
        document.body.classList.add("modal-open");
        backButton.focus();
    }

    function close() {
        pending = null;
        agreed = false;
        dialog.hidden = true;
        document.body.classList.remove("modal-open");
    }

    document.querySelectorAll("[data-confirm-form]").forEach(function (form) {
        var trigger = form.querySelector("[data-confirm-open]");
        if (trigger) {
            trigger.addEventListener("click", function (event) {
                event.preventDefault();
                open(form);
            });
        }

        // Enter inside a field submits too, so the same question has to appear.
        form.addEventListener("submit", function (event) {
            if (agreed) {
                return;
            }
            event.preventDefault();
            open(form);
        });
    });

    backButton.addEventListener("click", close);

    confirmButton.addEventListener("click", function () {
        if (!pending) {
            return;
        }
        var form = pending;
        agreed = true;
        dialog.hidden = true;
        document.body.classList.remove("modal-open");
        form.requestSubmit();
    });

    dialog.addEventListener("click", function (event) {
        if (event.target === dialog) {
            close();
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && !dialog.hidden) {
            close();
        }
    });
}());