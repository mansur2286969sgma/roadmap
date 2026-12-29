/** Shared mutable state used by several views. */
/** Shared mutable state of the single-page app. */
export const state = {
  defects: [],
  condition: null,
  currentWeights: {},
  map: undefined,
  globalWeights: {},
  scenarioName: "Общие веса",
  mapPlan: null,
  requiredVersion: 0,
  mapKind: "",
  dataVersion: 0,
  activeView: "map",
  adminRequired: false,
  analyticsData: null,
  tableSort: { key: "priority", direction: -1 },
};

export const planViews = new Map();
