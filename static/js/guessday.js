// Which guess the /guessing/today/ and /guessing/tomorrow/ pages show, decided in
// the browser from each guess's draw date and the India clock, so the pages stay
// right at midnight and when a rebuild is late. scripts/build_site.py has the same
// rules in guess_state() for the page as built; tests/test_guessday.py checks both
// give the same answers.
(function (root) {
  "use strict";

  function addDays(iso, n) {
    var d = new Date(iso + "T00:00:00Z");
    d.setUTCDate(d.getUTCDate() + n);
    return d.toISOString().slice(0, 10);
  }
  function minutes(hhmm) {
    var p = hhmm.split(":");
    return +p[0] * 60 + +p[1];
  }

  // page: "today" | "tomorrow"; today: IST date YYYY-MM-DD; now: minutes since IST
  // midnight; guesses: [{date, ...}]; results: draw dates with a saved result;
  // cfg: {release: "10:00", late: "14:00"}.
  // Returns {state, date, guess}: state is "numbers", "over", "coming", "shortly" or "none".
  function guessState(page, today, now, guesses, results, cfg) {
    var date = page === "today" ? today : addDays(today, 1);
    var guess = null;
    (guesses || []).forEach(function (g) { if (g.date === date) guess = g; });
    var drawn = (results || []).indexOf(date) !== -1;
    if (page === "today") {
      if (drawn) return { state: "over", date: date, guess: null };
      return { state: guess ? "numbers" : "none", date: date, guess: guess };
    }
    if (guess) return { state: "numbers", date: date, guess: guess };
    if (now < minutes(cfg.release)) return { state: "coming", date: date, guess: null };
    if (now < minutes(cfg.late)) return { state: "shortly", date: date, guess: null };
    return { state: "none", date: date, guess: null };
  }

  root.guessState = guessState;
  if (typeof module !== "undefined" && module.exports) module.exports = { guessState: guessState };
})(typeof window !== "undefined" ? window : this);
