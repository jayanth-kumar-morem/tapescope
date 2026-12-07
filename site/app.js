
const EXP = "https://www.okx.com/web3/explorer/xlayer/address/";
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
