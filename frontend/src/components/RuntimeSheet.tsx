// The Runtime sheet: global process controls (Models, Maintenance, Settings, Reset cache) separated from the
// right-hand reading inspector so Turn and Memory have dedicated space.

import { useEffect } from "react";
import { createPortal } from "react-dom";
import type { Binding, HarnessSettings, Maintenance } from "../types";
import { bindingText } from "./Chrome";
import { IconClose } from "./Icons";
import { MaintenancePanel } from "./MaintenancePanel";
import { type Status } from "./MemoryPanel";
import { ModelsPanel } from "./ModelsPanel";
import { SettingsPanel } from "./SettingsPanel";
import { Tabs } from "./Tabs";

export const RUNTIME_TABS = [
  ["models", "Models"],
  ["maintenance", "Maintenance"],
  ["settings", "Settings"],
] as const;

export type RuntimeTab = (typeof RUNTIME_TABS)[number][0];

export function RuntimeSheet({
  open,
  tab,
  onTab,
  onClose,
  bindings,
  binding,
  busy,
  reloadKey,
  onBusy,
  onLoaded,
  onReset,
  onVerify,
  maintenance,
  onMaintenanceChanged,
  settings,
  onSettingsChanged,
  notify,
}: {
  open: boolean;
  tab: RuntimeTab;
  onTab: (tab: RuntimeTab) => void;
  onClose: () => void;
  bindings: Binding[];
  binding: string;
  busy: boolean;
  reloadKey: number;
  onBusy: (busy: boolean) => void;
  onLoaded: (binding?: string) => void;
  onReset: () => void;
  onVerify: () => void;
  maintenance: Maintenance | null;
  onMaintenanceChanged: () => void;
  settings: HarnessSettings | null;
  onSettingsChanged: (s: HarnessSettings) => void;
  notify: (text: string, tone?: Status["tone"]) => void;
}) {
  useEffect(() => {
    if (!open) return;
    const back = document.activeElement as HTMLElement | null;
    document.getElementById(`rt-tab-${tab}`)?.focus();
    return () => back?.focus?.();
  }, [open]);

  if (!open) return null;

  const active = bindings.find((x) => x.name === binding);
  const canReset = Boolean(active && active.destination === "local");
  const changedCount = settings?.changed?.length ?? 0;
  const pendingMaint = (maintenance?.pending_events ?? 0) + (maintenance?.extraction.pending_messages ?? 0);

  return createPortal(
    <div className="dialog-scrim runtime-scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <section className="runtime-sheet" role="dialog" aria-modal="true" aria-label="Runtime and settings"
        onKeyDown={(e) => e.key === "Escape" && onClose()}>
        <header className="rt-head">
          <div className="rt-summary">
            <div className="rt-title-row">
              <span className={`dot ${busy ? "busy" : active?.ready ? "on" : "off"}`} aria-hidden="true" />
              <span className="rt-title">Runtime · {active?.name ?? "no binding"}</span>
              <div className="rt-actions">
                {active?.detects && active.ready && (
                  <button type="button" disabled={busy} onClick={onVerify}
                    title="Compare llama-server's own count with what it processes, on the loaded model (two short requests)">
                    Verify counting
                  </button>
                )}
                {canReset && (
                  <button type="button" disabled={busy} onClick={onReset} title="Erase llama-server's slot cache">
                    Reset cache
                  </button>
                )}
                <button type="button" className="icon" aria-label="Close runtime sheet" onClick={onClose}>
                  <IconClose />
                </button>
              </div>
            </div>
            <div className="meta rt-readout">{bindingText(active)}</div>
          </div>
          <Tabs tabs={RUNTIME_TABS} value={tab} onChange={onTab} idPrefix="rt-tab-" label="Runtime tabs" className="tabs rt-tabs"
            badge={(k) => (k === "settings" ? changedCount : k === "maintenance" ? pendingMaint : 0)} />
        </header>
        <div className="rt-body">
          <div role="tabpanel" id="tabpanel-models" aria-labelledby="rt-tab-models" hidden={tab !== "models"}>
            <ModelsPanel busy={busy} reloadKey={reloadKey} onBusy={onBusy} onLoaded={onLoaded} notify={notify} />
          </div>
          <div role="tabpanel" id="tabpanel-maintenance" aria-labelledby="rt-tab-maintenance" hidden={tab !== "maintenance"}>
            <MaintenancePanel status={maintenance} onChanged={onMaintenanceChanged} />
          </div>
          <div role="tabpanel" id="tabpanel-settings" aria-labelledby="rt-tab-settings" hidden={tab !== "settings"}>
            <SettingsPanel settings={settings} busy={busy} onChanged={onSettingsChanged} />
          </div>
        </div>
      </section>
    </div>,
    document.body,
  );
}
