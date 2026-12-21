/* APRSNET.CN 全站脚本：导航与窄屏抽屉 / 主题切换 / 页内目录 / 页尾翻页 /
   阅读进度与「回到顶部」 / 页脚年份。初始主题由 <head> 内联脚本在首帧前设定。 */
(function () {
  "use strict";

  /* ── 导航：滚过一屏顶部就收窄 ── */
  var nav = document.getElementById("nav");
  if (nav) {
    var syncNav = function () {
      nav.classList.toggle("scrolled", window.scrollY > 24);
    };
    syncNav();
    window.addEventListener("scroll", syncNav, { passive: true });
  }

  /* 当前页的导航项补上 aria-current（视觉上的 .active 仍由生成器给） */
  Array.prototype.forEach.call(document.querySelectorAll(".nav-links a.active"), function (a) {
    a.setAttribute("aria-current", "page");
  });

  /* ── 窄屏抽屉：汉堡开合；遮罩 / Esc / 点条目关闭，焦点留在抽屉内 ── */
  var burger = document.getElementById("navBurger");
  var navLinks = document.getElementById("navLinks");
  if (burger && navLinks) {
    var navScrim = document.createElement("div");
    navScrim.className = "nav-scrim";
    navScrim.setAttribute("aria-hidden", "true");
    if (nav) nav.appendChild(navScrim);

    var drawerFocusables = function () {
      return Array.prototype.filter.call(navLinks.querySelectorAll("a,button"), function (el) {
        return el.offsetParent !== null || el === document.activeElement;
      });
    };
    var lockedRegions = [
      document.querySelector("main"),
      document.querySelector("footer"),
      document.getElementById("backTop")
    ].filter(Boolean);

    var setMenu = function (open, restoreFocus) {
      var isOpen = navLinks.classList.contains("open");
      if (open === isOpen) return;
      burger.classList.toggle("open", open);
      navLinks.classList.toggle("open", open);
      navScrim.classList.toggle("open", open);
      burger.setAttribute("aria-expanded", String(open));
      burger.setAttribute("aria-label", open ? "关闭菜单" : "菜单");
      document.body.style.overflow = open ? "hidden" : "";
      lockedRegions.forEach(function (el) {
        if (open) el.setAttribute("inert", "");
        else el.removeAttribute("inert");
      });
      if (open) {
        window.requestAnimationFrame(function () {
          var first = drawerFocusables()[0];
          if (first) first.focus();
        });
      } else if (restoreFocus) {
        burger.focus();
      }
    };

    burger.addEventListener("click", function () {
      setMenu(!navLinks.classList.contains("open"), true);
    });
    navScrim.addEventListener("click", function () { setMenu(false, true); });
    Array.prototype.forEach.call(navLinks.querySelectorAll("a"), function (a) {
      a.addEventListener("click", function () { setMenu(false, false); });
    });
    document.addEventListener("keydown", function (e) {
      if (!navLinks.classList.contains("open")) return;
      if (e.key === "Escape" || e.key === "Esc") {
        setMenu(false, true);
        return;
      }
      if (e.key !== "Tab") return;
      var items = drawerFocusables().concat([burger]);
      var at = items.indexOf(document.activeElement);
      if (e.shiftKey) {
        if (at <= 0) { e.preventDefault(); items[items.length - 1].focus(); }
      } else if (at === -1 || at === items.length - 1) {
        e.preventDefault();
        items[0].focus();
      }
    });
    var wideQuery = window.matchMedia ? window.matchMedia("(min-width: 821px)") : null;
    if (wideQuery) {
      var closeOnWide = function () { if (wideQuery.matches) setMenu(false, false); };
      if (wideQuery.addEventListener) wideQuery.addEventListener("change", closeOnWide);
      else if (wideQuery.addListener) wideQuery.addListener(closeOnWide);
    }
  }

  /* ── 回到顶部 + 进度环（包进导航地标，读屏器可以找到） ── */
  var backTop = document.getElementById("backTop");
  if (backTop && !(backTop.parentElement && backTop.parentElement.closest("nav"))) {
    var backNav = document.createElement("nav");
    backNav.className = "backtop-nav";
    backNav.setAttribute("aria-label", "页面辅助");
    backTop.parentNode.insertBefore(backNav, backTop);
    backNav.appendChild(backTop);
  }
  var ringFg = document.getElementById("ringFg");
  if (backTop) {
    var CIRC = 106.8; // 半径 17 的周长
    var onScroll = function () {
      var doc = document.documentElement;
      var max = doc.scrollHeight - window.innerHeight;
      var p = max > 0 ? Math.min(window.scrollY / max, 1) : 0;
      backTop.classList.toggle("show", window.scrollY > 600);
      if (ringFg) ringFg.style.strokeDashoffset = (CIRC * (1 - p)).toFixed(1);
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
  }

  /* ── 顶部阅读进度：一条赤红细线，随页面滚到底而填满 ── */
  var readBar = document.getElementById("readBar");
  if (readBar) {
    var syncBar = function () {
      var doc = document.documentElement;
      var max = doc.scrollHeight - window.innerHeight;
      var p = max > 0 ? Math.min(Math.max(window.scrollY / max, 0), 1) : 0;
      readBar.style.transform = "scaleX(" + p.toFixed(4) + ")";
    };
    syncBar();
    window.addEventListener("scroll", syncBar, { passive: true });
    window.addEventListener("resize", syncBar);
  }

  /* ── 主题切换（浅 / 深），偏好存 localStorage ── */
  var themeBtn = document.getElementById("themeToggle");
  if (themeBtn) {
    var syncTheme = function () {
      var dark = document.documentElement.getAttribute("data-theme") === "dark";
      themeBtn.setAttribute("aria-pressed", String(dark));
      var label = dark ? "切换浅色模式" : "切换深色模式";
      themeBtn.setAttribute("aria-label", label);
      themeBtn.setAttribute("title", label);
    };
    syncTheme();
    themeBtn.addEventListener("click", function () {
      var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      try { localStorage.setItem("theme", next); } catch (e) {}
      var meta = document.querySelector('meta[name="theme-color"]');
      if (meta) meta.setAttribute("content", next === "dark" ? "#0b0e11" : "#f2f0ea");
      syncTheme();
    });
  }

  /* ── 导航高亮（Scrollspy）：当前区块对应的锚点加 .active ── */
  var sections = Array.prototype.slice.call(document.querySelectorAll("section[id]"));
  var navAnchors = Array.prototype.slice.call(document.querySelectorAll(".nav-links a[href^='#']:not(.nav-brand-aside)"));
  if ("IntersectionObserver" in window && sections.length && navAnchors.length) {
    var spy = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (!e.isIntersecting) return;
        navAnchors.forEach(function (a) {
          a.classList.toggle("active", a.getAttribute("href") === "#" + e.target.id);
        });
      });
    }, { rootMargin: "-45% 0px -50% 0px" });
    sections.forEach(function (s) { spy.observe(s); });
  }

  /* ── 动效开关：系统说要减少动效时，连那层淡入也不放 ── */
  var mq = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
  var still = !!(mq && mq.matches);

  /* ── 滚动揭示：脚本自己给条目挂 .reveal，进视野时淡入
        （挂 class 的动作在脚本里，脚本不在时内容照常可见） ── */
  if (!still && "IntersectionObserver" in window) {
    var items = document.querySelectorAll(".section-head, .fact-list li, .link-list li, .pkt-list li, .steps li, .glossary dt, .glossary dd, .faq details");
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (!e.isIntersecting) return;
        e.target.classList.add("in");
        io.unobserve(e.target);
      });
    }, { rootMargin: "0px 0px -10% 0px", threshold: 0.06 });
    Array.prototype.forEach.call(items, function (el) {
      el.classList.add("reveal");
      io.observe(el);
    });
  }

  /* ── TOCALL 查询：只查随站点发布的官方名单，不发请求 ── */
  var tlqForm = document.getElementById("tlqForm");
  if (tlqForm) {
    var tlqInput = document.getElementById("tlqInput");
    var tlqOut = document.getElementById("tlqOut");
    var tlqCount = document.getElementById("tlqCount");
    var TLQ = window.APRS_TOCALLS || {};
    var TLQ_KEYS = Object.keys(TLQ);
    if (tlqCount) tlqCount.textContent = String(TLQ_KEYS.length);

    var tlqClear = function () {
      while (tlqOut.firstChild) tlqOut.removeChild(tlqOut.firstChild);
      tlqOut.className = "idq-out";
    };
    var tlqSay = function (msg, kind) {
      tlqClear();
      tlqOut.className = kind ? "idq-out " + kind : "idq-out";
      tlqOut.textContent = msg;
    };
    var tlqLine = function (box, cls, text) {
      var p = document.createElement("p");
      p.className = cls;
      p.textContent = text;
      box.appendChild(p);
      return p;
    };
    /* 整行报文也行：取「呼号>」之后的第一个字段 */
    var pickTocall = function (raw) {
      var s = String(raw || "").toUpperCase();
      var i = s.indexOf(">");
      if (i >= 0) s = s.slice(i + 1);
      s = s.split(",")[0].split(":")[0];
      return s.replace(/[^0-9A-Z?*]/g, "");
    };
    /* 按位比：官方名单里的 ? 表示该位可以是任意字符，* 表示后面随便 */
    var matchKey = function (key, tc) {
      var star = key.indexOf("*");
      if (star >= 0) {
        var head = key.slice(0, star);
        return tc.length >= head.length && tc.slice(0, head.length) === head;
      }
      if (key.length !== tc.length) return false;
      for (var i = 0; i < key.length; i++) {
        var c = key.charAt(i);
        if (c !== "?" && c !== tc.charAt(i)) return false;
      }
      return true;
    };
    var tlqLookup = function (tc) {
      if (TLQ[tc]) return { key: tc, val: TLQ[tc], exact: true };
      var star = null;
      for (var i = 0; i < TLQ_KEYS.length; i++) {
        var k = TLQ_KEYS[i];
        if (k.indexOf("?") < 0 && k.indexOf("*") < 0) continue;
        if (!matchKey(k, tc)) continue;
        if (k.indexOf("?") >= 0) return { key: k, val: TLQ[k], exact: false };
        if (!star) star = { key: k, val: TLQ[k], exact: false };
      }
      return star;
    };
    var tlqNear = function (tc) {
      var head = tc.replace(/[?*]/g, "").slice(0, 4), out = [];
      if (head.length < 3) return out;
      for (var i = 0; i < TLQ_KEYS.length && out.length < 3; i++) {
        if (TLQ_KEYS[i].replace(/[?*]/g, "").indexOf(head) === 0) out.push(TLQ_KEYS[i]);
      }
      return out;
    };
    /* 查到：一块读数牌（标签 / 等宽码 / 设备名 / 类别），没查到：同形状的牌 + 候选 */
    var tlqShowHit = function (hit) {
      var fm = hit.val.split(" \u00b7 ");
      tlqClear();
      var box = document.createElement("div");
      box.className = "tlq-hit";
      tlqLine(box, "tlq-tag", "查询结果");
      tlqLine(box, "tlq-code", hit.key);
      tlqLine(box, "tlq-name", fm[0] || "未标明设备");
      if (fm.length > 1) tlqLine(box, "tlq-meta", fm.slice(1).join(" \u00b7 "));
      tlqLine(box, "tlq-note", hit.exact
        ? "官方名单里的条目与输入完全一致。"
        : "按官方名单里的 " + hit.key + " 匹配，其中的 ? 可以是任意字母或数字。");
      tlqOut.appendChild(box);
    };
    var tlqShowMiss = function (tc) {
      var near = tlqNear(tc);
      tlqClear();
      var box = document.createElement("div");
      box.className = "tlq-hit tlq-miss";
      tlqLine(box, "tlq-tag", "查询结果");
      tlqLine(box, "tlq-code", tc);
      tlqLine(box, "tlq-name", "名单里没有这条");
      tlqLine(box, "tlq-note", "可能抄错了一两位，也可能是自制程序或还没登记的软件。"
        + (near.length ? "开头相近的有这几个，点一下直接查：" : ""));
      if (near.length) {
        var chips = document.createElement("div");
        chips.className = "tlq-near";
        near.forEach(function (k) {
          var b = document.createElement("button");
          b.type = "button";
          b.className = "tlq-chip";
          b.textContent = k;
          b.addEventListener("click", function () {
            tlqInput.value = k.replace(/[?*]/g, "");
            tlqRun();
          });
          chips.appendChild(b);
        });
        box.appendChild(chips);
      }
      tlqOut.appendChild(box);
    };
    var tlqRun = function () {
      var tc = pickTocall(tlqInput.value);
      if (!tc) { tlqSay("先填一个 TOCALL，或者把整行报文粘进来。", "bad"); return; }
      var hit = tlqLookup(tc);
      if (hit) { tlqInput.value = tc; tlqShowHit(hit); return; }
      tlqShowMiss(tc);
    };
    tlqForm.addEventListener("submit", function (e) {
      e.preventDefault();
      tlqRun();
    });
    var tlqReset = tlqForm.querySelector("button[type=reset]");
    if (tlqReset) tlqReset.addEventListener("click", function () { tlqSay(""); });
  }

  /* ── 页内目录：桌面固定侧栏，小屏在导语下给一块可展开目录 ── */
  (function () {
    var main = document.querySelector("main");
    if (!main || document.querySelector(".hero")) return; // 首页不注入目录
    var h2s = Array.prototype.slice.call(main.querySelectorAll("h2")).filter(function (h) {
      return h.offsetParent !== null && (h.textContent || "").trim() !== "";
    });
    if (h2s.length < 2) return;
    var english = (document.documentElement.lang || "").toLowerCase().indexOf("en") === 0;
    var navLabel = english ? "On this page" : "本页目录";
    var sectionWord = english ? "sections" : "节";
    var mainSections = Array.prototype.filter.call(main.children, function (el) {
      return el.tagName === "SECTION" && el.classList.contains("section");
    });
    var hasGroups = Array.prototype.some.call(main.children, function (el) {
      return el.tagName === "SECTION" && (el.classList.contains("core") ||
        el.classList.contains("detail") || el.classList.contains("ref"));
    });
    var used = {};
    var targets = [];
    h2s.forEach(function (h, i) {
      var head = h.closest ? h.closest(".section-head") : null;
      var sec = h.closest ? h.closest("section") : null;
      var target = null;
      var id = "";
      if (head && sec && sec.id) {
        target = sec; id = sec.id;
      } else if (h.id) {
        target = h; id = h.id;
      } else {
        id = "toc-" + (i + 1);
        while (document.getElementById(id)) id += "x";
        h.id = id; target = h;
      }
      if (!id || used[id]) return;
      used[id] = true;
      var num = null;
      if (!hasGroups && head && sec && sec.classList.contains("section")) {
        var idx = mainSections.indexOf(sec);
        if (idx >= 0) num = idx + 1;
      }
      targets.push({
        el: target, id: id,
        label: (h.textContent || "").replace(/\s+/g, " ").trim(),
        num: num
      });
    });
    if (targets.length < 2) return;

    function makeList() {
      var ol = document.createElement("ol");
      targets.forEach(function (t) {
        var li = document.createElement("li");
        var a = document.createElement("a");
        a.href = "#" + t.id;
        if (t.num !== null) {
          var n = document.createElement("span");
          n.className = "toc-num";
          n.setAttribute("aria-hidden", "true");
          n.textContent = (t.num < 10 ? "0" : "") + t.num;
          a.appendChild(n);
        }
        var label = document.createElement("span");
        label.textContent = t.label;
        a.appendChild(label);
        li.appendChild(a);
        ol.appendChild(li);
      });
      return ol;
    }

    var wide = Array.prototype.some.call(main.children, function (el) {
      return el.classList && el.classList.contains("oa-top");
    });
    var rail = null;
    if (!wide) {
      rail = document.createElement("nav");
      rail.className = "page-toc";
      rail.setAttribute("aria-label", navLabel);
      var title = document.createElement("p");
      title.className = "page-toc-title";
      title.textContent = navLabel;
      rail.appendChild(title);
      rail.appendChild(makeList());
      document.body.appendChild(rail);
    }

    var inline = document.createElement("nav");
    inline.className = "page-toc-inline";
    inline.setAttribute("aria-label", navLabel);
    if (wide) inline.classList.add("is-wide");
    var details = document.createElement("details");
    var summary = document.createElement("summary");
    var sTitle = document.createElement("span");
    sTitle.textContent = navLabel;
    summary.appendChild(sTitle);
    var note = document.createElement("span");
    note.className = "toc-note";
    note.textContent = targets.length + " " + sectionWord;
    summary.appendChild(note);
    details.appendChild(summary);
    details.appendChild(makeList());
    inline.appendChild(details);
    var h1 = main.querySelector("h1");
    var intro = h1 && h1.closest ? h1.closest("section") : null;
    if (intro) intro.appendChild(inline);
    else {
      var firstSec = targets[0].el.closest ? targets[0].el.closest("section") : null;
      if (firstSec && firstSec.parentNode) firstSec.parentNode.insertBefore(inline, firstSec);
      else main.insertBefore(inline, main.firstChild);
    }

    if (rail) {
      var links = Array.prototype.slice.call(rail.querySelectorAll("a"));
      var footer = document.querySelector("footer");
      var ticking = false;
      var updateToc = function () {
        var y = window.scrollY + 120;
        var active = -1;
        for (var i = 0; i < targets.length; i++) {
          var r = targets[i].el.getBoundingClientRect();
          if (r.top + window.scrollY <= y) active = i;
        }
        links.forEach(function (a, i) {
          a.classList.toggle("is-active", i === active);
          if (i === active) a.setAttribute("aria-current", "location");
          else a.removeAttribute("aria-current");
        });
        if (footer) {
          var f = footer.getBoundingClientRect();
          var rr = rail.getBoundingClientRect();
          var visible = window.getComputedStyle(rail).display !== "none";
          rail.classList.toggle("is-hidden", visible && f.top < rr.bottom + 24);
        }
      };
      window.addEventListener("scroll", function () {
        if (ticking) return;
        ticking = true;
        window.requestAnimationFrame(function () { ticking = false; updateToc(); });
      }, { passive: true });
      window.addEventListener("resize", updateToc);
      updateToc();
    }
  })();

  /* ── 页尾翻页：按页脚目录顺序接上上一篇 / 下一篇 ── */
  (function () {
    var main = document.querySelector("main");
    var footerNav = document.querySelector(".footer-index");
    if (!main || !footerNav || document.querySelector(".oa-top")) return;
    var pathOf = function (href) {
      try {
        var u = new URL(href, location.href);
        if (u.origin !== location.origin) return "";
        var p = u.pathname;
        if (p.charAt(p.length - 1) === "/") p += "index.html";
        else if (!/\.[a-z0-9]+$/i.test(p)) p += ".html";
        return p;
      } catch (e) { return ""; }
    };
    var seen = {};
    var entries = [];
    Array.prototype.forEach.call(footerNav.querySelectorAll("a[href]"), function (a) {
      var p = pathOf(a.getAttribute("href"));
      if (!p || !/\.html$/.test(p) || seen[p]) return;
      seen[p] = true;
      entries.push({
        path: p,
        href: a.getAttribute("href"),
        text: (a.textContent || "").replace(/\s+/g, " ").trim()
      });
    });
    var current = pathOf(location.pathname);
    var idx = -1;
    for (var i = 0; i < entries.length; i++) {
      if (entries[i].path === current) { idx = i; break; }
    }
    if (idx < 0) return;
    var prev = idx > 0 ? entries[idx - 1] : null;
    var next = idx < entries.length - 1 ? entries[idx + 1] : null;
    if (!prev && !next) return;

    var navEl = document.createElement("nav");
    navEl.className = "page-pager";
    navEl.setAttribute("aria-label", "翻页");
    var inner = document.createElement("div");
    inner.className = "page-pager-inner";
    function pagerLink(label, entry, isNext) {
      var a = document.createElement("a");
      a.href = entry.href;
      a.className = isNext ? "is-next" : "is-prev";
      a.setAttribute("rel", isNext ? "next" : "prev");
      var kicker = document.createElement("span");
      kicker.className = "pager-kicker";
      var arrow = document.createElement("span");
      arrow.className = "pager-arrow";
      arrow.setAttribute("aria-hidden", "true");
      arrow.textContent = isNext ? "→" : "←";
      if (isNext) {
        kicker.appendChild(document.createTextNode(label + " "));
        kicker.appendChild(arrow);
      } else {
        kicker.appendChild(arrow);
        kicker.appendChild(document.createTextNode(" " + label));
      }
      var title = document.createElement("span");
      title.className = "pager-title";
      title.textContent = entry.text;
      a.appendChild(kicker);
      a.appendChild(title);
      return a;
    }
    if (prev) inner.appendChild(pagerLink("上一篇", prev, false));
    if (next) inner.appendChild(pagerLink("下一篇", next, true));
    navEl.appendChild(inner);
    main.appendChild(navEl);
  })();

  /* ── 页脚年份 ── */
  var year = document.getElementById("year");
  if (year) year.textContent = String(new Date().getFullYear());
})();
