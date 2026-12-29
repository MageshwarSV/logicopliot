// One page of a failed job's document, in a small window of its own (opened by sidepanel.js): read it here while
// typing the value in the panel. The value's place is marked in yellow when it is known. Only a picture is shown.
const q = new URLSearchParams(location.search), $ = (id) => document.getElementById(id);
const first = Number(q.get("page")) || 1, pages = Number(q.get("pages")) || 1, title = q.get("title") || "Document";
const box = (q.get("box") || "").split(",").map(Number);
let page = first, zoom = 100, turn = 0;

function size() { $("sheet").style.width = `${zoom}%`; $("out").disabled = zoom <= 50; $("in").disabled = zoom >= 300; }
async function show() {
  const mine = ++turn;
  $("title").textContent = `${title} · ${q.get("name") || ""}`;
  $("no").textContent = `Page ${page} of ${pages}`;
  $("prev").disabled = page <= 1;
  $("next").disabled = page >= pages;
  $("save").disabled = true;
  $("sheet").hidden = true;
  $("msg").hidden = false;
  $("msg").textContent = "Opening the page…";
  let r;
  try { r = await chrome.runtime.sendMessage({ type: "page-image", job: q.get("job"), doc: q.get("doc"), page }); } catch (e) { r = { error: String(e.message || e) }; }
  if (mine !== turn) return;
  if (!r || !r.ok || !/^image\/(png|jpeg)$/.test(r.type)) { $("msg").textContent = (r && r.error) || "Could not open this page."; return; }
  $("img").src = `data:${r.type};base64,${r.data}`;
  $("img").alt = `${title}, page ${page}`;
  await $("img").decode().catch(() => {});
  $("msg").hidden = true;
  $("sheet").hidden = false;
  $("save").disabled = false;
  const marked = page === first && box.length === 4 && box.every(Number.isFinite);
  $("mark").hidden = !marked;
  if (!marked) return;
  ["left", "top", "width", "height"].forEach((k, i) => { $("mark").style[k] = `${box[i] * 100}%`; });
  $("mark").scrollIntoView({ block: "center", inline: "center" });
}
$("prev").onclick = () => { page -= 1; show(); };
$("next").onclick = () => { page += 1; show(); };
$("out").onclick = () => { zoom -= 25; size(); };
$("in").onclick = () => { zoom += 25; size(); };
$("save").onclick = () => {
  const a = document.createElement("a");
  a.href = $("img").src;
  a.download = `${q.get("name") || "job"} ${title} page ${page}.png`.replace(/[^\w .-]+/g, "_");
  a.click();
};
size();
show();
