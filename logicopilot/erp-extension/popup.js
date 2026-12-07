const $ = (id) => document.getElementById(id);
const send = (msg) => chrome.runtime.sendMessage(msg);

async function show() {
  const s = await send({ type: "status" });
  $("ver").textContent = `Version ${s.version}`;
  const signedIn = !!s.user && s.cfg && s.cfg.signedIn;
  $("out").hidden = signedIn;
  $("in").hidden = !signedIn;
  if (signedIn) {
    $("user").textContent = s.user;
    $("today").textContent = s.today;
    $("waiting").textContent = s.waiting;
    $("srv").textContent = s.server === "sit" ? "SIT (testing)" : "Production";
    $("state").textContent = s.cfg.enabled ? "● Learning on Live IMPEX" : (s.cfg.error || "Not switched on for your company");
  } else {
    $("server").value = s.server || "production";
  }
}

$("login").addEventListener("click", async () => {
  $("err").textContent = "";
  const r = await send({ type: "login", server: $("server").value, email: $("email").value.trim(), password: $("password").value });
  if (!r || !r.ok) $("err").textContent = (r && r.error) || "Could not sign in.";
  await show();
});
$("logout").addEventListener("click", async () => { await send({ type: "logout" }); await show(); });
show();
