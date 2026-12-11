(function () {
  const popup = document.getElementById("homepageImagePopup");
  if (!popup) {
    return;
  }

  const key = popup.getAttribute("data-dismiss-key") || "tt-home-popup";
  try {
    if (window.sessionStorage.getItem(key) === "1") {
      return;
    }
  } catch (e) {}

  const closeBtn = document.getElementById("homepageImagePopupClose");

  const closePopup = function () {
    popup.classList.add("d-none");
    popup.setAttribute("aria-hidden", "true");
    try {
      window.sessionStorage.setItem(key, "1");
    } catch (e) {}
  };

  const openPopup = function () {
    if (window.__ttStudentLoginActive) {
      return;
    }
    const login = document.getElementById("loginRequiredPopup");
    if (login && login.classList.contains("show")) {
      return;
    }
    popup.classList.remove("d-none");
    popup.setAttribute("aria-hidden", "false");
    if (closeBtn) {
      closeBtn.focus();
    }
  };

  if (closeBtn) {
    closeBtn.addEventListener("click", closePopup);
  }

  popup.addEventListener("click", function (event) {
    if (event.target === popup) {
      closePopup();
    }
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !popup.classList.contains("d-none")) {
      closePopup();
    }
  });

  window.setTimeout(openPopup, 400);
})();
