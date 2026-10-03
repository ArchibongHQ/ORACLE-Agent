/** [2026-10-02 E2] The shared probability core. One implementation of the maths,
 *  imported by the TS live pricer and mirrored by `tools/oracle_engine/core.py`
 *  (parity contract: Phase 4 / T1). Nothing in this barrel reads env, the clock
 *  or the filesystem — it is arithmetic on prices and expected goals only. */
export {
  DevigInputError,
  devigPower,
  devigProportional,
  devigShin,
  impliedProbabilities,
  marginOf,
} from "./devig.js";
export {
  blendProbability,
  DC_RHO_DEFAULT,
  dixonColesGrid,
  GRID_KMAX,
  type Grid,
  gridKey,
  MIRROR_ALPHA,
  type ModelMarket,
  type ModelProbability,
  modelProbability,
  poissonPmf,
} from "./grid.js";
