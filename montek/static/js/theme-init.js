// Resolve the first paint before the styles load. Only a user's choice is saved.
(() => {
  let saved = null;
  try { saved = localStorage.getItem("montek-theme"); } catch (_) {}
  const largeScreen = window.matchMedia("(min-width: 761px)").matches;
  const theme = saved === "light" || saved === "dark" ? saved : largeScreen ? "light" : "dark";
  document.documentElement.dataset.theme = theme;
  let sidebar = null;
  try { sidebar = localStorage.getItem("montek-sidebar"); } catch (_) {}
  document.documentElement.dataset.sidebar = sidebar === "expanded" || sidebar === "collapsed" ? sidebar :
    window.matchMedia("(min-width: 1367px)").matches ? "expanded" : "collapsed";
  const color = document.querySelector('meta[name="theme-color"]');
  if (color) color.content = theme === "light" ? "#f7f7f8" : "#141416";
})();
