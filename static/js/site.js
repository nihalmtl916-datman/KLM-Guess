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

  // --- Guessing: /guessing/today/ and /guessing/tomorrow/ -------------------------
  // The page as built may be older than the clock (midnight, a late rebuild), so the
  // guess shown is picked again here from the India date and time (guessday.js).
  function istMinutes() {
    var parts = {};
    new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit",
      minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date())
      .forEach(function (x) { parts[x.type] = +x.value; });
    return parts.hour * 60 + parts.minute;
  }
  function clockLabel(hhmm) {  // "10:00" -> "10 AM", "13:30" -> "1:30 PM"
    var p = hhmm.split(":"), h = +p[0], m = +p[1], suffix = h < 12 ? " AM" : " PM";
    h = h % 12 || 12;
    return (m ? h + ":" + (m < 10 ? "0" : "") + m : "" + h) + suffix;
  }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function showGuessDay() {
    var dataEl = document.getElementById("guess-data"), box = document.querySelector(".guess-day");
    if (!dataEl || !box || !window.guessState) return;
    var data = JSON.parse(dataEl.textContent), page = data.page;
    var st = window.guessState(page, istToday(), istMinutes(), data.guesses, data.results, data);
    if (box.dataset.state === st.state && box.dataset.date === st.date) return;
    var when = T["guess_" + page], g = st.guess, title, desc, name, other;
    if (g) {
      title = T.guess_title.replace("{when}", when).replace("{lottery}", g.lottery).replace("{short}", g.short);
      desc = T.guess_description.replace("{when}", when.toLowerCase()).replace("{count}", g.numbers.length)
        .replace("{lottery}", g.lottery).replace("{long}", g.long);
      name = g.lottery + ", " + g.weekday;
    } else {
      title = T.guess_title_plain.replace("{when}", when);
      desc = T.guess_description_plain.replace("{when}", when.toLowerCase());
      name = { over: T.guess_over, shortly: T.guess_shortly, none: T.guess_none_for_draw,
               coming: T.guess_coming_at.replace("{time}", clockLabel(data.release)) }[st.state];
      other = page === "today" ? "tomorrow" : "today";
    }
    document.title = title + " | " + data.site;
    var meta = document.querySelector('meta[name="description"]');
    if (meta) meta.setAttribute("content", desc);
    var h1 = el("h1", "guess-h1");
    h1.appendChild(el("span", "kicker", T.guess_kicker.replace("{when}", when)));
    h1.appendChild(document.createTextNode(" "));
    h1.appendChild(el("span", "gd-name", name));
    var body = [h1];
    if (g) {
      var ul = el("ul", "guess-nums");
      g.numbers.forEach(function (n) { ul.appendChild(el("li", null, n)); });
      body.push(ul);
    } else {
      var p = el("p"), a = el("a", "guess-btn", T["guess_to_" + other]);
      a.href = (data.lp || "") + "/guessing/" + other + "/";
      p.appendChild(a); body.push(p);
    }
    box.textContent = "";
    body.forEach(function (n) { box.appendChild(n); });
    box.dataset.state = st.state; box.dataset.date = st.date;
  }
  showGuessDay();
  setInterval(showGuessDay, 60000);  // midnight, 10 AM and 2 PM switch without a reload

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
