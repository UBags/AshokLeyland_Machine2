# docs/

| File | What it is |
|---|---|
| **`code_graph/CODE_GRAPH.md`** | **Must read.** Graphs of the live code: runtime topology, Redis wiring, camera server and vision-check dependencies, IOServer threads and PLC layer, the 28-state cycle, import graph of the 106 live modules (of 490) (Mermaid + SVG; generator scripts in `code_graph/tools/`) |
| `HLD.md` | High-level design: processes, queues, Redis keys, the cycle, failure handling, configuration |
| `LLD.md` | Low-level design: IOServer threads and state table, each server's internals, database schema, message fields, tests |
| `PLC_Interface_Spec.md` | PC–PLC tags, addresses, handshakes and timings: the protocol as built (fixed by the PLC design), with a sign-off table |
| `machine2-sequence.md` | The 28 Machine 2 states against Machine 1's 29 (snapshot of 2026-10-30; the state-2 settings have changed since - current list in `PLC_Interface_Spec.md` §3.2) |
| `vision_positions_machine2.md` | Every Machine 2 vision position and size after the camera move of 13 Nov 2026, as picture coordinates and as offsets from the hub centre; since CHANGES 102 also the per-type reference centres the knuckle frame places (`camera/VisionFrame.py`) |
| `state_sync.md` | One source of truth for the cycle state: Plan A as built (the IOServer publishes its state, the frontend compares and logs `STATE-SYNC` lines), how to read those logs, and Plan B (the frontend follows the IOServer) as designed |
| `plant-pc-verification.md` | Checks to run on the plant PC before production, one step per change (steps 1 - 40: the vision worker inside the exe, check times against 1.5 s / 2 s, process restart, real QR codes, the vision checks, PLC alarms, Position Camera, ...); with a results table |
| `machine2-plant-pc-setup.md` | Plant PC set-up notes: Windows updates, restore points, start at logon, Redis on WSL, first start (2026-11-05) |
| `sandbox-setup.md` | Setting up a new Linux sandbox for development and dry runs: repo, packages, models, Redis / PostgreSQL, Xvfb, the expected dry-run counts, PowerShell commands for the laptop (CHANGES 414) |
| `vision_key_renames_213.md` | The old -> new names of every vision key renamed in CHANGES 213 (`vision.<vendor>.<model>.<check>...`) |
| `architecture.md` | Baseline review of the Machine 1 code at commit `5633458` (2026-10-30), with findings R1–R17 (a snapshot: the current design is in `HLD.md` / `LLD.md`) |
| `costhetaio_classes.mmd` / `.svg` / `.png` | Class diagram of `costhetaio` (commonplc, allenbradley, siemens) |
| `Machine Sequence - 1.jpg`, `- 2.jpg` | The machine sequence sheets |
| `knuckle_regions_machine2.jpg`, `nut_washer_comparison_fix.png`, `top_bearing_ring_refinement.png` | Figures referred to in `../CHANGES_MACHINE2.md` (§95, §41, §46) |

The change history is `../CHANGES_MACHINE2.md`.
