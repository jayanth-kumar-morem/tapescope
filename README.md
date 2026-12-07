# TapeScope: due diligence for TapeOut circuits on X Layer

**Live site:** https://jayanth-kumar-morem.github.io/tapescope/ (placeholder until deployed)
**Author:** Jayanth Kumar Morem · **License:** MIT · Built for **X Layer TapeOut Accelerate**

## The problem

TapeOut turns logic circuits into on-chain assets. Each circuit is an NFT on a processor contract, and people can buy it, rent it, call it, or build on it through REF. Before you pay for one, three questions matter:

1. What does it actually do, and does the chain compute what the published netlist says?
2. Is it one of hundreds of identical circuits? If so, where and when did that design first appear on chain?
3. What does it depend on, and what depends on it?

Today a buyer has to read raw netlist bytes to answer these. Originality checkers answer "is my pasted circuit a copy?" for one circuit at a time. No tool gives the whole-ecosystem view.

## What TapeScope does

TapeScope reads every TapeOut circuit on X Layer mainnet at a single pinned block and publishes a due-diligence card for each one. The cards are readable by people and as JSON by agents.

Snapshot at block **77,861,937**:

- **12,298 circuits** on **495 processors** (264 with circuits), held by **1,355 owners**. Every netlist decodes per TAP-02.
- **256 clone families** (226 excluding tiny primitives) cover **88.6%** of all circuits. Only 1,406 circuits are unique.
  - A family is a set of circuits that are byte-identical, or that compute exactly the same function. For circuits with up to 12 inputs, "same function" is checked by evaluating the full truth table locally.
- **Earliest on-chain instance** for each of the 40 largest non-primitive families. It is found by bisecting each processor's `nextId()` over historical blocks (790 lookups, 0 errors).
  - This records when a design first appeared on chain. It is **never** a claim about who designed it.
- **REF dependency graph:** 398 links. 337 circuits build on 89 others, with a maximum depth of 3. The most built-upon circuit is used by 228 others.
- **On-chain behaviour check:** for 40 of 40 sampled circuits (80 random input vectors), the local TAP-02 evaluator gives the same outputs as on-chain `eval(id, inputs)`.
- **Flags:**
  - 3,330 common primitives (under 8 gates)
  - 898 circuits with inputs that are never read
  - 60 circuits whose outputs never change
  - deep REF chains (4 or more levels): none in this snapshot

### Outputs

- `site/index.html`: headline numbers, the largest clone families with their earliest on-chain instances, the most built-upon circuits, and a search box.
- `site/c.html?cpu=<processor>&id=<id>`: a plain-English card for one circuit. It covers what the circuit is, whether its behaviour was verified on chain, its family, its dependencies and dependents, and its flags.
- `site/cards/<processor>/<id>.json`: a machine-readable card (`tapescope.card/1`) for every circuit, so buyer and renter agents can check a circuit before they pay.
- `site/data/{summary,families,conformance}.json` and `data/analysis.json`: the full results.

## TapeOut features used (X Layer mainnet, chain 196, read-only `eth_call`)

| Feature | Address / format | Used for |
|---|---|---|
| Processor factory `cpuCount()`, `cpuAt(uint256)` | `0x1f09DAeFA827f02CBb40967cc91b259763760761` | Listing all 495 processor contracts |
| Processor `nextId()` | every processor | Circuit counts. Also historical `nextId()` at past blocks, to find creation blocks. |
| Processor `circuitInfo(uint256)` | every processor | nIn, nOut, nState, gateCount |
| Processor `netlist(uint256)` | every processor | The raw netlist bytes, decoded per TAP-02 |
| Processor `eval(uint256,bytes)` | sampled processors | Comparing on-chain behaviour with the local evaluator |
| Processor `ownerOf(uint256)` (ERC-721) | every processor | Current holder of each circuit NFT |
| TAP-02 netlist format (NAND / LATCH / REF) | `ref/TAP-02.md` | Decoder and evaluator, tested against the TAP-02 test vectors |
| REF composition | REF records inside netlists | Dependency graph: what each circuit builds on, and what builds on it |
| Multicall3 | `0xcA11bde05977b3631167028862bE2a173976CA11` | Batched reads, all pinned to one block |

The whole snapshot takes about 22 seconds over public RPCs (`https://rpc.xlayer.tech`, `https://xlayerrpc.okx.com`). No transactions and no funds are needed.

## Target users and how to reach them

- **Circuit buyers and collectors:** check a circuit before buying it. Reach them through card links shared in TapeOut community channels and through "check on TapeScope" buttons on listing pages.
- **Renters on TapeYield-style rental markets:** confirm that a rented circuit does what it claims and see how common it is. Reach them through integrations with the rental markets.
- **Marketplaces and launchpads:** show provenance and family badges on listings. Reach them through direct business development and the JSON card API.
- **AI agents that buy, rent or call circuits:** fetch `cards/<processor>/<id>.json` as a check before each purchase. Reach them by publishing the card schema as a tool or skill for agent frameworks.
- **Circuit authors:** a "verified behaviour" badge and visibility of who builds on their work.

## Revenue model

- **Free:** public cards and the site. This drives adoption and makes TapeScope the default reference.
- **Paid API and webhooks** for marketplaces and agents:
  - fresh cards at the latest block
  - alerts when a new tape-out joins a family or references a circuit
  - bulk queries
- **Paid pre-rental and pre-purchase reports:** full behaviour testing of a specific circuit and its whole REF closure, delivered as a hash-anchored report.

## Why users keep using it

Every new tape-out can change family sizes, earliest instances and dependency graphs: 19 new circuits appeared between the morning count and this snapshot. Cards go stale, so marketplaces and agents need to check again before each purchase or rental, and authors want to know when someone builds on their circuits.

## Status

**Built and working:**
- Full mainnet snapshot pinned to one block: Multicall3, resumable, two-RPC fallback.
- TAP-02 decoder and a bit-parallel evaluator for circuits without LATCH or REF, with unit tests against the TAP-02 vectors.
- The on-chain `eval` conformance sample: 40 circuits, all pass.
- Truth-table and byte fingerprints, clone families, earliest on-chain instances for the top 40 non-primitive families, REF graph, flags.
- A static site with all 12,298 cards, in HTML and JSON.

**Not built yet, or limited:**
- Evaluating circuits that contain LATCH or REF locally. These are fingerprinted by their bytes, not their behaviour.
- The REF well-formedness rules that need the processor registry.
- Creation blocks for anything outside the top 40 families. For those, only the lowest-id member per processor is looked up.
- Owner-concentration analysis.
- An on-chain anchor for report hashes on X Layer testnet.
- DeWEB hosting.
- Webhooks and the paid API.

## Run it

Python 3 standard library only.

```sh
python3 -m tapescope.crawl         # snapshot -> data/snapshot.json.gz (+ data/snapshot-summary.json)
python3 -m tapescope.conformance   # local evaluator vs on-chain eval -> data/conformance.json
python3 -m tapescope.families      # families, earliest instances, REF graph -> data/analysis.json, data/summary.json
python3 -m tapescope.build_site    # static site -> site/
python3 -m unittest                # tests (TAP-02 vectors in ref/TAPs, see below)
python3 -m http.server -d site 8000
```

The TAP-02 test vectors come from `git clone --depth 1 https://github.com/TapeOutProtocol/TAPs ref/TAPs`. Without them, the vector tests are skipped.
