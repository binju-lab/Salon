/* A calendar that matches the site. The native input stays in the form and keeps
   the value; this only draws a friendlier way to pick that value. */

(function () {
    "use strict";

    function initDatepicker(root) {
    var input = root.querySelector(".datepicker__native");
    var trigger = root.querySelector(".datepicker__trigger");
    var label = root.querySelector(".datepicker__label");
    var panel = root.querySelector(".datepicker__panel");
    var monthLabel = root.querySelector(".datepicker__month");
    var grid = root.querySelector(".datepicker__grid");

    var MONTHS = [
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December"
    ];
    var WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

    var min = input.min ? parseDate(input.min) : null;
    var max = input.max ? parseDate(input.max) : null;
    var selected = input.value ? parseDate(input.value) : null;
    var view = selected || min || new Date();
    view = new Date(view.getFullYear(), view.getMonth(), 1);

    function parseDate(value) {
        var parts = value.split("-").map(Number);
        return new Date(parts[0], parts[1] - 1, parts[2]);
    }

    function iso(date) {
        var month = date.getMonth() + 1;
        var day = date.getDate();
        return date.getFullYear() + "-" + (month < 10 ? "0" : "") + month +
            "-" + (day < 10 ? "0" : "") + day;
    }

    function sameDay(a, b) {
        return !!a && !!b && a.getFullYear() === b.getFullYear() &&
            a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
    }

    function outOfRange(date) {
        return (min && date < min) || (max && date > max);
    }

    function formatLong(date) {
        var days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
        return days[date.getDay()] + " " + date.getDate() + " " +
            MONTHS[date.getMonth()].slice(0, 3) + " " + date.getFullYear();
    }

    function renderTrigger() {
        label.textContent = selected ? formatLong(selected) : "Choose a date";
    }

    function renderPanel() {
        var year = view.getFullYear();
        var month = view.getMonth();
        monthLabel.textContent = MONTHS[month] + " " + year;
        grid.textContent = "";

        var first = new Date(year, month, 1);
        var offset = (first.getDay() + 6) % 7;            // Monday first
        var days = new Date(year, month + 1, 0).getDate();
        var today = new Date();

        var blanks = [];
        for (var b = 0; b < offset; b += 1) {
            blanks.push(null);
        }
        blanks.forEach(function () {
            var filler = document.createElement("span");
            grid.appendChild(filler);
        });

        for (var day = 1; day <= days; day += 1) {
            var date = new Date(year, month, day);
            var button = document.createElement("button");
            button.type = "button";
            button.textContent = String(day);

            if (outOfRange(date)) {
                button.disabled = true;
            }
            if (sameDay(date, selected)) {
                button.classList.add("is-selected");
                button.setAttribute("aria-pressed", "true");
            }
            if (sameDay(date, today)) {
                button.setAttribute("aria-current", "date");
            }

            button.addEventListener("click", function (picked) {
                return function () {
                    choose(picked);
                };
            }(date));

            grid.appendChild(button);
        }
    }

    function choose(date) {
        selected = date;
        input.value = iso(date);
        renderTrigger();
        close();
        input.dispatchEvent(new Event("change", { bubbles: true }));
    }

    function open() {
        panel.hidden = false;
        trigger.setAttribute("aria-expanded", "true");
        renderPanel();
    }

    function close() {
        panel.hidden = true;
        trigger.setAttribute("aria-expanded", "false");
    }

    function step(months) {
        view = new Date(view.getFullYear(), view.getMonth() + months, 1);
        renderPanel();
    }

    trigger.addEventListener("click", function () {
        if (panel.hidden) {
            open();
        } else {
            close();
        }
    });

    root.querySelectorAll(".datepicker__nav button").forEach(function (button) {
        button.addEventListener("click", function () {
            step(Number(button.dataset.step));
        });
    });

    document.addEventListener("click", function (event) {
        if (!root.contains(event.target)) {
            close();
        }
    });

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && !panel.hidden) {
            close();
            trigger.focus();
        }
    });

    // The weekday header is static markup; fill it once here so the template
    // does not have to repeat the labels.
    var head = root.querySelector(".datepicker__weekdays");
    if (head && !head.children.length) {
        WEEKDAYS.forEach(function (name) {
            var cell = document.createElement("span");
            cell.textContent = name;
            head.appendChild(cell);
        });
    }

    root.classList.add("is-enhanced");
    renderTrigger();
    }

    document.querySelectorAll(".datepicker").forEach(initDatepicker);
}());
