// Small page script: strip labels (India time) and the ticket check. No framework.
(function () {
  "use strict";
  var textEl = document.getElementById("site-text");
  var T = textEl ? JSON.parse(textEl.textContent) : {};

  // --- "Today / Yesterday / 16 December" -------------------------------------
  function istToday() {
    // en-CA formats as YYYY-MM-DD
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit"
    }).format(new Date());
  }
  function addDays(iso, n) {
    var d = new Date(iso + "T00:00:00Z");
    d.setUTCDate(d.getUTCDate() + n);
    return d.toISOString().slice(0, 10);
  }
  var today = istToday(), yesterday = addDays(today, -1);
  document.querySelectorAll(".strip a[data-date] .sd").forEach(function (el) {
    var d = el.parentNode.dataset.date;
    if (d === today) el.textContent = T.strip_today;
    else if (d === yesterday) el.textContent = T.strip_yesterday;
    // otherwise keep the built label, e.g. "16 December"
  });

  // --- Guessing countdown: "Next guess in 3h 20m" (India time) -------------------
  // Guesses for tomorrow's draw are saved at the release time (17:30 IST). After
  // that, until the new build shows them, it says "Numbers coming shortly" (with a
  // cap at 20:30 IST, when the backup runs are over).
  var COMING_UNTIL = 20 * 60 + 30;
  function istNow() {
    var parts = {};
    new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit",
      minute: "2-digit", second: "2-digit", hourCycle: "h23" }).formatToParts(new Date())
      .forEach(function (x) { parts[x.type] = +x.value; });
    return parts.hour * 60 + parts.minute + parts.second / 60;  // minutes since IST midnight
  }
  function duration(mins) {
    mins = Math.ceil(mins);
    var h = Math.floor(mins / 60), m = mins % 60;
    return h ? h + "h " + m + "m" : m + "m";
  }
  function tickCountdown(box) {
    var rel = box.dataset.release.split(":"), release = +rel[0] * 60 + +rel[1];
    var now = istNow(), date = istToday(), tomorrow = addDays(date, 1);
    var label = box.querySelector(".cd-label"), time = box.querySelector(".cd-time");
    var left, target = tomorrow;  // target: the draw the next numbers are for
    if (box.dataset.latest >= tomorrow) {  // tomorrow's are out
      left = 24 * 60 - now + release; target = addDays(date, 2);
    } else if (now < release) left = release - now;
    else if (now < COMING_UNTIL) left = null;
    else { left = 24 * 60 - now + release; target = addDays(date, 2); }
    showNext(box, target);
    var text = left === null ? "" : duration(left);
    box.classList.toggle("coming", left === null);
    label.textContent = left === null ? T.guess_coming : T.guess_next_in;
    if (time.textContent !== text) {  // subtle fade when the time changes
      time.classList.remove("fade"); void time.offsetWidth; time.classList.add("fade");
      time.textContent = text;
    }
  }
  // "Next: Bhagyathara, Monday" (or just the weekday when the lottery isn't certain)
  function showNext(box, target) {
    var el = box.querySelector(".cd-next");
    if (!el || !T.guess_next) return;
    var days = JSON.parse(box.dataset.next || "{}");
    var weekday = new Intl.DateTimeFormat("en-GB", { weekday: "long", timeZone: "UTC" })
      .format(new Date(target + "T00:00:00Z"));
    var name = days[target];
    el.textContent = (name ? T.guess_next.replace("{lottery}", name) : T.guess_next_day)
      .replace("{weekday}", weekday);
  }
  document.querySelectorAll(".countdown[data-release]").forEach(function (box) {
    tickCountdown(box);
    setInterval(function () { tickCountdown(box); }, 20000);
  });

  // --- Ticket check ------------------------------------------------------------
  var money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
  function fill(msg, v) {
    return msg.replace(/\{(\w+)\}/g, function (_, k) { return v[k] != null ? v[k] : ""; });
  }
  function prizeName(tier) { return tier === "Cons" ? T.cons : tier; }

  var MAX_LIST = 40;  // keep the live list short on phones

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  // A prize number with the typed digits marked, e.g. DN 81<mark>4011</mark>
  function marked(number, digits, at) {
    var span = el("span", "num");
    var i = at != null ? at : number.lastIndexOf(digits);
    span.appendChild(document.createTextNode(number.slice(0, i)));
    span.appendChild(el("mark", null, number.slice(i, i + digits.length)));
    span.appendChild(document.createTextNode(number.slice(i + digits.length)));
    return span;
  }
  // Every prize number in the draw: full tickets ("DN 814011") and endings ("4011").
  function prizeNumbers(draw) {
    var list = [];
    draw.tiers.forEach(function (t) {
      var v = { prize: prizeName(t.tier), amount: t.amount ? money.format(t.amount) : "" };
      t.tickets.forEach(function (n) { list.push({ number: n, digits: n.slice(3), full: true, tier: v }); });
      t.endings.forEach(function (n) { list.push({ number: n, digits: n, full: false, tier: v }); });
    });
    return list;
  }
  function section(out, title, cls) {
    var box = el("section", "check-group " + (cls || ""));
    if (title) box.appendChild(el("h3", null, title));
    out.appendChild(box);
    return box;
  }
  function row(box, p, digits, at) {
    var li = el("div", "match");
    li.appendChild(marked(p.number, digits, at));
    li.appendChild(el("span", "prize", p.tier.prize + " · " + p.tier.amount));
    box.appendChild(li);
  }

  // mode "live": called while typing (silent until 3 digits); "submit": the button.
  function check(draw, raw, out, mode) {
    out.textContent = "";
    function say(box, text, cls) { box.appendChild(el("p", cls, text)); }
    var input = raw.toUpperCase().replace(/[^A-Z0-9]/g, "");
    var full = /^([A-Z]{2})(\d{6})$/.exec(input);
    var digitsOnly = /^\d{3,6}$/.test(input) ? input : null;
    if (!full && !digitsOnly) {
      if (mode === "submit") say(out, T.check_bad_input, "warn");
      return;
    }
    var all = prizeNumbers(draw);
    var top = section(out, null, "check-top");

    if (full) {  // exact ticket: every prize
      var ticket = full[1] + " " + full[2], last4 = full[2].slice(-4), wins = 0;
      all.forEach(function (p) {
        var v = { ticket: ticket, digits: last4, prize: p.tier.prize, amount: p.tier.amount };
        if (p.full && p.number === ticket) { say(top, fill(T.check_won, v), "win"); wins++; }
        if (!p.full && p.number === last4) { say(top, fill(T.check_won, v), "win"); wins++; }
      });
      if (!wins) say(top, fill(T.check_not_won, { ticket: ticket }), "lose");
      say(out, T.check_verify, "note");
      return;
    }

    var d = digitsOnly, shown = {};
    if (d.length >= 4) {  // ending prizes, and full-number prizes ending the same way
      var end4 = d.slice(-4), hits = 0, groups = [], byKey = {};
      all.forEach(function (p) {
        if (!p.full && p.number === end4) {
          say(top, fill(T.check_ending_won, { digits: end4, prize: p.tier.prize, amount: p.tier.amount }), "win");
          hits++; shown[p.number] = 1;
        }
        if (p.full && p.digits.slice(-d.length) === d) {  // group e.g. 11 consolation series
          var key = p.tier.prize + p.digits;
          if (!byKey[key]) groups.push(byKey[key] = { tier: p.tier, digits: p.digits, series: [] });
          byKey[key].series.push(p.number.slice(0, 2));
          hits++; shown[p.number] = 1;
        }
      });
      groups.forEach(function (g) {
        var v = { prize: g.tier.prize, amount: g.tier.amount, digits: g.digits,
                  ticket: g.series[0] + " " + g.digits, series: g.series.join(", ") };
        say(top, fill(g.series.length > 1 ? T.check_full_match_many : T.check_full_match, v), "win maybe");
      });
      if (!hits) say(top, fill(T.check_ending_not_won, { digits: d }), "lose");
    } else {
      say(top, fill(T.check_type_more, { digits: d }), "note");
    }

    var contains = all.filter(function (p) { return !shown[p.number] && p.digits.indexOf(d) !== -1; });
    if (contains.length) {
      var box = section(out, fill(T.check_contains, { digits: d, count: contains.length }), "check-contains");
      contains.slice(0, MAX_LIST).forEach(function (p) { row(box, p, d, p.number.length - p.digits.length + p.digits.indexOf(d)); });
      if (contains.length > MAX_LIST) say(box, fill(T.check_more, { count: contains.length - MAX_LIST }), "note");
    }

    if (d.length === 4) {  // close: same last 3 digits, not an exact match
      var last3 = d.slice(-3);
      var close = all.filter(function (p) {
        return !shown[p.number] && p.digits.slice(-3) === last3 && p.digits.slice(-4) !== d;
      });
      if (close.length) {
        var cbox = section(out, fill(T.check_close, { last3: last3 }), "check-close");
        close.slice(0, MAX_LIST).forEach(function (p) { row(cbox, p, last3); });
      }
    }
    // one short note under the answer
    say(out, d.length >= 4 ? T.check_need_full : T.check_verify, "note");
  }

  var cache = {};
  document.querySelectorAll("form.ticket-check").forEach(function (form) {
    var out = form.querySelector(".check-result");
    function withDraw(fn) {
      if (form.dataset.draw) {  // this page's draw, embedded in the page
        fn(JSON.parse(document.getElementById(form.dataset.draw).textContent));
        return;
      }
      var date = form[form.dataset.select].value;  // /search/: chosen date
      if (cache[date]) { fn(cache[date]); return; }
      fetch("/data/draws/" + date + ".json")
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (d) { cache[date] = d; fn(d); })
        .catch(function () { out.textContent = T.check_load_error; });
    }
    function run(mode) { withDraw(function (draw) { check(draw, form.ticket.value, out, mode); }); }
    form.addEventListener("submit", function (e) { e.preventDefault(); run("submit"); });
    form.ticket.addEventListener("input", function () { run("live"); });  // live from the 3rd digit
    if (form.dataset.select) form[form.dataset.select].addEventListener("change", function () { run("live"); });
  });
})();
