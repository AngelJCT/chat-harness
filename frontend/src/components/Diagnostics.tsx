import { useEffect, useState } from "react";
import { get, path } from "../api";
import type { Binding, Diagnostics, ModelOnRecord, TurnEvent, UsageEvent } from "../types";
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

function Stored({ d, bindings }: { d: Diagnostics; bindings: Binding[] }) {
  const c = d.context;
  const withModel = d.model !== null || d.attempts.some((a) => a.model !== null);
  return (
    <div>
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
              <td>{a.seq}</td>
              <td>
                {a.status}
                {a.answered_by ? ` · computed by the harness (${a.answered_by.split(":")[1] ?? a.answered_by}), no model call` : ""}
                {a.finish_reason ? ` (${a.finish_reason})` : ""}
                {a.interrupted ? " · interrupted" : ""}
                {a.error_kind ? ` · ${a.error_kind}${a.http_status ? ` ${a.http_status}` : ""}` : ""}
                {a.error_message ? `: ${a.error_message}` : ""}
              </td>
              <td title={d.wall_time}>
                <Value value={a.wall_s} unit="s" />
              </td>
              <td>
                <CountText count={a.admitted_input} />
              </td>
              <td>
                <CountText count={a.input} />
              </td>
              <td>
                <CountText count={a.output} />
              </td>
              <td>
                {a.context_exchanges === null ? (
                  <Value value={null} />
                ) : (
                  `${a.context_exchanges} exchanges, ${a.context_left_out ?? "?"} left out`
                )}
              </td>
              <td>
                {a.server ? (
                  <span title={a.server.label}>
                    prompt <Value value={a.server.prompt} />, cached <Value value={a.server.cached} />, generated{" "}
                    <Value value={a.server.generated} /> ({a.server.label})
                  </span>
                ) : (
                  <Value value={null} />
                )}
              </td>
              <td>
                {a.memory_sent.length
                  ? a.memory_sent.map((r) => (r.kind === "exemplar" ? `${r.label} (example)` : r.label)).join(", ")
                  : "none"}
              </td>
              <td>{a.no_lookup_note == null ? <span className="count missing">not recorded</span> : a.no_lookup_note ? "sent" : "not sent"}</td>
              {withModel && <td>{a.model ? modelText(a.model) : <Value value={null} />}</td>}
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
