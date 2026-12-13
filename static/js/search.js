// Ticket search: runs entirely in the browser. Loads one small JSON file per draw.
(function () {
  "use strict";
  var form = document.getElementById("ticket-search");
  var out = document.getElementById("search-result");
  var T = JSON.parse(document.getElementById("search-text").textContent);
  var cache = {};
  var money = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });

  function fill(msg, vals) {
    return msg.replace(/\{(\w+)\}/g, function (_, k) { return vals[k] != null ? vals[k] : ""; });
  }
  function prizeName(tier) { return tier === "Cons" ? T.cons : tier; }
  function amount(a) { return a ? money.format(a) : ""; }
  function line(text, cls) {
    var p = document.createElement("p");
    p.textContent = text;
    if (cls) p.className = cls;
    out.appendChild(p);
  }

  function check(draw, raw) {
    out.textContent = "";
    var input = raw.toUpperCase().replace(/[^A-Z0-9]/g, "");
    var full = /^([A-Z]{2})(\d{6})$/.exec(input);
    var four = /^\d{4}$/.test(input) ? input : null;
    if (!full && !four) { line(T.search_bad_input, "warn"); return; }

    var drawName = draw.lottery + " " + draw.code;
    var digits = full ? full[2].slice(-4) : four;
    var ticket = full ? full[1] + " " + full[2] : four;
    var found = 0;

    draw.tiers.forEach(function (t) {
      var v = { ticket: ticket, prize: prizeName(t.tier), amount: amount(t.amount), digits: digits };
      if (full && t.tickets.indexOf(ticket) !== -1) { line(fill(T.search_won, v), "win"); found++; }
      if (t.endings.indexOf(digits) !== -1) {
        line(fill(full ? T.search_won : T.search_ending_wins, v), "win"); found++;
      }
      if (four) {
        var same = t.tickets.filter(function (tk) { return tk.slice(-4) === digits; });
        if (same.length) {
          v.ticket = same.join(", ");
          v.count = same.length;
          line(fill(same.length > 1 ? T.search_full_only_many : T.search_full_only, v));
        }
      }
    });
    if (!found) {
      line(fill(four ? T.search_no_ending : T.search_no_prize,
                { ticket: ticket, digits: digits, draw: drawName }));
    }
    line(T.search_verify, "note");
    var a = document.createElement("a");
    a.href = "/result/" + draw.date + "/";
    a.textContent = T.search_open_result + " →";
    out.appendChild(a);
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var date = form.draw.value;
    var ticket = form.ticket.value;
    if (cache[date]) { check(cache[date], ticket); return; }
    fetch("/data/draws/" + date + ".json")
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) { cache[date] = d; check(d, ticket); })
      .catch(function () { out.textContent = ""; line(T.search_load_error, "warn"); });
  });
})();
