import { PROVIDER_PRESENTATION, providerBadge } from "../lib/providerPolicy";
import type { ExtractionProvider, ProviderAvailability } from "../types";

interface ProviderSelectorProps {
  value: ExtractionProvider;
  onChange: (provider: ExtractionProvider) => void;
  providers: ProviderAvailability[];
  remoteProcessingAcknowledged?: boolean;
  onRemoteProcessingAcknowledgementChange?: (acknowledged: boolean) => void;
  disabled?: boolean;
  compact?: boolean;
}

export function ProviderSelector({
  value,
  onChange,
  providers,
  remoteProcessingAcknowledged = false,
  onRemoteProcessingAcknowledgementChange,
  disabled = false,
  compact = false,
}: ProviderSelectorProps) {
  const selected = providers.find((provider) => provider.id === value);

  return (
    <fieldset
      className={`provider-selector${compact ? " provider-selector--compact" : ""}`}
      disabled={disabled}
      aria-describedby="provider-immutability provider-selected-policy"
    >
      <legend>Provider for the next invocation</legend>
      <p id="provider-immutability" className="field-help">
        Applies to the next invocation only. Saved results keep their original provider, and a failure never
        switches providers automatically.
      </p>

      <div className="provider-selector__options">
        {(["openai", "ollama"] as const).map((providerId) => {
          const availability = providers.find((provider) => provider.id === providerId);
          const presentation = PROVIDER_PRESENTATION[providerId];
          const checked = value === providerId;
          const ready = availability?.ready ?? false;

          return (
            <label
              className={`provider-option${checked ? " provider-option--selected" : ""}`}
              key={providerId}
            >
              <input
                type="radio"
                name="new-invocation-provider"
                value={providerId}
                checked={checked}
                disabled={disabled || !ready}
                onChange={() => onChange(providerId)}
              />
              <span className="provider-option__body">
                <span className="provider-option__topline">
                  <strong>{providerBadge(providerId)}</strong>
                  <span className={`availability-dot availability-dot--${ready ? "ready" : "off"}`}>
                    {ready ? "Ready" : "Unavailable"}
                  </span>
                </span>
                <span>{availability?.model ?? "Provider is not configured"}</span>
                <small>
                  {availability?.costLabel ?? presentation.costLabel} · {availability?.latencyLabel ?? presentation.latencyLabel}
                </small>
              </span>
            </label>
          );
        })}
      </div>

      <div
        id="provider-selected-policy"
        className={`provider-policy provider-policy--${value}`}
        role="note"
      >
        <strong>{selected?.locality ?? PROVIDER_PRESENTATION[value].locality} processing:</strong>{" "}
        {value === "openai"
          ? "Only an exact, reviewed sim-int-001 through sim-int-010 benchmark scenario/text pair is eligible. Arbitrary typed input is blocked from remote processing; use Ollama or the deterministic baseline. The browser sends no key and never calls OpenAI directly."
          : PROVIDER_PRESENTATION.ollama.policy}
      </div>

      {value === "openai" && onRemoteProcessingAcknowledgementChange ? (
        <label className="remote-acknowledgement">
          <input
            type="checkbox"
            checked={remoteProcessingAcknowledged}
            onChange={(event) =>
              onRemoteProcessingAcknowledgementChange(event.currentTarget.checked)
            }
          />
          <span>
            I confirm this is an exact reviewed benchmark case and acknowledge REMOTE processing by
            OpenAI. Fully synthetic text alone is not sufficient. This acknowledgement is used once
            and is not saved.
          </span>
        </label>
      ) : null}
    </fieldset>
  );
}
