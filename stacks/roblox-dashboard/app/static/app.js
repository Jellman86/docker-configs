"use strict";
// Draws the page from /api/numbers. Every name comes from Roblox or the games
// list, so text only ever goes in as text, never as HTML.

const page = document.getElementById("page");
const DEVICES = { Tablet: "Tablet", Console: "Console", Computer: "Computer", Phone: "Phone", VR: "VR headset" };
const pick = { game: null, span: 14, day: null, table: false };
let board = null;

function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs || {})) {
    if (name === "onclick") node.addEventListener("click", value);
    else if (value === true) node.setAttribute(name, "");
    else if (value !== false && value != null) node.setAttribute(name, value);
  }
  node.append(...children.flat().filter((child) => child != null && child !== false));
  return node;
}

const noon = (day) => new Date(day + "T12:00:00Z");
const say = (day, options) => new Intl.DateTimeFormat("en-GB", { timeZone: "UTC", ...options }).format(noon(day));
const longDay = (day) => say(day, { weekday: "long", day: "numeric", month: "long" });
function clock(stamp) {
  const moment = new Date(stamp);
  const today = moment.toDateString() === new Date().toDateString();
  return new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", ...(today ? {} : { weekday: "long" }) }).format(moment);
}
const sum = (values) => Object.values(values).reduce((total, value) => total + value, 0);
const number = (value) => value.toLocaleString("en-GB");
const many = (count, one, more) => `${number(count)} ${count === 1 ? one : more}`;
const players = (day) => day.new + day.returning;

function spell(hours) {
  const minutes = Math.round(hours * 60);
  if (minutes < 60) return hours > 0 && minutes === 0 ? "under 1 min" : `${minutes} min`;
  const rest = minutes % 60;
  if (minutes >= 600) return `${number(Math.round(hours))} h`;
  return `${Math.floor(minutes / 60)} h${rest ? ` ${rest} min` : ""}`;
}

function days(game) {
  return game.numbers.days.slice(-pick.span);
}

// A round number at or above the tallest column.
function ceiling(value) {
  if (value <= 0) return 1;
  const unit = 10 ** Math.floor(Math.log10(value));
  return [1, 2, 3, 4, 5, 6, 8, 10].map((step) => step * unit).find((top) => top >= value);
}

function tick(day, index, all) {
  const crowded = all.length > 14;
  const fromEnd = all.length - 1 - index;
  if (crowded && fromEnd % 7 !== 0) return el("span", { class: "tick" });
  return el("span", { class: "tick" }, el("b", {}, say(day.day, { day: "numeric" })),
    crowded ? say(day.day, { month: "short" }) : say(day.day, { weekday: "short" }).slice(0, 2));
}

// Keeps the label on the tallest column inside the card at either edge.
function capClass(index, all) {
  if (index < all.length / 7) return "cap first";
  return index >= all.length - all.length / 7 ? "cap last" : "cap";
}

function describe(day) {
  if (day.pending) return `${longDay(day.day)}: not in yet`;
  return `${longDay(day.day)}: ${many(players(day), "player", "players")}, ${day.new} new, ` +
    `${many(sum(day.visits), "visit", "visits")}, ${spell(sum(day.hours))} played`;
}

function playersChart(game) {
  const list = days(game);
  const most = Math.max(...list.map(players), 1);
  const bricks = most <= 8;
  const size = bricks ? `calc((100% - ${(most - 1) * 2 + 24}px) / ${Math.max(most, 4)})` : null;
  const top = ceiling(most);
  const chart = el("div", { class: "chart", role: "group", "aria-label": "Players each day. Choose a day to see more." });
  list.forEach((day, index) => {
    const plot = el("span", { class: "plot" });
    if (day.pending) plot.append(el("span", { class: "wait-box" }));
    else if (bricks) {
      for (let n = 0; n < players(day); n += 1) {
        const last = n === players(day) - 1;
        const brick = el("span", { class: `brick${n >= day.returning ? " new" : ""}${last ? " top" : ""}` });
        brick.style.height = size;
        plot.append(brick);
      }
    } else {
      [["returning", day.returning], ["new", day.new]].forEach(([kind, value]) => {
        if (!value) return;
        const bar = el("span", { class: `bar ${kind}${kind === "returning" && day.new ? " under" : ""}` });
        bar.style.height = `calc((100% - 20px) * ${value / top})`;
        plot.append(bar);
      });
      if (players(day) === most) plot.append(el("span", { class: capClass(index, list) }, number(most)));
    }
    chart.append(el("button", {
      type: "button", class: "col", "aria-pressed": String(day.day === pick.day), "aria-label": describe(day),
      title: describe(day), onclick: () => { pick.day = day.day; draw(); },
    }, plot, tick(day, index, list)));
  });
  return chart;
}

function timeChart(game) {
  const list = days(game);
  const most = Math.max(...list.map((day) => sum(day.hours)), 0);
  const chart = el("div", { class: "chart short", role: "group", "aria-label": "Time played each day" });
  list.forEach((day, index) => {
    const hours = sum(day.hours);
    const plot = el("span", { class: "plot" });
    if (day.pending) plot.append(el("span", { class: "wait-box" }));
    else if (hours > 0) {
      const bar = el("span", { class: "bar" });
      bar.style.height = `calc((100% - 20px) * ${hours / most})`;
      plot.append(bar);
      if (hours === most) plot.append(el("span", { class: capClass(index, list) }, spell(hours)));
    }
    chart.append(el("button", {
      type: "button", class: "col", "aria-pressed": String(day.day === pick.day), "aria-label": describe(day),
      title: describe(day), onclick: () => { pick.day = day.day; draw(); },
    }, plot, tick(day, index, list)));
  });
  return chart;
}

function timeNote(game) {
  const day = game.numbers.days.find((entry) => entry.day === pick.day);
  return `${longDay(day.day)}: ${day.pending ? "not in yet" : spell(sum(day.hours))}`;
}

function dayFacts(game) {
  const day = game.numbers.days.find((entry) => entry.day === pick.day);
  if (!day) return null;
  if (day.pending) {
    return el("div", { class: "day", "aria-live": "polite" }, el("h3", {}, longDay(day.day)),
      el("p", {}, "Not in yet. Roblox usually releases a day's numbers by the next evening."));
  }
  const fact = (name, value, extra) => el("div", {}, el("dt", {}, name), el("dd", {}, value, extra ? el("small", {}, ` ${extra}`) : null));
  return el("div", { class: "day", "aria-live": "polite" }, el("h3", {}, longDay(day.day)),
    el("dl", { class: "facts" },
      fact("Players", number(players(day)), day.new ? `(${number(day.new)} new)` : null),
      fact("Visits", number(sum(day.visits))),
      fact("Time played", spell(sum(day.hours))),
      fact("Saw it on Roblox", number(day.shown), day.shown === 1 ? "person" : "people")));
}

function lead(game) {
  const { people, lastNew } = game.numbers;
  const count = people[String(pick.span)] || 0;
  const waiting = days(game).filter((day) => day.pending);
  const lines = [];
  if (lastNew) lines.push(el("p", {}, "Last new player: ", el("b", {}, longDay(lastNew)), "."));
  else lines.push(el("p", {}, "No new players in the last year."));
  if (waiting.length) {
    const names = waiting.map((day) => say(day.day, { weekday: "long" })).join(" and ");
    lines.push(el("p", { class: "note" }, `${names} ${waiting.length === 1 ? "isn't" : "aren't"} in yet. Roblox usually releases a day's numbers by the next evening.`));
  }
  return el("section", { class: "lead full" },
    el("p", { class: "big" }, el("b", {}, number(count)),
      el("span", {}, `${["people have", "person has"][count] || "different people have"} played in the last ${pick.span === 14 ? "2" : "4"} weeks`)),
    el("div", {}, lines));
}

function devices(game) {
  const totals = {};
  for (const day of days(game)) {
    for (const [name, visits] of Object.entries(day.visits)) (totals[name] ||= [0, 0])[0] += visits;
    for (const [name, hours] of Object.entries(day.hours)) (totals[name] ||= [0, 0])[1] += hours;
  }
  const rows = Object.entries(totals).sort((a, b) => b[1][1] - a[1][1]);
  if (!rows.length) return null;
  return el("section", {}, el("h2", {}, "Played on"),
    el("table", {},
      el("thead", {}, el("tr", {}, el("th", { scope: "col" }, "Device"), el("th", { scope: "col" }, "Visits"),
        el("th", { scope: "col" }, "Time"), el("th", { scope: "col" }, "Average visit"))),
      el("tbody", {}, rows.map(([name, [visits, hours]]) => el("tr", {},
        el("th", { scope: "row" }, DEVICES[name] || name), el("td", {}, number(visits)), el("td", {}, spell(hours)),
        el("td", {}, visits ? spell(hours / visits) : "?"))))));
}

function winners(game) {
  const { sides, results } = game.numbers;
  if (!sides.length) return null;
  const from = days(game)[0].day;
  const recent = results.filter((entry) => entry.day >= from);
  const unknown = recent.filter((entry) => entry.kind === "unknown").reduce((total, entry) => total + entry.wins[0], 0);
  const names = {};
  const all = [0, 0];
  for (const entry of recent.filter((one) => one.kind === "who")) {
    const row = (names[entry.name] ||= [0, 0]);
    entry.wins.forEach((wins, side) => { row[side] += wins; all[side] += wins; });
  }
  const total = all[0] + all[1];
  const section = el("section", {}, el("h2", {}, "Who wins"));
  if (!total) {
    section.append(el("p", { class: "note" }, "No finished rounds in this time."));
    return section;
  }
  const bar = el("div", { class: "split", role: "img", "aria-label": sides.map((name, side) => `${name} ${all[side]}`).join(", ") });
  all.forEach((wins, side) => {
    if (!wins) return;
    const part = el("div", { class: "ab"[side] }, number(wins));
    part.style.flex = `${wins} 1 2.5rem`;
    bar.append(part);
  });
  section.append(bar, el("div", { class: "key" }, sides.map((name, side) => el("span", {}, el("i", { class: "ab"[side] }), `${name} won`))),
    el("table", {},
      el("thead", {}, el("tr", {}, el("th", { scope: "col" }, sides[0]), sides.map((name) => el("th", { scope: "col" }, `${name} won`)))),
      el("tbody", {}, Object.entries(names).sort((a, b) => sum(b[1]) - sum(a[1])).map(([name, wins]) =>
        el("tr", {}, el("th", { scope: "row" }, name), wins.map((value) => el("td", {}, number(value))))))),
    el("p", { class: "note" }, "Counted once for each player in a round, so a round with two players counts twice." +
      (unknown ? ` ${many(unknown, "more result doesn't", "more results don't")} say who won.` : "")));
  return section;
}

function extras(game) {
  const list = game.numbers.counts;
  if (!list.length) return null;
  const from = days(game)[0].day;
  return el("section", {}, el("h2", {}, "Also in the game"),
    el("table", {}, el("tbody", {}, list.map((count) => el("tr", {}, el("th", { scope: "row" }, count.label),
      el("td", {}, number(Object.entries(count.days).filter(([day]) => day >= from).reduce((total, [, value]) => total + value, 0))))))));
}

function table(game) {
  const row = (day) => el("tr", {}, el("th", { scope: "row" }, say(day.day, { weekday: "short", day: "numeric", month: "short" })),
    day.pending ? el("td", { colspan: "5" }, "Not in yet")
      : [players(day), day.new, sum(day.visits), spell(sum(day.hours)), day.shown].map((value) => el("td", {}, typeof value === "number" ? number(value) : value)));
  const details = el("details", { open: pick.table }, el("summary", {}, "Every day as a table"),
    el("div", { class: "wide" }, el("table", {},
      el("thead", {}, el("tr", {}, ["Day", "Players", "New", "Visits", "Time", "Saw it"].map((name) => el("th", { scope: "col" }, name)))),
      el("tbody", {}, days(game).slice().reverse().map(row)))));
  details.addEventListener("toggle", () => { pick.table = details.open; });
  return el("section", { class: "full" }, details);
}

function icon(game) {
  return game.icon ? el("img", { class: "icon", src: `/icon/${game.id}`, alt: "", width: "72", height: "72" }) : el("span", { class: "icon" });
}

function chooser() {
  if (board.games.length < 2) return null;
  return el("nav", { class: "games", "aria-label": "Games" }, board.games.map((game) => {
    const people = game.numbers ? game.numbers.people["14"] || 0 : null;
    return el("button", { type: "button", "aria-pressed": String(game.id === pick.game), onclick: () => { pick.game = game.id; pick.day = null; draw(); } },
      icon(game), el("span", {}, el("b", {}, game.name), el("small", {}, people === null ? "No numbers yet" : `${many(people, "person", "people")} in 2 weeks`)));
  }));
}

function draw() {
  const game = board.games.find((one) => one.id === pick.game) || board.games[0];
  pick.game = game.id;
  const keep = document.activeElement && document.activeElement.getAttribute("aria-label");
  const parts = [chooser(), el("header", {}, icon(game), el("div", { class: "name" }, el("h1", {}, game.name),
    el("p", {}, game.checked ? `Checked at ${clock(game.checked)}` : "Not checked yet")),
    el("div", { class: "spans", role: "group", "aria-label": "How far back" }, board.spans.map((span) =>
      el("button", { type: "button", "aria-pressed": String(span === pick.span), onclick: () => { pick.span = span; draw(); } }, `${span / 7} weeks`))))];
  if (game.problem) {
    parts.push(el("p", { class: "problem", role: "status" }, game.problem + (game.checked ? ` These are the numbers from ${clock(game.checked)}.` : "") +
      (board.next ? ` Trying again at ${clock(board.next)}.` : "")));
  }
  if (game.numbers) {
    const list = days(game);
    if (!list.some((day) => day.day === pick.day)) {
      pick.day = (list.filter((day) => !day.pending).pop() || list[list.length - 1]).day;
    }
    const waiting = list.some((day) => day.pending);
    parts.push(el("div", { class: "board" }, lead(game),
      el("section", { class: "full" }, el("h2", {}, "Players each day"),
        el("div", { class: "key" }, el("span", {}, el("i", {}), "Played before"), el("span", {}, el("i", { class: "new" }), "New"),
          waiting ? el("span", {}, el("i", { class: "wait" }), "Not in yet") : null),
        playersChart(game), dayFacts(game)),
      el("section", {}, el("h2", {}, "Time played each day"), el("p", { class: "note" }, timeNote(game)), timeChart(game)),
      devices(game), winners(game), extras(game), table(game)));
  } else if (!game.problem) parts.push(el("p", { class: "waiting" }, "Asking Roblox for the numbers. This takes a few seconds."));
  parts.push(el("footer", {}, el("p", {}, `The page asks Roblox again every hour${board.next ? `, next at ${clock(board.next)}` : ""}. Days run from midnight to midnight, UK winter time.`)));
  const slid = page.querySelector(".games")?.scrollLeft || 0;
  page.replaceChildren(...parts.filter(Boolean));
  const games = page.querySelector(".games");
  if (games) {
    const chosen = games.querySelector("[aria-pressed=true]");
    games.scrollLeft = slid;
    if (chosen.offsetLeft < games.scrollLeft || chosen.offsetLeft + chosen.offsetWidth > games.scrollLeft + games.clientWidth) {
      games.scrollLeft = chosen.offsetLeft - 16;
    }
  }
  if (keep) [...page.querySelectorAll("button")].find((button) => button.getAttribute("aria-label") === keep)?.focus();
}

async function load() {
  let wait = 5 * 60 * 1000;
  try {
    const reply = await fetch("/api/numbers", { cache: "no-store" });
    if (!reply.ok) throw new Error(String(reply.status));
    board = await reply.json();
    if (board.games.some((game) => !game.numbers && !game.problem)) wait = 3000;
    draw();
  } catch (error) {
    if (!board) page.replaceChildren(el("p", { class: "waiting" }, "The dashboard isn't answering. Trying again in a moment."));
    wait = 15000;
  }
  setTimeout(load, wait);
}

document.addEventListener("visibilitychange", () => { if (!document.hidden && board) fetch("/api/numbers", { cache: "no-store" }).then((reply) => reply.json()).then((fresh) => { board = fresh; draw(); }).catch(() => {}); });
load();
