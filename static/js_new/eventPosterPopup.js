(function () {
  const popup = document.getElementById("eventPosterPopup");
  if (!popup) {
    return;
  }

  const closeBtn = document.getElementById("eventPosterPopupClose");

  const closePopup = function () {
    popup.classList.add("d-none");
    popup.setAttribute("aria-hidden", "true");
    document.body.classList.remove("event-poster-open");
  };

  const isLoginInProgress = function () {
    if (window.__ttStudentLoginActive) {
      return true;
    }
    const login = document.getElementById("loginRequiredPopup");
    return !!(login && login.classList.contains("show"));
  };

  const openPopup = function () {
    if (isLoginInProgress()) {
      return;
    }
    popup.classList.remove("d-none");
    popup.setAttribute("aria-hidden", "false");
    document.body.classList.add("event-poster-open");
  };

  window.__ttHideEventPosterPopup = closePopup;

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
