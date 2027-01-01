const error = document.querySelector("#error");

document.querySelector("#login").onsubmit = async event => {
  event.preventDefault();
  try {
    const response = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: document.querySelector("#password").value }),
    });
    if (!response.ok) throw new Error((await response.json()).error);
    // The same address with a hash wouldn't load anything new
    if (location.pathname === "/") location.reload();
    else location.replace("/" + location.hash);
  } catch (problem) {
    error.textContent = problem.message;
    error.hidden = false;
  }
};
