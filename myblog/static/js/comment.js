document.addEventListener("DOMContentLoaded", function () {
  const form = document.querySelector(".comment-form");
  const commentsList = document.querySelector(".comments-list");
  const sortSelect = document.getElementById("sort-comments");

  // Submit new top-level comment
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    const formData = new FormData(form);

    fetch("/submit-comment/", {
      method: "POST",
      body: formData,
      headers: { "X-Requested-With": "XMLHttpRequest" }
    })
      .then(res => res.json())
      .then(data => {
        if (data.success) {
          commentsList.insertAdjacentHTML("afterbegin", data.html);
          form.reset();
        } else {
          alert("Error: " + JSON.stringify(data.errors));
        }
      });
  });

  // Event delegation for reply buttons, reply forms, likes
  commentsList.addEventListener("click", function (e) {
    const target = e.target;

    // Like button
    if (target.closest(".like")) {
      const btn = target.closest(".like");
      const id = btn.dataset.id;
      fetch(`/like-comment/${id}/`, { method: "POST" })
        .then(res => res.json())
        .then(data => {
          if (data.success) {
            btn.innerHTML = `<i class="far fa-thumbs-up"></i> ${data.likes}`;
          }
        });
    }

    // Show reply form
    if (target.classList.contains("reply-btn")) {
      const commentDiv = target.closest(".comment");
      const replyForm = commentDiv.querySelector(".reply-form");
      replyForm.style.display =
        replyForm.style.display === "none" ? "block" : "none";
    }
  });

  // Handle reply form submissions (delegated)
  commentsList.addEventListener("submit", function (e) {
    if (e.target.classList.contains("reply-comment-form")) {
      e.preventDefault();
      const replyForm = e.target;
      const formData = new FormData(replyForm);

      fetch("/submit-comment/", {
        method: "POST",
        body: formData,
        headers: { "X-Requested-With": "XMLHttpRequest" }
      })
        .then(res => res.json())
        .then(data => {
          if (data.success) {
            // Append reply to replies container
            const parentDiv = replyForm.closest(".comment");
            parentDiv.querySelector(".replies").insertAdjacentHTML("beforeend", data.html);
            replyForm.reset();
            replyForm.style.display = "none";
          } else {
            alert("Error: " + JSON.stringify(data.errors));
          }
        });
    }
  });

  // Sorting
  sortSelect.addEventListener("change", function () {
    window.location.href = `/comments/?sort=${this.value}`;
  });
});
