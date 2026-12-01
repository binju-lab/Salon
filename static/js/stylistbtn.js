/*  Role D: Ruizhe Zheng 24107708 */
/* 前端响应员工端按钮 */

const csrfToken = document.querySelector('meta[name="csrf-token"]').content;

// 员工界面的三个按钮，分别设置预约状态为complete，cancel，noshow
// The page has no #daily_schedule wrapper; delegate from the card grid, or from
// the document when the day is empty and the grid is not rendered at all.
const listScheduleDay = document.querySelector(".schedule-grid") || document;

// The complete action asks first, in the site dialog.
const staffDialog = document.querySelector("[data-staff-dialog]");
const staffSummary = document.querySelector("[data-staff-summary]");
let pendingAction = null;

function openStaffDialog(button) {
    pendingAction = { id: Number(button.dataset.id), action: button.dataset.action };
    if (staffSummary) staffSummary.textContent = button.dataset.summary || "";
    staffDialog.hidden = false;
    document.body.classList.add("modal-open");
    staffDialog.querySelector("[data-staff-back]").focus();
}

function closeStaffDialog() {
    pendingAction = null;
    staffDialog.hidden = true;
    document.body.classList.remove("modal-open");
}

if (staffDialog) {
    staffDialog.querySelector("[data-staff-back]").addEventListener("click", closeStaffDialog);
    staffDialog.querySelector("[data-staff-submit]").addEventListener("click", () => {
        const job = pendingAction;
        closeStaffDialog();
        if (job) runAction(job.id, job.action);
    });
    staffDialog.addEventListener("click", (event) => {
        if (event.target === staffDialog) closeStaffDialog();
    });
    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape" && !staffDialog.hidden) closeStaffDialog();
    });
}

function runAction(id, action) {
    if (action === "complete") completeAppt(id);
    else if (action === "cancel") cancelAppt(id);
    else if (action === "noshow") noshowAppt(id);
}

listScheduleDay.addEventListener("click", (event) => {
    const btn = event.target.closest("button");
    if (!btn || !listScheduleDay.contains(btn)) return;

    if (btn.dataset.needsConfirm !== undefined && staffDialog) {
        openStaffDialog(btn);
        return;
    }
    runAction(Number(btn.dataset.id), btn.dataset.action);
});

async function completeAppt(apptId) {
    console.log(`the complete button id:${apptId} is clicked`)
    try {
        const response = await fetch(`/staff/stylist/appointments/${apptId}/complete`, {
            method: "POST",
            headers: {
                "X-CSRFToken": csrfToken,
                "Accept": "application/json"
            }
        });

        if (!response.ok) {
            const text = await response.text();
            console.error("backend response body:", text);
            throw new Error("HTTP " + response.status + " body=" + text);
        }
        const data = await response.json();
        // const status = document.querySelector(`#status_${apptId}`);
        // str = data.status;
        // status.textContent = str.charAt(0).toUpperCase() + str.slice(1)
        window.location.href = data.redirect_url;
    } catch (error) {
        console.error(error);
    }
}

async function cancelAppt(apptId) {
    console.log(`the cancel button id:${apptId} is clicked`)
    try {
        const response = await fetch(`/staff/stylist/appointments/${apptId}/cancel`, {
            method: "POST",
            headers: {
                "X-CSRFToken": csrfToken,
                "Accept": "application/json"
            }
        });

        if (!response.ok) {
            const text = await response.text();
            console.error("backend response body:", text);
            throw new Error("HTTP " + response.status + " body=" + text);
        }
        const data = await response.json();
        // const status = document.querySelector(`#status_${apptId}`);
        // str = data.status;
        // status.textContent = str.charAt(0).toUpperCase() + str.slice(1)
        window.location.href = data.redirect_url;
    } catch (error) {
        console.error(error);
    }
}

async function noshowAppt(apptId) {
    console.log(`the noshow button id:${apptId} is clicked`)
    try {
        const response = await fetch(`/staff/stylist/appointments/${apptId}/noshow`, {
            method: "POST",
            headers: {
                "X-CSRFToken": csrfToken,
                "Accept": "application/json"
            }
        });

        if (!response.ok) {
            const text = await response.text();
            console.error("backend response body:", text);
            throw new Error("HTTP " + response.status + " body=" + text);
        }
        const data = await response.json();
        // const status = document.querySelector(`#status_${apptId}`);
        // str = data.status;
        // status.textContent = str.charAt(0).toUpperCase() + str.slice(1)
        window.location.href = data.redirect_url;
    } catch (error) {
        console.error(error);
    }
}
