#!/usr/bin/env node
'use strict';

// Analiza todos los alumnos del estado: nivel actual, W/L, si la llave sirve
// (mine), si ya tiene contraseña (protected) y, sobre todo, sus stats al
// nivel 1000 con el Kit oficial del juego (Kit.stats(id, 1000)).
//
// Uso: node scripts/analizar.js .trabajo/union.json --out analisis.csv --top 30

const fs = require('fs');
const path = require('path');
const Kit = require(path.join(__dirname, 'kit.js'));

const API = 'https://es.elbruto.my/api/';
const UA = 'Mozilla/5.0 (compatible; ElBrutoAnalisis/1.0)';
const CONCURRENCIA = Math.max(1, Number(process.env.CONCURRENCIA || 40));
const TIMEOUT_MS = 30000;

function arg(nombre, defecto) {
  const i = process.argv.indexOf(nombre);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : defecto;
}
const unionPath = process.argv[2] || '.trabajo/union.json';
const outPath = arg('--out', 'analisis.csv');
const topN = Math.max(1, Number(arg('--top', '30')));

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function getBrute(nombre, token) {
  const url = API + 'brute/' + encodeURIComponent(nombre);
  for (let intento = 0; intento < 5; intento++) {
    const headers = { 'User-Agent': UA, Accept: 'application/json' };
    if (token) headers['X-Token'] = token;
    let res;
    try {
      res = await fetch(url, { headers, signal: AbortSignal.timeout(TIMEOUT_MS) });
    } catch (e) {
      if (intento === 4) throw e;
      await sleep(500 * (intento + 1));
      continue;
    }
    if (res.ok) {
      const j = await res.json();
      return j.brute;
    }
    if (res.status === 404) return null;
    if (res.status === 429 || res.status >= 500) {
      await sleep(1000 * Math.pow(2, intento));
      continue;
    }
    throw new Error('HTTP ' + res.status + ' en ' + nombre);
  }
  throw new Error('sin respuesta para ' + nombre);
}

async function pool(items, limite, fn) {
  const out = new Array(items.length);
  let idx = 0;
  async function worker() {
    while (true) {
      const i = idx++;
      if (i >= items.length) return;
      try {
        out[i] = await fn(items[i], i);
      } catch (e) {
        out[i] = { __error: String(e && e.message ? e.message : e) };
      }
    }
  }
  await Promise.all(Array.from({ length: Math.min(limite, items.length) }, worker));
  return out;
}

function score(s) {
  return (s.str + s.agi + s.spd + s.end) + s.hp / 10
    + s.skills.length * 50 + s.pets.length * 20 + s.weapons.length * 5;
}

function mdTable(rows, n) {
  const cab = '| # | Bruto | Niv | W/L | Protegido | Llave | HP1000 | STR | AGI | SPD | END | SKL | PET | WPN | Score |\n';
  const sep = '|---:|---|---:|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|\n';
  const body = rows.slice(0, n).map((r, i) => {
    return '| ' + (i + 1) + ' | `' + r.name + '` | ' + r.level + ' | ' + r.wins + '/' + r.losses +
      ' | ' + (r.protected ? 'sí' : 'no') + ' | ' + (r.mine ? 'sí' : 'NO') +
      ' | ' + r.hp + ' | ' + r.str + ' | ' + r.agi + ' | ' + r.spd + ' | ' + r.end +
      ' | ' + r.skills + ' | ' + r.pets + ' | ' + r.weapons + ' | ' + Math.round(r.score) + ' |';
  }).join('\n') + '\n';
  return cab + sep + body;
}

(async () => {
  const datos = JSON.parse(fs.readFileSync(unionPath, 'utf8'));
  const alumnos = datos.alumnos || [];
  const maestro = datos.maestro || '';
  console.log('Analizando ' + alumnos.length + ' alumnos de ' + maestro + ' ...');

  const t0 = Date.now();
  let hechos = 0;
  const rows = await pool(alumnos, CONCURRENCIA, async (a) => {
    const b = await getBrute(a.nombre, a.token);
    hechos++;
    if (hechos % 500 === 0) {
      const seg = ((Date.now() - t0) / 1000).toFixed(0);
      console.log('  ' + hechos + '/' + alumnos.length + ' (' + seg + 's)');
    }
    if (!b) return { __error: 'no existe: ' + a.nombre };
    const f = Kit.stats(b.id, 1000);
    const combates = (b.wins || 0) + (b.losses || 0);
    return {
      name: b.name,
      level: b.level,
      xp: b.xp,
      xpNeeded: b.xpNeeded,
      wins: b.wins,
      losses: b.losses,
      winrate: combates ? +(b.wins / combates).toFixed(3) : '',
      protected: !!b.protected,
      mine: !!b.mine,
      tier: b.tier,
      created: b.created,
      hp: f.hp,
      str: f.str,
      agi: f.agi,
      spd: f.spd,
      end: f.end,
      skills: f.skills.length,
      pets: f.pets.length,
      weapons: f.weapons.length,
      skillIds: f.skillIds.join('|'),
      petIds: f.pets.join('|'),
      weaponIds: f.weaponIds.join('|'),
      id: b.id,
      score: score(f),
    };
  });

  const ok = rows.filter((r) => r && !r.__error);
  const errores = rows.filter((r) => r && r.__error);
  ok.sort((a, b) => b.score - a.score);

  const conLlave = ok.filter((r) => r.mine);
  const sinLlave = ok.length - conLlave.length;
  const puedeCrear = conLlave.filter((r) => !r.protected);
  const puedeCambiar = conLlave.filter((r) => r.protected);

  const cols = ['name', 'level', 'xp', 'xpNeeded', 'wins', 'losses', 'winrate',
    'protected', 'mine', 'tier', 'created', 'hp', 'str', 'agi', 'spd', 'end',
    'skills', 'pets', 'weapons', 'skillIds', 'petIds', 'weaponIds', 'score', 'id'];
  const esc = (v) => JSON.stringify(v === undefined || v === null ? '' : v);
  const csv = [cols.join(',')].concat(ok.map((r) => cols.map((c) => esc(r[c])).join(','))).join('\n');
  fs.writeFileSync(outPath, csv + '\n');

  console.log('\nResumen: ' + ok.length + ' con datos, ' + errores.length + ' errores.');
  console.log('  Con llave válida (mine): ' + conLlave.length);
  console.log('  Sin llave: ' + sinLlave);
  console.log('  Pueden CREAR contraseña (mine y no protected): ' + puedeCrear.length);
  console.log('  Ya protegidos y con llave (pueden cambiarla): ' + puedeCambiar.length);
  console.log('  CSV: ' + outPath);

  console.log('\nTOP ' + topN + ' por futuro a nivel 1000 (todos):');
  console.log(mdTable(ok, topN));
  console.log('\nTOP ' + Math.min(15, puedeCrear.length) + ' que pueden crear contraseña:');
  console.log(mdTable(puedeCrear, 15));

  if (process.env.GITHUB_STEP_SUMMARY) {
    let s = '## Análisis El Bruto: ' + maestro + '\n\n';
    s += '- Alumnos analizados: **' + ok.length + '**\n';
    s += '- Con llave válida (`mine`): **' + conLlave.length + '**\n';
    s += '- Pueden crear contraseña (`mine` y `protected=false`): **' + puedeCrear.length + '**\n';
    s += '- Ya protegidos y con llave (pueden cambiarla): **' + puedeCambiar.length + '**\n';
    s += '- Errores: **' + errores.length + '**\n\n';
    s += '### Top por futuro a nivel 1000\n\n' + mdTable(ok, topN);
    s += '\n### Top que pueden crear contraseña\n\n' + mdTable(puedeCrear, 15);
    fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, s);
  }
})().catch((e) => {
  console.error('ERROR:', e && e.stack ? e.stack : e);
  process.exit(1);
});
