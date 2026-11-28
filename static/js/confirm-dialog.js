/* Any form that needs a last look asks in the site dialog first. Without this
   script the form submits straight away, as it did before. */

(function () {
    "use strict";

    var dialog = document.querySelector("[data-confirm-dialog]");
    if (!dialog) {
        return;
    }

    var summary = dialog.querySelector("[data-confirm-summary]");
    var confirmButton = dialog.querySelector("[data-confirm-submit]");
    var backButton = dialog.querySelector("[data-confirm-back]");
    var pending = null;
    var agreed = false;

    function open(form) {
        pending = form;
        agreed = false;
        if (summary) {
            summary.textContent = form.dataset.summary || "";
        }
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