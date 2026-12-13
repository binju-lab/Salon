/*  Role D: Ruizhe Zheng 24107708 */
/* 前端响应管理端按钮 */

const csrfToken = document.querySelector('meta[name="csrf-token"]').content;


document.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-action]");
    if (!btn) return;
    const handler = adminActions[btn.dataset.action];
    if (!handler) return;
    handler(btn);
});
const adminActions = {
    "toggle-service": (btn) => toggleService(btn.dataset.id),
    "delete-staff-service": (btn) => {
        const [stylistId, serviceId] = btn.dataset.id.split("_"); // stylistId_serviceId
        deleteStaffService(stylistId, serviceId);
    },
    "toggle-workstation": (btn) => toggleWorkstation(btn.dataset.id),
    "delete-shift": (btn) => deleteShift(btn.dataset.id),
    "delete-unavailability": (btn) => deleteUnavailability(btn.dataset.id),
};

async function toggleService(id) {
    console.log(`the toggle service button id:${id} is clicked`)
    try {
        const response = await fetch(`/admin/services/${id}/toggle`, {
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
        console.log(data.message)
        window.location.href = data.redirect_url;
    } catch (error) {
        console.error(error);
    }
}


async function deleteStaffService(stylistId, serviceId) {
    console.log(`the delete staff-service button id:${stylistId}_${serviceId} is clicked`)
    try {
        const response = await fetch(`/admin/staff-services/${stylistId}/${serviceId}/delete`, {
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
        console.log(data.message)
        window.location.href = data.redirect_url;
    } catch (error) {
        console.error(error);
    }
}


async function toggleWorkstation(id) {
    console.log(`the toggle workstation button id:${id} is clicked`)
    try {
        const response = await fetch(`/admin/workstations/${id}/toggle`, {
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
        console.log(data.message)
        window.location.href = data.redirect_url;
    } catch (error) {
        console.error(error);
    }
}


async function deleteShift(id) {
    console.log(`the delete shift button id:${id} is clicked`)
    try {
        const response = await fetch(`/admin/shifts/${id}/delete`, {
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
        console.log(data.message)
        window.location.href = data.redirect_url;
    } catch (error) {
        console.error(error);
    }
}


async function deleteUnavailability(id) {
    console.log(`the delete unavailability button id:${id} is clicked`)
    try {
        const response = await fetch(`/admin/unavailability/${id}/delete`, {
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
        console.log(data.message)
        window.location.href = data.redirect_url;
    } catch (error) {
        console.error(error);
    }
}

function initStaffServiceForm() {
    const form = document.querySelector("form[data-missing-services]");
    if (!form) return;
    const stylistSelect = form.querySelector('select[name="stylist_id"]');
    const serviceSelect = form.querySelector('select[name="service_id"]');
    if (!stylistSelect || !serviceSelect) return;

    let missingByStylist = {};
    try {
        missingByStylist = JSON.parse(form.dataset.missingServices || "{}");
    } catch (error) {
        console.error("Invalid staff-service map:", error);
        return;
    }

    const syncServices = () => {
        const options = missingByStylist[stylistSelect.value] || [];
        const previous = serviceSelect.value;
        serviceSelect.innerHTML = "";
        for (const item of options) {
            const opt = document.createElement("option");
            opt.value = item.id;
            opt.textContent = item.name;
            if (item.id === previous) opt.selected = true;
            serviceSelect.appendChild(opt);
        }
    };

    stylistSelect.addEventListener("change", syncServices);
    form.addEventListener("reset", () => {
        window.setTimeout(syncServices, 0);
    });
    syncServices();
}

initStaffServiceForm();