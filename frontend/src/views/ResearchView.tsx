import { useState, type FormEvent } from "react";
import type { DashboardCommand, ExperimentCommand } from "../api/commands";
import { formatClock, formatStatus, Metric, SectionHeading, StatusPill } from "../components/Ui";
import { providerBadge } from "../lib/providerPolicy";
import type { ExperimentRun, ProviderAvailability } from "../types";

interface ResearchViewProps {
  experiments: ExperimentRun[];
  providers: ProviderAvailability[];
  onDemoAction: (message: string) => void;
  onCommand: (action: DashboardCommand) => void;
  commandBusy: string | null;
  fixtureMode: boolean;
}

export function ResearchView({
  experiments,
  providers,
  onDemoAction,
  onCommand,
  commandBusy,
  fixtureMode,
}: ResearchViewProps) {
  const [experimentType, setExperimentType] = useState<ExperimentCommand["experiment_type"]>("intake");
  const [seed, setSeed] = useState(20260801);
  const [repetitions, setRepetitions] = useState(100);
  const complete = experiments.filter((experiment) => experiment.status === "complete").length;
  const readyProviders = providers.filter((item) => item.ready).length;
  const exportEligible = experiments.length > 0 && experiments.every((run) => run.participantFree);
  const formValid =
    Number.isSafeInteger(seed) &&
    Number.isInteger(repetitions) &&
    repetitions >= 1 &&
    repetitions <= 10_000;
  const commandBlocked = fixtureMode || commandBusy !== null;

  function createExperiment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (commandBlocked || !formValid) return;
    onCommand({
      type: "create_experiment",
      command: {
        experiment_type: experimentType,
        seed,
        repetitions,
        manifest: {
          manifest_version: "frozen-synthetic-v1",
          dataset_id: `mumbai-${experimentType}-synthetic-v1`,
          dataset_version: 1,
          protocol_version: "fyp-confirmatory-v1",
          city: "Mumbai",
          data_class: "SYNTHETIC_ONLY",
          frozen: true,
          participant_data_included: false,
        },
      },
    });
  }

  return (
    <div className="role-page">
      <SectionHeading
        eyebrow="Research and administration"
        title="Experiment evidence console"
        aside={<StatusPill>Aggregate and synthetic outputs only</StatusPill>}
      />

      <div className="metric-grid metric-grid--four">
        <Metric label="Runs visible" value={experiments.length} detail="Backend experiment records" />
        <Metric label="Completed" value={complete} />
        <Metric label="Providers ready" value={`${readyProviders}/${providers.length}`} detail="Backend readiness" />
        <Metric label="Data boundary" value={exportEligible ? "Participant-free" : "Export restricted"} detail="Derived from run metadata" />
      </div>

      <div className="research-grid">
        <section className="card research-provider-card">
          <SectionHeading eyebrow="Read-only backend readiness" title="Intake provider status" />
          <div className="provider-summary">
            {providers.map((provider) => (
              <div key={provider.id}>
                <span>{providerBadge(provider.id)} · {provider.ready ? "Ready" : "Unavailable"}</span>
                <strong>{provider.model}</strong>
                <small>{provider.policy}</small>
              </div>
            ))}
          </div>
          <button
            type="button"
            className="button button--secondary button--wide"
            onClick={() => onDemoAction("Intake provider policy evidence opened.")}
          >
            Review provider policy evidence
          </button>
        </section>

        <section className="card assurance-card">
          <SectionHeading eyebrow="Release evidence" title="Assurance gates" />
          <ul className="assurance-list">
            <li><span className="check" aria-hidden="true">✓</span><div><strong>Simulation boundary</strong><span>No physical or medical actuator configured</span></div></li>
            <li><span className="check" aria-hidden="true">✓</span><div><strong>Provider provenance</strong><span>Provider and locality recorded per revision</span></div></li>
            <li><span className="check" aria-hidden="true">✓</span><div><strong>No silent fallback</strong><span>Provider errors remain explicit outcomes</span></div></li>
            <li><span className="pending" aria-hidden="true">!</span><div><strong>Confirmatory freeze</strong><span>Supervisor sign-off still required</span></div></li>
          </ul>
          <button type="button" className="button button--secondary button--wide" onClick={() => onDemoAction("Reproducibility manifest preview opened.")}>View reproducibility manifest</button>
        </section>
      </div>

      <section className="card experiment-card">
        <SectionHeading
          eyebrow="Registered participant-free runner"
          title="Create a frozen synthetic experiment"
          aside={<StatusPill tone="success">No clinical or participant data</StatusPill>}
        />
        <form onSubmit={createExperiment}>
          <div className="metric-grid metric-grid--three">
            <label className="metric">
              <span>Experiment type</span>
              <select
                value={experimentType}
                disabled={commandBlocked}
                onChange={(event) => setExperimentType(event.currentTarget.value as ExperimentCommand["experiment_type"])}
              >
                <option value="intake">Intake extraction</option>
                <option value="allocation">Joint allocation</option>
                <option value="routing_priority">Routing and priority</option>
                <option value="orchestration_faults">Orchestration faults</option>
                <option value="usability">Usability placeholder</option>
              </select>
            </label>
            <label className="metric">
              <span>Deterministic seed</span>
              <input
                type="number"
                step="1"
                value={seed}
                disabled={commandBlocked}
                onChange={(event) => setSeed(Number(event.currentTarget.value))}
              />
            </label>
            <label className="metric">
              <span>Repetitions (1–10,000)</span>
              <input
                type="number"
                min="1"
                max="10000"
                step="1"
                value={repetitions}
                disabled={commandBlocked}
                onChange={(event) => setRepetitions(Number(event.currentTarget.value))}
              />
            </label>
          </div>
          <p className="microcopy">
            Uses the immutable synthetic dataset manifest for this registered method. Results are academic simulation evidence, not clinical validation.
          </p>
          <div className="action-row">
            <button
              type="submit"
              className="button button--primary"
              disabled={commandBlocked || !formValid}
            >
              {commandBusy === "create_experiment" ? "Running…" : "Run synthetic experiment"}
            </button>
            {fixtureMode ? <span className="microcopy">Fixture mode is read-only; connect the API to create a run.</span> : null}
          </div>
        </form>
      </section>

      <section className="card experiment-card">
        <SectionHeading
          eyebrow="Frozen and exploratory methods"
          title="Experiment runs"
          aside={<button type="button" className="button button--secondary" disabled={!exportEligible} onClick={() => onDemoAction("Privacy-filtered aggregate export requested.")}>Export aggregate evidence</button>}
        />
        <div className="experiment-list">
          {experiments.map((experiment) => (
            <article className="experiment-row" key={experiment.id}>
              <div className="experiment-row__method">
                <span>{experiment.method}</span>
                <div>
                  <strong>{experiment.purpose}</strong>
                  <small>{experiment.id} · {experiment.dataset}</small>
                </div>
              </div>
              <div className="experiment-row__provider">
                {experiment.provider === "none" ? (
                  <StatusPill>Deterministic</StatusPill>
                ) : (
                  <StatusPill tone={experiment.locality === "REMOTE" ? "remote" : "local"}>
                    {experiment.locality} — {formatStatus(experiment.provider)}
                  </StatusPill>
                )}
                <small>{experiment.startedAt ? `Started ${formatClock(experiment.startedAt)}` : "Not started"}</small>
              </div>
              <div className="experiment-row__progress">
                <div className="progress-label"><span>{formatStatus(experiment.status)}</span><strong>{experiment.progress}%</strong></div>
                <div className="progress-track" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={experiment.progress} aria-label={`${experiment.method} progress`}>
                  <span style={{ width: `${experiment.progress}%` }} />
                </div>
              </div>
              <div className="experiment-row__result">
                <span>{experiment.primaryMetric}</span>
                <strong>{experiment.result ?? "Result pending"}</strong>
              </div>
            </article>
          ))}
        </div>
      </section>

      <section className="claim-guard card" aria-label="Claim guard">
        <span aria-hidden="true">i</span>
        <div>
          <strong>Academic claim guard</strong>
          <p>Provider results are an exploratory paired systems benchmark. Simulation time changes do not establish clinical benefit, mortality reduction, production readiness, or provider superiority.</p>
        </div>
      </section>
    </div>
  );
}
