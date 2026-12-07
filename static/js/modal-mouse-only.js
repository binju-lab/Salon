/* 弹窗只认鼠标：打开期间 Esc / Tab / Enter / 空格都不生效。
   产品决定：这些弹窗各自有按钮，靠点击跳转，不提供键盘操作。 */

(function () {
    "use strict";

    var BLOCKED = ["Escape", "Esc", "Tab", "Enter", " ", "Spacebar"];

    function openModal() {
        return document.querySelector(".modal:not([hidden])");
    }

    document.addEventListener("keydown", function (event) {
        if (!openModal()) {
            return;
        }
        if (BLOCKED.indexOf(event.key) !== -1) {
            event.preventDefault();
            event.stopPropagation();
        }
    }, true);

    // 弹窗一打开就把焦点交还给页面，避免按钮被键盘"选中"后回车触发。
    document.addEventListener("click", function (event) {
        var trigger = event.target.closest("[data-confirm-open], [data-action], [data-deadline-close]");
        if (!trigger) {
            return;
        }
        window.setTimeout(function () {
            if (document.activeElement && document.activeElement.blur) {
                document.activeElement.blur();
            }
        }, 0);
    }, true);
}());