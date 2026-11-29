# Port log — Echo Bloom ↔ KinLife
One row per deliberate port. Never merge the lines.

| Date | Direction | What | From | To | Tests | Notes |
|---|---|---|---|---|---|---|
| 2026-11-29 | Echo-only | PRODUCT_LINE refuse (install/deploy/uninstall) | — | branch `product-line-refuse-2026-11-29` @ `fc94c3d` | `tests/test_product_line_refuse.py` | Not released; Opus/Don review first. |
| 2026-11-29 | seed | KinLife private repo | this house history @ `74f26d3` | `~/kinlife` | dry-run zero drift | See KinLife `PORT_LOG.md`. |
| 2026-11-29 | Echo-only | get_ambush fingerprint fallback | Opus P1 review | same branch | marker-missing + fingerprint + mutation | Fail closed when marker deleted/restored without PRODUCT_LINE. |

## Known limit
The guard only protects installers **built from this branch on**. Old checkouts (Frosty’s `~/echo_bloom` on `macos-install-and-presence`, any older worktree) still have no guard. The standing rule — never run an Echo install/deploy on Frosty/Home — remains the main protection until those trees are retired or upgraded.
