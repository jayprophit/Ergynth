/**
 * Business figures require measured sources. This local dashboard has neither
 * traffic nor revenue connected to this card, so absence must not be rendered
 * as a measured one visitor or zero revenue.
 */
export function businessMetricSummary() {
  return {
    meta: '<span id="dh-business-status">NOT MEASURED</span>',
    body:
      '<p class="dh-kv">ALL-TIME VISITORS: NOT MEASURED</p>' +
      '<p class="dh-kv">REVENUE: NOT MEASURED</p>' +
      '<h3 class="dh-subhead">LAST 30 DAYS</h3>' +
      '<p class="dh-note--muted">NO MEASURED TRAFFIC OR REVENUE SOURCE</p>' +
      '<p class="dh-note--muted">This card does not report business results until a measured source is connected.</p>'
  };
}
