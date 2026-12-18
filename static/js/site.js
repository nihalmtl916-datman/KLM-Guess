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
  document.querySelectorAll(".strip a[data-date]").forEach(function (a) {
    if (a.dataset.date === today) a.textContent = T.strip_today;
    else if (a.dataset.date === yesterday) a.textContent = T.strip_yesterday;
    // otherwise keep the built label, e.g. "16 December"
  });

  // --- Ticket check ------------------------------------------------------------
  var money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
  function fill(msg, v) {
    return msg.replace(/\{(\w+)\}/g, function (_, k) { return v[k] != null ? v[k] : ""; });
  }
  function prizeName(tier) { return tier === "Cons" ? T.cons : tier; }

  function check(draw, raw, out) {
    out.textContent = "";
    function say(text, cls) {
      var p = document.createElement("p");
      p.textContent = text;
      if (cls) p.className = cls;
      out.appendChild(p);
    }
    var input = raw.toUpperCase().replace(/[^A-Z0-9]/g, "");
    var full = /^([A-Z]{2})(\d{6})$/.exec(input);
    var four = /^\d{4}$/.test(input) ? input : null;
    if (!full && !four) { say(T.check_bad_input, "warn"); return; }

    var ticket = full ? full[1] + " " + full[2] : null;
    var digits = full ? full[2].slice(-4) : four;
    var wins = 0;
    draw.tiers.forEach(function (t) {
      var v = { ticket: ticket, digits: digits, prize: prizeName(t.tier),
                amount: t.amount ? money.format(t.amount) : "" };
      if (full && t.tickets.indexOf(ticket) !== -1) { say(fill(T.check_won, v), "win"); wins++; }
      if (t.endings.indexOf(digits) !== -1) {
        say(fill(full ? T.check_won : T.check_ending_won, v), "win"); wins++;
      }
    });
    if (!wins) say(fill(full ? T.check_not_won : T.check_ending_not_won,
                        { ticket: ticket, digits: digits }), "lose");
    if (four) say(T.check_need_full, "note");
    say(T.check_verify, "note");
  }

  var cache = {};
  document.querySelectorAll("form.ticket-check").forEach(function (form) {
    var out = form.querySelector(".check-result");
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var raw = form.ticket.value;
      if (form.dataset.draw) {  // this page's draw, embedded in the page
        check(JSON.parse(document.getElementById(form.dataset.draw).textContent), raw, out);
        return;
      }
      var date = form[form.dataset.select].value;  // /search/: chosen date
      if (cache[date]) { check(cache[date], raw, out); return; }
      fetch("/data/draws/" + date + ".json")
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (d) { cache[date] = d; check(d, raw, out); })
        .catch(function () { out.textContent = T.check_load_error; });
    });
  });
})();
