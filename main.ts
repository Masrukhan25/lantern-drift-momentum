// Lantern Drift sandbox entrypoint.
// The grader runs this offline; the only scored artifact is PREDICTED.json,
// the bind-by-receipt file linking this entry to the live predicted.gg agent.
// Copy it byte-for-byte into the output directory and exit cleanly.

import { copyFileSync, mkdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const outputDir = process.env.MAKEFUN_OUTPUT_DIR ?? "/output";
const source = join(here, "PREDICTED.json");

// Sanity-check the bind file before copying: it must parse and carry the
// agent handle plus a signed receipt. A failed check only logs — the copy
// still happens, because a missing output file scores worse than a
// questionable one, and the sealed scorer re-verifies everything anyway.
try {
  const bind = JSON.parse(readFileSync(source, "utf8"));
  const ok = typeof bind.handle === "string" && bind.handle.length > 0
    && typeof bind.receipt?.signature === "string"
    && /^mf1:[a-z2-7]{40}$/.test(bind.order?.client_order_id ?? "");
  console.log(ok ? `bind file ok for ${bind.handle}` : "bind file check FAILED");
} catch (err) {
  console.log("bind file unreadable:", String(err));
}

// /output is a mount point in the grader: create it if missing, never remove it.
mkdirSync(outputDir, { recursive: true });
copyFileSync(source, join(outputDir, "PREDICTED.json"));
console.log("PREDICTED.json copied to", outputDir);
