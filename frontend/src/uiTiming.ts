// How long to pause after an ops action (advance cycle, chaos toggle,
// crash/resume, reconciliation, etc.) before refetching and re-rendering
// the tables. Without this, a click's effect and the resulting table
// update land in the same frame and read as an instant flicker rather than
// a visible, demo-able step. Tune this one value to change the pacing
// everywhere it's used.
export const ACTION_REFRESH_DELAY_MS = 1000;

export function delay(ms: number = ACTION_REFRESH_DELAY_MS): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
