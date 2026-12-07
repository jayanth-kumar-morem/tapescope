"""Build the static TapeScope site (site/) from data/analysis.json. Plain HTML/CSS/JS, no build tools."""
import html
import json
import os
import shutil
import time
from collections import defaultdict

from .snapshot import DATA, load

ROOT = os.path.dirname(DATA)
SITE = os.path.join(ROOT, "site")
FACTORY = "0x1f09DAeFA827f02CBb40967cc91b259763760761"
MULTICALL3 = "0xcA11bde05977b3631167028862bE2a173976CA11"
EXPLORER = "https://www.okx.com/web3/explorer/xlayer/address/"
TOP_N = 40

FLAG_TEXT = {
    "commonPrimitive": "Common primitive: fewer than 8 gates. Many people build this independently, so matching circuits say nothing about reuse.",
    "unusedInputs": "Some inputs are never read by any gate. The circuit ignores them.",
    "constantOutput": "Outputs never change, whatever the inputs.",
    "deepRefChain": "Deep REF chain (4+ levels): evaluation cost and call depth grow with each level.",
    "gateCountMismatch": "circuitInfo gate count does not match the decoded netlist.",
    "decodeError": "Netlist could not be decoded per TAP-02.",
    "earliestInstance": "Earliest on-chain instance found in its family (by creation block).",
}


def short(a):
    return a[:6] + "…" + a[-4:]


def fmt_time(ts):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts))


CSS = """
:root{--fg:#16181d;--mut:#5d6470;--bd:#e3e6ea;--acc:#1f5eff;--bg:#fafbfc;--ok:#137a3a;--warn:#9a5b00}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;color:var(--fg);background:var(--bg)}
main{max-width:1060px;margin:0 auto;padding:28px 20px 60px}h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:34px 0 10px}
.sub{color:var(--mut);margin:0 0 20px}a{color:var(--acc);text-decoration:none}a:hover{text-decoration:underline}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.stat{background:#fff;border:1px solid var(--bd);border-radius:8px;padding:12px 14px}.stat b{display:block;font-size:22px}.stat span{color:var(--mut);font-size:13px}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--bd);border-radius:8px;overflow:hidden;font-size:14px}
th,td{padding:8px 10px;border-bottom:1px solid var(--bd);text-align:left;vertical-align:top}th{background:#f3f5f8;font-weight:600;font-size:13px;color:var(--mut)}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}code,.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:13px}
.search{display:flex;gap:8px;margin:8px 0}.search input{flex:1;padding:10px 12px;border:1px solid var(--bd);border-radius:6px;font-size:15px}
.search button{padding:10px 16px;border:0;border-radius:6px;background:var(--acc);color:#fff;font-size:15px;cursor:pointer}
.card{background:#fff;border:1px solid var(--bd);border-radius:8px;padding:16px 18px;margin:12px 0}.card h3{margin:0 0 8px;font-size:15px}
.pill{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;background:#eef2ff;color:#2a3f9d;margin-right:4px}
.ok{color:var(--ok)}.warn{color:var(--warn)}.mut{color:var(--mut)}footer{margin-top:40px;color:var(--mut);font-size:13px;border-top:1px solid var(--bd);padding-top:14px}
ul{margin:6px 0;padding-left:20px}#results a{margin-right:8px}
"""


def footer(block, ts):
    return (f'<footer>Data: X Layer mainnet (chain 196) <code>eth_call</code> at block '
            f'<a href="https://www.okx.com/web3/explorer/xlayer/block/{block}">{block}</a> ({fmt_time(ts)}), batched through '
            f'Multicall3 <a href="{EXPLORER}{MULTICALL3}"><code>{MULTICALL3}</code></a>. TapeOut processor factory '
            f'<a href="{EXPLORER}{FACTORY}"><code>{FACTORY}</code></a>. Netlists decoded per TAP-02. '
            f'Matching circuits show shared structure or behaviour only. They do not show who designed a circuit. '
            f'Built for X Layer TapeOut Accelerate. <a href="https://github.com/jayanth-kumar-morem/tapescope">Source</a> (MIT).</footer>')


def main():
    t0 = time.time()
    with open(os.path.join(DATA, "analysis.json")) as f:
        a = json.load(f)
    with open(os.path.join(DATA, "summary.json")) as f:
        s = json.load(f)
    conf = {}
    with open(os.path.join(DATA, "conformance.json")) as f:
        cj = json.load(f)
    for r in cj["results"]:
        conf[f"{r['processor']}:{r['id']}"] = r
    snap = load()
    pindex = {p["address"]: p["index"] for p in snap["processors"]}
    C, fams = a["circuits"], {f["familyId"]: f for f in a["families"]}
    block, bts = a["block"], a["blockTimestamp"]
    dependents = defaultdict(list)
    for k, r in C.items():
        for t in sorted(set(r["refs"])):
            dependents[t].append(k)

    if os.path.exists(SITE):
        shutil.rmtree(SITE)
    os.makedirs(os.path.join(SITE, "cards"))
    os.makedirs(os.path.join(SITE, "data"))

    def ref_obj(k):
        cpu, i = k.split(":")
        return {"processor": cpu, "id": int(i), "card": f"cards/{cpu}/{i}.json"}

    n_files = 0
    for k, r in C.items():
        cpu, cid = r["processor"], r["id"]
        fam = fams.get(r["familyId"]) if r["familyId"] else None
        famcard = None
        if fam:
            e = fam.get("earliest")
            famcard = {"familyId": fam["familyId"], "size": fam["size"], "match": "same truth table" if fam["kind"] == "truthTable" else "byte-identical netlist",
                       "kind": fam["kind"], "processors": fam["processors"], "owners": fam["owners"], "primitive": fam["primitive"],
                       "gateCountRange": [fam["gateCountMin"], fam["gateCountMax"]],
                       "earliestOnChainInstance": ({**ref_obj(e["circuit"]), "block": e["block"], "time": e["time"],
                                                    "label": e["label"]} if e else None),
                       "thisIsEarliest": bool(r["earliestInFamily"])}
        cv = conf.get(k)
        card = {
            "schema": "tapescope.card/1", "chainId": 196, "snapshotBlock": block, "snapshotTime": fmt_time(bts),
            "processor": cpu, "processorIndex": pindex.get(cpu), "id": cid, "owner": r["owner"],
            "nIn": r["nIn"], "nOut": r["nOut"], "nState": r["nState"], "gateCount": r["gateCount"],
            "netlistBytes": r["netlistBytes"], "elements": r["counts"], "combinational": r["nState"] == 0,
            "fingerprint": r["fingerprint"], "family": famcard, "creationBlock": r["creationBlock"],
            "dependencies": [ref_obj(t) for t in sorted(set(r["refs"]))],
            "dependents": [ref_obj(t) for t in dependents.get(k, [])[:50]], "dependentsCount": r["usedBy"],
            "refDepth": r["depth"], "unusedInputs": r.get("unusedInputs"),
            "flags": [{"flag": fl, "text": FLAG_TEXT.get(fl, fl)} for fl in r["flags"]],
            "onchainBehaviourCheck": ({"checked": True, "pass": cv["pass"], "vectors": len(cv["vectors"]),
                                       "method": "local TAP-02 evaluator vs eval(id,inputs) at snapshot block"} if cv
                                      else {"checked": False}),
            "explorer": {"processor": EXPLORER + cpu, "owner": EXPLORER + r["owner"] if r["owner"] else None},
        }
        d = os.path.join(SITE, "cards", cpu)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"{cid}.json"), "w") as f:
            json.dump(card, f, separators=(",", ":"))
        n_files += 1

    procs = [{"index": p["index"], "address": p["address"], "circuits": len(p["circuits"])} for p in snap["processors"]]
    with open(os.path.join(SITE, "processors.json"), "w") as f:
        json.dump(procs, f, separators=(",", ":"))
    with open(os.path.join(SITE, "data", "families.json"), "w") as f:
        json.dump({"block": block, "families": a["families"]}, f, separators=(",", ":"))
    for name in ("summary.json", "conformance.json"):
        shutil.copy(os.path.join(DATA, name), os.path.join(SITE, "data", name))

    # index.html
    top = [f for f in a["families"] if not f["primitive"]][:TOP_N]
    rows = []
    for n, f in enumerate(top, 1):
        e = f.get("earliest")
        link = e["circuit"] if e else f["members"][0]
        cpu, i = link.split(":")
        match = "same behaviour" if f["kind"] == "truthTable" else "identical bytes"
        gates = f"{f['gateCountMin']}" if f["gateCountMin"] == f["gateCountMax"] else f"{f['gateCountMin']}–{f['gateCountMax']}"
        rows.append(f"<tr><td class=n>{n}</td><td><code>{f['familyId']}</code></td><td class=n>{f['size']:,}</td>"
                    f"<td>{match}</td><td class=n>{f['nIn']}→{f['nOut']}</td><td class=n>{gates}</td><td class=n>{f['processors']}</td><td class=n>{f['owners']}</td>"
                    + (f"<td><a href='c.html?cpu={cpu}&id={i}'>block {e['block']:,}</a><br><span class=mut>{e['time'][:10]}</span></td>" if e else "<td>–</td>")
                    + "</tr>")
    used = sorted(C.values(), key=lambda r: -r["usedBy"])
    used = [r for r in used if r["usedBy"] > 0][:15]
    urows = "".join(f"<tr><td><a href='c.html?cpu={r['processor']}&id={r['id']}'><code>{short(r['processor'])}</code> #{r['id']}</a></td>"
                    f"<td class=n>{r['usedBy']}</td><td class=n>{r['nIn']}→{r['nOut']}</td><td class=n>{r['gateCount']:,}</td>"
                    f"<td class=n>{r['familySize'] if r['familyId'] else 1}</td></tr>" for r in used)
    cf = s["conformance"]
    prim = sum(1 for f in a["families"] if f["primitive"])
    stats = [(f"{block:,}", "snapshot block"), (f"{s['processors']}", f"processors ({s['processorsWithCircuits']} with circuits)"),
             (f"{s['circuits']:,}", f"circuits from {s['owners']:,} owners"), (f"{s['families']}", f"clone families ({s['nonPrimitiveFamilies']} non-trivial)"),
             (f"{s['shareInFamilies']*100:.1f}%", "of circuits belong to a family"), (f"{s['refEdges']}", f"REF links, max depth {s['maxRefDepth']}"),
             (f"{cf['passed']}/{cf['circuits']}", f"sampled circuits match on-chain eval ({cf['vectors']} vectors)")]
    stat_html = "".join(f"<div class=stat><b>{v}</b><span>{l}</span></div>" for v, l in stats)
    index = f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>TapeScope - due diligence for TapeOut circuits on X Layer</title><link rel=stylesheet href=style.css></head><body><main>
<h1>TapeScope</h1>
<p class=sub><b>Due diligence for TapeOut circuits on X Layer.</b> Before you buy, rent or call a circuit, see what it does, whether many other circuits match it, the earliest on-chain instance of that design, what it depends on, and whether its on-chain behaviour matches the published netlist.</p>
<div class=stats>{stat_html}</div>
<h2>Look up a circuit</h2>
<div class=search><input id=q placeholder="processor address, processor index, plus #id, e.g. 0x87bf…f9a6 #73 or 12 #5"><button onclick=go()>Look up</button></div>
<div id=results class=mut>Each card is also plain JSON for agents: <code>cards/&lt;processor&gt;/&lt;id&gt;.json</code></div>
<h2>Largest clone families</h2>
<p class=mut>A family is a group of circuits that are byte-identical, or that compute exactly the same function (truth table over every input, for circuits with up to 12 inputs). {prim} families of tiny primitives (under 8 gates) are left out, because people build those independently all the time. The "earliest on-chain instance" is the member with the lowest creation block, found by bisecting each processor's <code>nextId()</code> over historical blocks. It records when the design first appeared on chain. It does not show who designed it.</p>
<table><tr><th class=n>#</th><th>Family</th><th class=n>Members</th><th>Match</th><th class=n>In→Out</th><th class=n>Gates</th><th class=n>Processors</th><th class=n>Owners</th><th>Earliest on-chain instance</th></tr>
{''.join(rows)}</table>
<h2>Most built-upon circuits</h2>
<p class=mut>Circuits that other circuits include as a sub-circuit through TAP-02 REF records. A change or a bug here reaches every circuit that uses it.</p>
<table><tr><th>Circuit</th><th class=n>Used by</th><th class=n>In→Out</th><th class=n>Gates</th><th class=n>Family size</th></tr>{urows}</table>
<p class=mut>Raw data: <a href=data/summary.json>summary.json</a> · <a href=data/families.json>families.json</a> · <a href=data/conformance.json>conformance.json</a> · <a href=processors.json>processors.json</a></p>
{footer(block, bts)}
</main><script src=app.js></script></body></html>"""
    with open(os.path.join(SITE, "index.html"), "w") as f:
        f.write(index)

    card_page = f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Circuit card - TapeScope</title><link rel=stylesheet href=style.css></head><body><main>
<p><a href=index.html>← TapeScope</a></p><div id=card class=mut>Loading…</div>
{footer(block, bts)}
</main><script src=app.js></script><script>renderCard()</script></body></html>"""
    with open(os.path.join(SITE, "c.html"), "w") as f:
        f.write(card_page)
    with open(os.path.join(SITE, "style.css"), "w") as f:
        f.write(CSS)
    with open(os.path.join(SITE, "app.js"), "w") as f:
        f.write(APP_JS.replace("__EXPLORER__", EXPLORER))
    open(os.path.join(SITE, ".nojekyll"), "w").close()
    total = sum(os.path.getsize(os.path.join(dp, fn)) for dp, _, fns in os.walk(SITE) for fn in fns)
    nf = sum(len(fns) for _, _, fns in os.walk(SITE))
    print(f"site built: {nf} files, {total / 1e6:.1f} MB, {n_files} cards ({time.time() - t0:.1f}s)")


APP_JS = r"""
const EXP = "__EXPLORER__";
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const short = a => a ? a.slice(0, 6) + "…" + a.slice(-4) : "–";
const addr = a => a ? `<a class=mono href="${EXP}${a}" title="${a}">${short(a)}</a>` : "–";
const link = (cpu, id) => `<a href="c.html?cpu=${cpu}&id=${id}"><span class=mono>${short(cpu)}</span> #${id}</a>`;
let PROCS = null;
async function procs() { if (!PROCS) PROCS = await (await fetch("processors.json")).json(); return PROCS; }

async function go() {
  const out = document.getElementById("results");
  const q = document.getElementById("q").value.trim().toLowerCase();
  const m = q.match(/^(0x[0-9a-f]{40}|\d+)?\s*(?:#\s*(\d+))?$/);
  if (!q || !m || (!m[1] && !m[2])) { out.innerHTML = "Enter a processor address or index, optionally followed by #id."; return; }
  const ps = await procs();
  let p = null;
  if (m[1]) p = m[1].startsWith("0x") ? ps.find(x => x.address === m[1]) : ps.find(x => x.index === +m[1]);
  if (m[1] && !p) { out.innerHTML = "No such processor in the snapshot."; return; }
  if (p && m[2]) { location.href = `c.html?cpu=${p.address}&id=${+m[2]}`; return; }
  if (p) {
    const n = Math.min(p.circuits, 300);
    out.innerHTML = `Processor #${p.index} ${addr(p.address)} has ${p.circuits.toLocaleString()} circuits` +
      (p.circuits ? `. ${p.circuits > n ? "First " + n + ": " : ""}<br>` + Array.from({length: n}, (_, i) => `<a href="c.html?cpu=${p.address}&id=${i + 1}">#${i + 1}</a>`).join(" ") : ".");
    return;
  }
  const id = +m[2];
  const hits = ps.filter(x => x.circuits >= id);
  out.innerHTML = `Circuit #${id} exists on ${hits.length} processors. Add the processor to narrow it down:<br>` +
    hits.slice(0, 60).map(x => link(x.address, id)).join(" ") + (hits.length > 60 ? " …" : "");
}
document.addEventListener("keydown", e => { if (e.key === "Enter" && document.activeElement && document.activeElement.id === "q") go(); });

async function renderCard() {
  const el = document.getElementById("card");
  const qs = new URLSearchParams(location.search);
  const cpu = (qs.get("cpu") || "").toLowerCase(), id = parseInt(qs.get("id"), 10);
  if (!/^0x[0-9a-f]{40}$/.test(cpu) || !(id > 0)) { el.textContent = "Missing or invalid ?cpu=&id="; return; }
  let c;
  try { const r = await fetch(`cards/${cpu}/${id}.json`); if (!r.ok) throw 0; c = await r.json(); }
  catch (e) { el.textContent = `No circuit #${id} on processor ${cpu} in this snapshot.`; return; }
  document.title = `#${c.id} on ${short(c.processor)} - TapeScope`;
  const e = c.elements || {};
  const kind = c.combinational ? "combinational (no stored state)" : `sequential (${c.nState} state bits)`;
  let fam;
  if (!c.family) fam = `<p><b>Unique.</b> No other circuit in the snapshot has the same ${c.fingerprint.startsWith("tt:") ? "truth table" : "netlist bytes"}.</p>`;
  else {
    const f = c.family, o = f.earliestOnChainInstance;
    fam = `<p>${f.primitive ? "<span class=pill>common primitive</span> " : ""}<b>${f.match === "byte-identical netlist" ? "Structurally identical" : "Functionally identical"} to ${(f.size - 1).toLocaleString()} other circuit${f.size > 2 ? "s" : ""}</b>
      (family <code>${f.familyId}</code>, ${f.match}), spread over ${f.processors} processor${f.processors > 1 ? "s" : ""} and ${f.owners} owner${f.owners > 1 ? "s" : ""}. Gate counts in the family: ${f.gateCountRange[0].toLocaleString()}${f.gateCountRange[1] !== f.gateCountRange[0] ? "–" + f.gateCountRange[1].toLocaleString() : ""}.</p>` +
      (o ? `<p>${f.thisIsEarliest ? "<b>This circuit is the earliest on-chain instance in its family</b>" : "Earliest on-chain instance: " + link(o.processor, o.id)} at block <b>${o.block.toLocaleString()}</b> (${o.time.replace("T", " ").replace("Z", " UTC")}).
        <span class=mut>This is the first block where the design appears. It does not show who designed it.</span></p>`
         : `<p class=mut>Earliest on-chain instance not looked up for this family.</p>`);
  }
  const deps = c.dependencies.length ? "<ul>" + c.dependencies.map(d => `<li>${link(d.processor, d.id)}</li>`).join("") + "</ul>" : "<p>None: the circuit is self-contained (no REF records).</p>";
  const users = c.dependentsCount ? `<p>${c.dependentsCount} circuit${c.dependentsCount > 1 ? "s" : ""} build${c.dependentsCount > 1 ? "" : "s"} on this one:</p><ul>` + c.dependents.map(d => `<li>${link(d.processor, d.id)}</li>`).join("") + (c.dependentsCount > c.dependents.length ? "<li>…</li>" : "") + "</ul>" : "<p>No circuit references this one.</p>";
  const v = c.onchainBehaviourCheck;
  const beh = v.checked ? (v.pass ? `<p class=ok><b>✓ Verified:</b> the local TAP-02 evaluator and the on-chain <code>eval</code> gave the same outputs on ${v.vectors} random inputs at block ${c.snapshotBlock.toLocaleString()}.</p>` : `<p class=warn><b>✗ Mismatch</b> between the local evaluator and the on-chain <code>eval</code>.</p>`)
    : `<p class=mut>Not in this snapshot's on-chain behaviour sample (40 circuits). The netlist decoded cleanly per TAP-02.</p>`;
  const flags = c.flags.length ? "<ul>" + c.flags.map(f => `<li><b>${esc(f.flag)}</b>: ${esc(f.text)}</li>`).join("") + "</ul>" : "<p>No flags.</p>";
  el.className = "";
  el.innerHTML = `<h1>Circuit #${c.id}</h1>
  <p class=sub>Processor #${c.processorIndex} ${addr(c.processor)} · owner ${addr(c.owner)} · snapshot block ${c.snapshotBlock.toLocaleString()}${c.creationBlock ? " · created at block " + c.creationBlock.toLocaleString() : ""}</p>
  <div class=card><h3>What it is</h3><p>${c.nIn} input${c.nIn === 1 ? "" : "s"} → ${c.nOut} output${c.nOut === 1 ? "" : "s"}, ${c.gateCount.toLocaleString()} gates, ${kind}.
    Netlist: ${c.netlistBytes.toLocaleString()} bytes, ${e.nand ?? "?"} NAND, ${e.latch ?? "?"} LATCH, ${e.ref ?? "?"} REF records.${c.unusedInputs ? ` <span class=warn>${c.unusedInputs} input${c.unusedInputs > 1 ? "s are" : " is"} never read.</span>` : ""}</p></div>
  <div class=card><h3>Behaviour verified on chain</h3>${beh}</div>
  <div class=card><h3>Family</h3>${fam}</div>
  <div class=card><h3>Depends on (REF)</h3>${deps}<h3>Built upon by</h3>${users}<p class=mut>REF depth below this circuit: ${c.refDepth}</p></div>
  <div class=card><h3>Flags</h3>${flags}</div>
  <p class=mut>Machine-readable card: <a href="cards/${c.processor}/${c.id}.json">cards/${short(c.processor)}/${c.id}.json</a></p>`;
}
"""

if __name__ == "__main__":
    main()
