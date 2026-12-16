export function SimulationBanner() {
  return (
    <aside className="safety-banner" aria-label="Safety notice">
      <span className="safety-banner__mark" aria-hidden="true">
        SIM
      </span>
      <div>
        <strong>Academic simulation only</strong>
        <span>
          No real emergency dispatch, hospital booking, diagnosis, treatment, navigation, or traffic
          signal control.
        </span>
      </div>
      <span className="safety-banner__mode">FICTIONAL DATA</span>
    </aside>
  );
}
