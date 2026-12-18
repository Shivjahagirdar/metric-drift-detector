/* metric-drift-detector browser engine: a line-for-line port of scripts/drift.py.
   tests/test_demo_parity.py runs this file in Node and checks it returns the same JSON. */
(function (root) {
  "use strict";
  var AGG = "\\b(count|sum|avg|min|max|approx_count_distinct)\\s*\\(";
  var CLAUSE_END = "\\b(group\\s+by|order\\s+by|having|limit|qualify|window|union|intersect|except)\\b";

  function stripComments(sql) {
    sql = sql.replace(/\/\*[\s\S]*?\*\//g, function (m) { return "\n".repeat((m.match(/\n/g) || []).length); });
    return sql.replace(/--[^\n]*/g, "");
  }
  function stripJinja(sql) {
    sql = sql.replace(/\{\{\s*(?:ref|source)\(\s*(?:'[^']*'\s*,\s*)?'([^']+)'\s*\)\s*\}\}/g, "$1");
    sql = sql.replace(/\{%[\s\S]*?%\}/g, " ");
    return sql.replace(/\{\{[\s\S]*?\}\}/g, "jinja_expr");
  }
  function pyStrip(s) { return s.replace(/^\s+|\s+$/g, ""); }
  function norm(s) {
    s = pyStrip(s).toLowerCase().replace(/\s+/g, " ");
    s = s.replace(/\s*([(),=<>!+\-*/])\s*/g, "$1");
    return s.replace(/["`\[\]]/g, "");
  }
  function normName(s) { return s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, ""); }
  function matchAt(re, s, i) { re.lastIndex = i; var m = re.exec(s); return m ? m : null; }

  function splitTop(s, sep) {
    var parts = [], depth = 0, start = 0, i = 0, q = null, pat = new RegExp(sep, "iy");
    while (i < s.length) {
      var c = s[i];
      if (q) { if (c === q) q = null; }
      else if (c === "'" || c === '"') q = c;
      else if (c === "(") depth++;
      else if (c === ")") depth--;
      else if (depth === 0) {
        var m = matchAt(pat, s, i);
        if (m && i + m[0].length > i) { parts.push(s.slice(start, i)); start = i = i + m[0].length; continue; }
      }
      i++;
    }
    parts.push(s.slice(start));
    return parts.map(pyStrip).filter(function (p) { return p; });
  }
  function isWord(c) { return /[A-Za-z0-9_]/.test(c) || (c > "\x7f" && /[\p{L}\p{N}]/u.test(c)); }
  function findTop(s, word, start) {
    var depth = 0, q = null, pat = new RegExp(word, "iy");
    for (var i = start || 0; i < s.length; i++) {
      var c = s[i];
      if (q) { if (c === q) q = null; continue; }
      if (c === "'" || c === '"') q = c;
      else if (c === "(") depth++;
      else if (c === ")") depth--;
      else if (depth === 0 && matchAt(pat, s, i) && (i === 0 || !isWord(s[i - 1]))) return i;
    }
    return -1;
  }
  function selectBlocks(stmt) {
    var out = [], re = /\bselect\b/gi, m;
    while ((m = re.exec(stmt))) {
      var body = stmt.slice(m.index + m[0].length), depth = 0, end = body.length;
      for (var i = 0; i < body.length; i++) {
        var c = body[i];
        if (c === "(") depth++;
        else if (c === ")") { if (depth === 0) { end = i; break; } depth--; }
      }
      body = body.slice(0, end);
      var f = findTop(body, "from\\b");
      if (f < 0) continue;
      out.push([body.slice(0, f), body.slice(f + 4), m.index]);
    }
    return out;
  }
  function parseFrom(rest) {
    var tbl = /^\s*([A-Za-z_][\w.]*)/.exec(rest);
    var table = tbl ? tbl[1].split(".").pop().toLowerCase() : "?";
    var w = findTop(rest, "where\\b"), filters = [];
    if (w >= 0) {
      var tail = rest.slice(w + 5), e = findTop(tail, CLAUSE_END);
      filters = splitTop(e >= 0 ? tail.slice(0, e) : tail, "\\band\\b").map(norm);
    }
    return [table, filters];
  }
  function parseItem(item) {
    var m = /^([\s\S]*?)\s+(?:as\s+)?([A-Za-z_]\w*|"[^"]+")\s*$/i.exec(pyStrip(item));
    if (!m) return null;
    var expr = pyStrip(m[1]), alias = m[2].replace(/^"+|"+$/g, "");
    var a = new RegExp(AGG, "i").exec(expr);
    if (!a || alias.toLowerCase() === "end" || alias.toLowerCase() === "over") return null;
    var agg = a[1].toLowerCase(), innerStart = a.index + a[0].length, depth = 1, j = innerStart;
    while (j < expr.length && depth) { depth += expr[j] === "(" ? 1 : expr[j] === ")" ? -1 : 0; j++; }
    var inner = expr.slice(innerStart, j - 1);
    var distinct = /^\s*distinct\b/i.test(inner) || agg === "approx_count_distinct";
    inner = inner.replace(/^\s*distinct\s+/i, "");
    var inline = [];
    var cw = /^\s*case\s+when\s+([\s\S]*?)\s+then\s+([\s\S]*?)\s+(?:else\s+[\s\S]*?\s+)?end\s*$/i.exec(inner);
    if (cw) { inline = splitTop(cw[1], "\\band\\b").map(norm); inner = cw[2]; }
    var fw = /filter\s*\(\s*where\s+([\s\S]*)\)\s*$/i.exec(expr.slice(j));
    if (fw) inline = inline.concat(splitTop(fw[1], "\\band\\b").map(norm));
    return [alias, agg, distinct, norm(inner) || "*", inline];
  }
  function uniqSorted(a) { return Array.from(new Set(a)).sort(); }
  function extract(path, text) {
    var sql = stripJinja(stripComments(text)), out = [];
    selectBlocks(sql).forEach(function (b) {
      var tf = parseFrom(b[1]);
      splitTop(b[0], ",").forEach(function (item) {
        var p = parseItem(item);
        if (!p) return;
        out.push({ metric: normName(p[0]), alias: p[0], file: path,
          line: (sql.slice(0, b[2]).match(/\n/g) || []).length + 1, agg: p[1], distinct: p[2], expr: p[3],
          table: tf[0], filters: uniqSorted(tf[1].concat(p[4])), raw: pyStrip(item).replace(/\s+/g, " ").slice(0, 200) });
      });
    });
    return out;
  }
  /* order files the way os.walk + sorted() visits them: files of a folder before its subfolders */
  function walkCmp(a, b) {
    var pa = a.split("/"), pb = b.split("/"), n = Math.min(pa.length, pb.length);
    for (var i = 0; i < n; i++) {
      if (pa[i] === pb[i]) continue;
      var fa = i === pa.length - 1, fb = i === pb.length - 1;
      if (fa !== fb) return fa ? -1 : 1;
      return pa[i] < pb[i] ? -1 : 1;
    }
    return pa.length - pb.length;
  }
  function scan(files) {
    var defs = [];
    Object.keys(files).filter(function (p) { return /\.sql$/i.test(p); }).sort(walkCmp)
      .forEach(function (p) { defs = defs.concat(extract(p, files[p])); });
    return defs;
  }
  function sig(d) { return JSON.stringify([d.agg, d.distinct, d.expr, d.table, d.filters.slice().sort()]); }
  function py(b) { return b ? "True" : "False"; }
  function diffPair(a, b) {
    var r = [];
    if (a.agg !== b.agg) r.push("aggregation: " + a.agg.toUpperCase() + " vs " + b.agg.toUpperCase());
    if (a.distinct !== b.distinct) r.push("distinct: " + py(a.distinct) + " vs " + py(b.distinct));
    if (a.expr !== b.expr) r.push("measured expression: `" + a.expr + "` vs `" + b.expr + "`");
    if (a.table !== b.table) r.push("source table: `" + a.table + "` vs `" + b.table + "`");
    uniqSorted(a.filters).filter(function (f) { return b.filters.indexOf(f) < 0; })
      .forEach(function (f) { r.push("filter only in " + a.file + ": `" + f + "`"); });
    uniqSorted(b.filters).filter(function (f) { return a.filters.indexOf(f) < 0; })
      .forEach(function (f) { r.push("filter only in " + b.file + ": `" + f + "`"); });
    return r;
  }
  function analyze(defs, aliases, only) {
    var amap = {}, groups = {}, order = [];
    Object.keys(aliases || {}).forEach(function (canon) {
      aliases[canon].concat([canon]).forEach(function (n) { amap[normName(n)] = normName(canon); });
    });
    defs.forEach(function (d) {
      if (Object.prototype.hasOwnProperty.call(amap, d.metric)) d.metric = amap[d.metric];
      if (!groups[d.metric]) { groups[d.metric] = []; order.push(d.metric); }
      groups[d.metric].push(d);
    });
    if (only && only.length) {
      var wanted = only.map(function (m) { var k = normName(m); return amap[k] || k; });
      order = order.filter(function (k) { return wanted.indexOf(k) >= 0; });
    }
    var report = [];
    order.slice().sort().forEach(function (metric) {
      var variants = {}, vo = [];
      groups[metric].forEach(function (d) { var s = sig(d); if (!variants[s]) { variants[s] = []; vo.push(s); } variants[s].push(d); });
      if (vo.length < 2) return;
      var vs = vo.map(function (s) { return variants[s]; }), base = vs[0][0];
      report.push({ metric: metric, variant_count: vs.length,
        variants: vs.map(function (v) { return v.map(function (d) { return Object.assign({}, d); }); }),
        differences: vs.slice(1).map(function (v) {
          return { against: v[0].file + ":" + v[0].line, base: base.file + ":" + base.line, reasons: diffPair(base, v[0]) };
        }) });
    });
    var consistent = order.filter(function (k) {
      return groups[k].length > 1 && new Set(groups[k].map(sig)).size === 1;
    }).sort();
    return { drift: report, consistent: consistent, definitions_scanned: defs.length, metric_names: order.length };
  }
  function parseAliases(text) {
    var out = {};
    (text || "").split(/[\n;]+/).map(pyStrip).filter(Boolean).forEach(function (v) {
      var i = v.indexOf("=");
      if (i < 0) throw new Error("alias expects canon=a,b (got " + v + ")");
      out[pyStrip(v.slice(0, i))] = v.slice(i + 1).split(",").map(pyStrip).filter(Boolean);
    });
    return out;
  }
  function toMarkdown(res) {
    var L = ["# Metric Drift Report", "", "Scanned **" + res.definitions_scanned + "** aggregate definitions across **" +
      res.metric_names + "** metric names.", "", "- Drifting metrics: **" + res.drift.length + "**",
      "- Consistent metrics defined in more than one place: **" + res.consistent.length + "**", ""];
    res.drift.forEach(function (r) {
      L.push("## ⚠️ `" + r.metric + "` has " + r.variant_count + " different definitions", "");
      r.variants.forEach(function (v, i) {
        L.push("**Variant " + (i + 1) + "** (" + v.map(function (d) { return d.file + ":" + d.line; }).join(", ") + "): `" + v[0].raw + "`");
      });
      L.push("");
      r.differences.forEach(function (d) {
        L.push("Differences, " + d.base + " vs " + d.against + ":");
        d.reasons.forEach(function (x) { L.push("- " + x); });
        L.push("");
      });
    });
    if (res.consistent.length) L.push("## ✅ Consistent", "", res.consistent.map(function (c) { return "`" + c + "`"; }).join(", "), "");
    if (!res.drift.length) L.push("No drift found.", "");
    return L.join("\n");
  }
  var api = { scan: scan, analyze: analyze, parseItem: parseItem, parseAliases: parseAliases, toMarkdown: toMarkdown,
    run: function (files, aliases, only) { return analyze(scan(files), aliases, only); } };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.DriftEngine = api;
})(this);
