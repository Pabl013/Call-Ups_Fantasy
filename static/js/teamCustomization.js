// Handles team customization modal behavior.
// Initializes page behavior.
document.addEventListener("DOMContentLoaded", function () {
    const settingsButtons = document.querySelectorAll(".team-settings-btn");

    // Open customization modal
    settingsButtons.forEach(function (button) {
        button.addEventListener("click", function () {
            const teamId = button.dataset.teamId;
            const modal = document.getElementById("team-modal-" + teamId);

            if (!modal) return;
            if (typeof modal.showModal === "function") {
                if (!modal.open) {
                    modal.showModal();
                }
            } else {
                modal.setAttribute("open", "");
            }
        });
    });

    const modals = document.querySelectorAll(".team-modal");

    modals.forEach(function (modal) {
        const closeButton = modal.querySelector(".modal-close-btn");
        const cancelButton = modal.querySelector(".modal-cancel-btn");
        const form = modal.querySelector(".customization-form");
        const nameInput = modal.querySelector('input[name="team_name"]');
        const logoPreview = modal.querySelector(".logo-preview");
        const colorInput = modal.querySelector('input[name="logo_color"]');
        const colorOptions = modal.querySelectorAll(".color-option");

        if (!form || !nameInput || !logoPreview || !colorInput) return;

        // Handles close modal.
        function closeModal() {
            if (typeof modal.close === "function") {
                modal.close();
            } else {
                modal.removeAttribute("open");
            }
        }

        // Update logo initials
        function updateLogoPreview() {
            const teamName = nameInput.value.trim();
            logoPreview.textContent =
                teamName.length === 0 ? "FC" : teamName.substring(0, 2).toUpperCase();
        }

        // Update logo color
        function updateLogoColor() {
            const selectedColor = colorInput.value;
            logoPreview.style.setProperty("--team-logo-color", selectedColor);

            colorOptions.forEach(function (option) {
                const isSelected =
                    (option.dataset.color || "").toLowerCase() ===
                    selectedColor.toLowerCase();
                option.classList.toggle("selected", isSelected);
                option.setAttribute("aria-pressed", String(isSelected));
            });
        }

        // Preset color selection
        colorOptions.forEach(function (option) {
            option.addEventListener("click", function () {
                if (option.dataset.color) {
                    colorInput.value = option.dataset.color;
                    updateLogoColor();
                }
            });
        });

        // Custom color selection & live team name preview
        colorInput.addEventListener("input", updateLogoColor);
        nameInput.addEventListener("input", updateLogoPreview);

        // Close / Cancel buttons
        if (closeButton) {
            closeButton.addEventListener("click", closeModal);
        }
        if (cancelButton) {
            cancelButton.addEventListener("click", closeModal);
        }

        // Close when clicking the backdrop outside the dialog box
        modal.addEventListener("click", function (event) {
            if (event.target !== modal) return;
            const rect = modal.getBoundingClientRect();
            const clickedInside =
                event.clientX >= rect.left &&
                event.clientX <= rect.right &&
                event.clientY >= rect.top &&
                event.clientY <= rect.bottom;
            if (!clickedInside) {
                closeModal();
            }
        });

        // Restore saved values when closing without saving
        modal.addEventListener("close", function () {
            form.reset();
            updateLogoPreview();
            updateLogoColor();
        });

        // Initialize saved values
        updateLogoPreview();
        updateLogoColor();
    });
});
