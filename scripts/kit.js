/* Kit.stats(id, level): the 2009 El Bruto brute builder, ported from the
   decompiled client (class 3jcm5, 9FeuX / 7jqET / --ZYz / ]4QgX / )HIHO / }]CM1( / }M=qT).
   Deterministic: same (id, level) -> same result. No network, no Math.random. */
(function (root) {
  'use strict';

  // Enum sizes and names are indices into the client's _Permanent / _Super / _Followers / _Weapons.
  var BONUS_PERMANENT = 0, BONUS_SUPER = 1, BONUS_FOLLOWERS = 2, BONUS_WEAPONS = 3;

  // Skill/weapon/pet draw table (client: 5e{K.}_GF6( ): [kind, index, weight], in table order.
  var TABLE = [
    [0,0,60],[0,1,60],[0,2,60],[0,3,60],[0,4,1],[0,5,10],[0,6,10],[0,7,20],[0,8,4],[0,9,10],
    [0,10,20],[0,11,4],[0,12,30],[0,13,1],[0,14,3],[0,15,10],[0,16,5],[0,17,1],[0,18,3],
    [1,0,10],[1,1,20],[1,2,8],[1,3,16],[1,4,6],[1,5,1],[1,6,4],[1,7,2],[1,8,2],
    [2,0,20],[2,1,8],[2,2,2],[2,4,1],[2,3,1],
    [3,1,80],[3,2,100],[3,3,40],[3,4,70],[3,5,10],[3,6,40],[3,7,6],[3,8,3],[3,9,4],[3,10,2],[3,11,8],
    [3,13,50],[3,14,6],[3,15,20],[3,16,4],[3,17,3],[3,18,6],
    [3,19,2],[3,20,2],[3,21,2],[3,22,2],[3,23,2],[3,24,2],[3,25,2],[3,26,2],[3,27,2]
  ];

  // Weapon ids used by --ZYz.
  var WEAPON_CHANCE_OFF = [19, 20, 21, 22, 24, 25, 26, 27];             // each zeroed with p=3/4
  var WEAPON_ALWAYS_POOL = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 14, 15, 16, 17]; // 0..2 of them zeroed

  var PET_COST = { 0: 2, 1: 2, 2: 2, 3: 6, 4: 8 };                       // endurance lost per follower id
  var PERM_STAT = [[0, 'str'], [1, 'agi'], [2, 'spd'], [3, 'end']];
  var STAT_PERK_W = [3, 1, 0, 0];                                         // weights after n-th stat perk

  // Names: only what is proven by ground truth is named (see kit-test.mjs); the rest stay "weapon#N".
  var WEAPON_NAMES = { 2: 'sword', 13: 'club' };
  var PERM_NAMES = {};

  function Rng(id) {
    var seed = (id >= 0 ? id : -id) + 131;           // client: 9K.3xyY
    this.s = seed;
  }
  Rng.prototype.next = function () {                 // client: 9n6 / inline
    this.s = (this.s * 16807) % 2147483647;
    return this.s & 0x3FFFFFFF;
  };

  function idx(kind, i) { return kind * 100 + i; }

  function build(id, level, each) { // each(lvl, snapshot): called after every level (Kit.series)
    var rng = new Rng(id);
    var st = {};
    // --ZYz (random brute, no stored kit)
    var pool; // 4 stat draws list
    if (rng.next() % 1000 === 0) rng.next() % 2;      // field -0Dp*, unused for stats
    pool = [0, 0, 1, 1, 2, 2, 3, 3];
    for (var k = 0; k < 3; k++) pool.push(rng.next() % 4);
    var weight = {};
    var order = [];
    TABLE.forEach(function (t) { var key = idx(t[0], t[1]); weight[key] = t[2]; order.push(key); });
    function setW(kind, i, w) { weight[idx(kind, i)] = w; }
    if (rng.next() % 3 > 0) setW(BONUS_SUPER, 0, 0);
    if (rng.next() % 3 > 0) setW(BONUS_SUPER, 8, 0);
    if (rng.next() % 3 > 0) setW(BONUS_SUPER, 7, 0);
    if (rng.next() % 6 > 0) setW(BONUS_PERMANENT, 4, 0);
    WEAPON_CHANCE_OFF.forEach(function (w) { if (rng.next() % 4 > 0) setW(BONUS_WEAPONS, w, 0); });
    var n = rng.next() % 3;
    for (var j = 0; j < n; j++) setW(BONUS_WEAPONS, WEAPON_ALWAYS_POOL[rng.next() % WEAPON_ALWAYS_POOL.length], 0);

    // 7jqET (via constructor) then 9FeuX (resets again, keeps rng going)
    var mult = { str: 1, agi: 1, spd: 1, end: 1 };
    var S;
    function reset() {
      S = { str: 2, agi: 2, spd: 2, end: 2, lvl: 0, statPerks: 0,
            skills: [], pets: [], weapons: [], picked: {} };
      for (var q = 0; q < 2; q++) statDraw();
    }
    function statDraw() {
      var p = pool[rng.next() % pool.length];
      if (p === 0) S.str++; else if (p === 1) S.agi++; else if (p === 2) S.spd++; else S.end++;
    }
    function statPerk(which) {
      S[PERM_STAT[which][1]] += 3;
      mult[PERM_STAT[which][1]] *= 1.5;
      [0, 1, 2, 3].forEach(function (pi) { setW(BONUS_PERMANENT, pi, STAT_PERK_W[S.statPerks]); });
      S.statPerks++;
    }
    function apply(kind, i) {
      var key = idx(kind, i);
      if (S.picked[key]) return;
      S.picked[key] = true;
      if (kind === BONUS_PERMANENT) {
        if (i <= 3) statPerk(i);
        else if (i === 4) {
          mult.end *= 2.75; mult.str *= 0.75; mult.agi *= 0.75; mult.spd *= 0.75;
        }
        S.permanents = (S.permanents || []).concat([i]);
      } else if (kind === BONUS_SUPER) {
        S.skills.push(i);
      } else if (kind === BONUS_FOLLOWERS) {
        S.pets.push(i);
        S.end -= PET_COST[i];
        if (S.end < 0) S.end = 0;
        if (rng.next() % 1000 > 0) {
          if (i === 3) setW(BONUS_FOLLOWERS, 4, 0);
          if (i === 4) setW(BONUS_FOLLOWERS, 3, 0);
        }
      } else {
        S.weapons.push(i);
      }
    }
    function perkDraw() {
      var sum = 0, a;
      for (a = 0; a < order.length; a++) sum += weight[order[a]];
      var r = rng.next() % sum, acc = 0;
      for (a = 0; a < order.length; a++) {
        acc += weight[order[a]];
        if (acc > r) { apply(Math.floor(order[a] / 100), order[a] % 100); return; }
      }
    }

    reset();            // constructor's 7jqET
    mult = { str: 1, agi: 1, spd: 1, end: 1 };
    reset();            // 9FeuX's 7jqET
    function fin(v, m) { var x = v * m; return x < 0 ? Math.ceil(x) : Math.floor(x); }
    function snap(lv) {
      var out = {
        str: fin(S.str, mult.str), agi: fin(S.agi, mult.agi), spd: fin(S.spd, mult.spd), end: fin(S.end, mult.end)
      };
      var h = 50 + (out.end + lv * 0.25) * 6;     // client: }o;-a
      out.hp = h < 0 ? Math.ceil(h) : Math.floor(h);
      return out;
    }
    if (each) each(S.lvl, snap(S.lvl), S);
    while (S.lvl < level) {
      S.lvl++;
      statDraw();
      if (S.lvl < 80 || rng.next() % S.lvl < 80) perkDraw();
      if (each) each(S.lvl, snap(S.lvl), S);
    }
    return { out: snap(level), S: S };
  }

  function bar(v) { return Math.max(0, Math.min(10, v)); }

  function stats(id, level) {
    id = Math.trunc(Number(id)); level = Math.trunc(Number(level));
    var b = build(id, level);
    return shape(b.out, b.S);
  }
  // Kit.series(id, max)[L] === Kit.stats(id, L) for every L in 0..max, in one pass (the future page goes up to level 1000)
  function series(id, max) {
    var all = [];
    build(Math.trunc(Number(id)), Math.trunc(Number(max)), function (lv, o, S) { all[lv] = shape(o, S); });
    return all;
  }
  function shape(o, S) {
    var weapons = S.weapons.map(function (w) { return WEAPON_NAMES[w] || ('weapon#' + w); });
    return {
      hp: o.hp, str: o.str, agi: o.agi, spd: o.spd, end: o.end,
      strBar: bar(o.str), agiBar: bar(o.agi), spdBar: bar(o.spd),
      weapons: weapons, weaponIds: S.weapons.slice(),
      skills: S.skills.map(function (s) { return 'super#' + s; }), skillIds: S.skills.slice(),
      pets: S.pets.slice(), perks: (S.permanents || []).slice()
    };
  }

  root.Kit = { stats: stats, series: series, WEAPON_NAMES: WEAPON_NAMES, PERM_NAMES: PERM_NAMES };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.Kit;
})(typeof window !== 'undefined' ? window : globalThis);
