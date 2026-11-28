/* Toggle the password fields on the sign-in and register forms. */

document.querySelectorAll(".password-toggle").forEach(function (button) {
    var input = button.parentElement.querySelector("input");

    if (!input) {
        return;
    }

    button.addEventListener("click", function () {
        var hidden = input.type === "password";
        input.type = hidden ? "text" : "password";
        button.textContent = hidden ? button.dataset.hide : button.dataset.show;
        button.setAttribute("aria-label", hidden ? "Hide password" : "Show password");
        input.focus();
    });
});
