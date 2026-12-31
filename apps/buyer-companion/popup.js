async function init() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const url = new URL(tab.url);
  if (
    !["https:", "http:"].includes(url.protocol) ||
    url.username ||
    url.password
  )
    throw Error();
  const page = url.origin + url.pathname;
  const form = document.querySelector("form");
  document.querySelector("#site").textContent = page;
  form.elements.company.value = (tab.title || "").slice(0, 255);
  form.querySelector("button").disabled = false;
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const values = new FormData(form);
    const row = [
      values.get("company"),
      new Date().toISOString().slice(0, 10),
      page,
      values.get("address"),
      values.get("category"),
    ];
    if (row.some((s) => /^[=+@-]/.test(s.trim()))) {
      document.querySelector("#site").textContent =
        "请去掉可能触发表格公式的开头字符";
      return;
    }
    const data =
      "name,observed,url,address,category\r\n" +
      row.map((v) => '"' + v.trim().replaceAll('"', '""') + '"').join(",");
    const a = document.createElement("a");
    a.download = "buyer.csv";
    a.href = URL.createObjectURL(
      new Blob([data], { type: "text/csv;charset=utf-8" }),
    );
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  });
}
init().catch(() => {
  document.querySelector("#site").textContent = "仅支持手动保存 HTTP(S) 网页。";
});
