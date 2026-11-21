import { useEffect, useState, type CSSProperties } from "react";
import { get, path } from "../api";
import type { Binding, Count, Diagnostics, ModelOnRecord, ServerCounts, TurnEvent, UsageEvent } from "../types";
import { CountText, Value } from "./Count";

function Limits({ binding }: { binding: Binding | undefined }) {
  if (!binding) return null;
  const c = binding.context;
  return (
    <div className="meta">
      Binding {binding.name} now:{" "}
      {c ? (
        <>
          {binding.model && <>{binding.model.file}: </>}
          capacity <Value value={c.capacity} />
          {c.capacity_read_at && ` (read from llama-server ${c.capacity_read_at})`}, working <Value value={c.working} />
          {c.cut && ` (cut from ${c.profile_working})`}, soft <Value value={c.soft} />, margin{" "}
          <Value value={c.margin} />, output reserve <Value value={c.output_reserve} />, input allowance{" "}
          <Value value={c.input_allowance} /> · counting {binding.input_counting ?? "not recorded"}
          {binding.counting_basis && ` (${binding.counting_basis})`}
        </>
      ) : (
        binding.problem ?? "not ready"
      )}
    </div>
  );
}

/** A detected model as stored: file, build, and the chat template's hash (shortened). */
export function modelText(m: ModelOnRecord): string {
  const template = m.template_sha256 ? `template sha256 ${m.template_sha256.slice(0, 12)}` : "template not reported";
  return `${m.file} · build ${m.build ?? "not reported"} · ${template}`;
}

/** Visual stacked budget waterfall of the turn's frozen ContextPolicy and last admitted input.
 * Solid fill for exact counts, hatched fill for estimates; nothing drawn when no count was stored. */
function BudgetWaterfall({ context, admitted }: {
  context: NonNullable<Diagnostics["context"]>;
  admitted: Count | null | undefined;
}) {
  const total = context.working;
  if (total <= 0) return null;
  const inputShare = admitted ? Math.min(1, admitted.value / total) : 0;
  const reserveShare = Math.min(1 - inputShare, context.output_reserve / total);
  const marginShare = Math.min(1 - inputShare - reserveShare, context.margin / total);
  const softAt = context.soft !== null && context.soft < total ? (context.soft / total) * 100 : null;
  return (
    <div className="budget-viz" aria-label="Frozen turn budget">
      <div className="budget-track" aria-hidden="true">
        {admitted && (
          <span className={`bv-seg bv-input ${admitted.exactness}`}
            style={{ width: `${(inputShare * 100).toFixed(2)}%` }}
            title={`Admitted input: ${admitted.label}`} />
        )}
        <span className="bv-seg bv-reserve" style={{ width: `${(reserveShare * 100).toFixed(2)}%` }}
          title={`Output reserve: ${context.output_reserve}`} />
        <span className="bv-seg bv-margin" style={{ width: `${(marginShare * 100).toFixed(2)}%` }}
          title={`Safety margin: ${context.margin}`} />
        {softAt !== null && (
          <span className="bv-soft" style={{ left: `${softAt.toFixed(2)}%` }}
            title={`Soft limit: ${context.soft}`} />
        )}
      </div>
      <div className="budget-legend meta">
        <span className="bv-key"><i className={`bv-dot ${admitted?.exactness ?? "exact"}`} />input</span>
        <span className="bv-key"><i className="bv-dot reserve" />reserve {context.output_reserve}</span>
        <span className="bv-key"><i className="bv-dot margin" />margin {context.margin}</span>
        {context.soft !== null && <span className="bv-key">soft {context.soft}</span>}
        <span className="bv-key">working {context.working}</span>
      </div>
    </div>
  );
}

/** Proportional two-segment bar for llama-server prompt prefix reuse (`cached` vs newly evaluated `prompt`). */
function CacheBar({ server }: { server: ServerCounts }) {
  if (server.cached === null || server.prompt === null) return null;
  const sum = server.cached + server.prompt;
  if (sum <= 0) return null;
  const cachedPct = (server.cached / sum) * 100;
  return (
    <span className="cache-bar" aria-hidden="true"
      title={`Prompt cache reuse: ${server.cached} cached / ${sum} total prompt tokens (${Math.round(cachedPct)}%)`}>
      <span className="cb-cached" style={{ "--cached": `${cachedPct.toFixed(2)}%` } as CSSProperties} />
    </span>
  );
}

function Stored({ d, bindings }: { d: Diagnostics; bindings: Binding[] }) {
  const c = d.context;
  const withModel = d.model !== null || d.attempts.some((a) => a.model !== null);
  const lastAdmitted = [...d.attempts].reverse().find((a) => a.admitted_input)?.admitted_input;
  return (
    <div className="diag-stored">
      <div className="meta">
        Turn {d.seq} · {d.binding} ({d.model_id}) · answer generated: {d.destination ?? "not recorded"} · up to{" "}
        {d.budget.max_attempts} attempts, {d.budget.max_output_tokens} output tokens, {d.budget.attempt_deadline_s} s each
      </div>
      {d.model && <div className="meta">Admitted on {modelText(d.model)}</div>}
      {d.notices.map((n) => (
        <div key={n} className="meta warn">
          Notice: {n}
        </div>
      ))}
      <div className="meta">
        Limits frozen for this turn:{" "}
        {c ? (
          <>
            working <Value value={c.working} />, soft <Value value={c.soft} />, margin <Value value={c.margin} />, output
            reserve <Value value={c.output_reserve} />, input allowance <Value value={c.input_allowance} />, memory share{" "}
            <Value value={c.memory_limit} />{" "}
            {c.exemplar_limit === null ? "(no example allowance: no examples sent)" : <>(examples at most <Value value={c.exemplar_limit} /> of it)</>},
            evidence share{" "}
            <Value value={c.evidence_limit} />
          </>
        ) : (
          "not recorded (stored before context admission)"
        )}
      </div>
      {c && <BudgetWaterfall context={c} admitted={lastAdmitted} />}
      <Limits binding={bindings.find((b) => b.name === d.binding)} />
      <table className="attempts">
        <thead>
          <tr>
            <th>Attempt</th>
            <th>Outcome</th>
            <th>Wall time</th>
            <th>Admitted input</th>
            <th>Reported input</th>
            <th>Reported output</th>
            <th>History</th>
            <th>Server counters</th>
            <th>Memory sent</th>
            <th>No-lookup note</th>
            {withModel && <th>Model</th>}
          </tr>
        </thead>
        <tbody>
          {d.attempts.map((a) => (
            <tr key={a.id}>
              <td data-label="Attempt">{a.seq}</td>
              <td data-label="Outcome">
                {a.status}
                {a.answered_by ? ` · computed by the harness (${a.answered_by.split(":")[1] ?? a.answered_by}), no model call` : ""}
                {a.finish_reason ? ` (${a.finish_reason})` : ""}
                {a.interrupted ? " · interrupted" : ""}
                {a.error_kind ? ` · ${a.error_kind}${a.http_status ? ` ${a.http_status}` : ""}` : ""}
                {a.error_message ? `: ${a.error_message}` : ""}
              </td>
              <td data-label="Wall time" title={d.wall_time}>
                <Value value={a.wall_s} unit="s" />
              </td>
              <td data-label="Admitted input">
                <CountText count={a.admitted_input} />
              </td>
              <td data-label="Reported input">
                <CountText count={a.input} />
              </td>
              <td data-label="Reported output">
                <CountText count={a.output} />
              </td>
              <td data-label="History">
                {a.context_exchanges === null ? (
                  <Value value={null} />
                ) : (
                  `${a.context_exchanges} exchanges, ${a.context_left_out ?? "?"} left out`
                )}
              </td>
              <td data-label="Server counters">
                {a.server ? (
                  <span className="server-counts" title={a.server.label}>
                    <CacheBar server={a.server} />
                    <span>
                      prompt <Value value={a.server.prompt} />, cached <Value value={a.server.cached} />, generated{" "}
                      <Value value={a.server.generated} /> ({a.server.label})
                    </span>
                  </span>
                ) : (
                  <Value value={null} />
                )}
              </td>
              <td data-label="Memory sent">
                {/* T44: pins apart from retrieved notes; an attempt with no pin reads as before */}
                {a.pinned_sent?.length ? `pinned: ${a.pinned_sent.map((r) => r.label).join(", ")} · retrieved: ` : ""}
                {a.memory_sent.length
                  ? a.memory_sent.map((r) => (r.kind === "exemplar" ? `${r.label} (example)` : r.label)).join(", ")
                  : "none"}
              </td>
              <td data-label="No-lookup note">
                {a.no_lookup_note == null ? <span className="count missing">not recorded</span> : a.no_lookup_note ? "sent" : "not sent"}
              </td>
              {withModel && <td data-label="Model">{a.model ? modelText(a.model) : <Value value={null} />}</td>}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="meta">Wall time: {d.wall_time}. Time to first token is not recorded.</div>
    </div>
  );
}

/** A turn's diagnostics, in the inspector's Turn tab (T17): the live attempt while it streams, then what was stored. */
export function TurnDiagnostics({
  turnId,
  bindings,
  liveTurn,
  liveUsage,
  reloadKey,
}: {
  turnId: string | null;
  bindings: Binding[];
  liveTurn: TurnEvent | null;
  liveUsage: UsageEvent | null;
  reloadKey: number;
}) {
  const [diagnostics, setDiagnostics] = useState<Diagnostics | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    setDiagnostics(null);
    setProblem(null);
    if (!turnId) return;
    let current = true;
    get<Diagnostics>(path.diagnostics(turnId)).then((r) => {
      if (!current) return;
      if (r.ok) setDiagnostics(r.data);
      else setProblem(r.error.message);
    });
    return () => {
      current = false;
    };
  }, [turnId, reloadKey]);

  return (
    <div className="diagnostics">
      {liveTurn && (
        <div className="live-diagnostics">
          <div className="meta">
            Current turn: {liveTurn.binding} · attempt {liveTurn.attempt}/{liveTurn.max_attempts} ·{" "}
            {liveTurn.context ?? "context not admitted"}
          </div>
          <div className="meta">
            Admitted input <CountText count={liveTurn.input} /> · reported input <CountText count={liveUsage?.input} /> ·
            reported output <CountText count={liveUsage?.output} />
          </div>
        </div>
      )}
      {problem && <div className="meta bad">{problem}</div>}
      {diagnostics && <Stored d={diagnostics} bindings={bindings} />}
    </div>
  );
}
