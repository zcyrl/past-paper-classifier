// injected after studio.js: scroll the topic list, click a topic pill, report scroll positions after redraws
(async () => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  for (let i = 0; i < 60 && !document.getElementById("test-topic-groups"); i++) await wait(250);
  const box = () => document.getElementById("test-topic-groups");
  if (!box()) { document.title = "RESULT no-topic-list"; return; }
  box().scrollTop = 300;
  await wait(200);
  const before = box().scrollTop;
  const pills = [...box().querySelectorAll(".topic-pill")].filter((p) => p.getBoundingClientRect().top > box().getBoundingClientRect().top);
  pills[0].click();
  await wait(4000);                       // "checking..." redraw + plan result redraw
  document.title = `RESULT before=${before} after=${box().scrollTop}`;
})();
