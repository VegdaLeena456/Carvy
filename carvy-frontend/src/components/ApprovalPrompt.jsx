import { Check, ShieldCheck, X } from 'lucide-react';

export default function ApprovalPrompt({ approvals, onRespond, compact = false }) {
  if (!approvals?.length) return null;

  return (
    <div className={`approval-stack ${compact ? 'is-compact' : ''}`.trim()}>
      {approvals.map((request) => {
        const entries = request.arguments
          ? Object.entries(request.arguments)
          : [];
        return (
          <div className="approval-card" key={request.requestId}>
            <div className="approval-head">
              <span className="approval-title">
                <ShieldCheck size={13} aria-hidden="true" />
                Approval required
              </span>
              <span className="approval-source">{request.source}</span>
            </div>
            <div className="approval-tool">{request.tool}</div>
            {request.reason ? (
              <p className="approval-reason">{request.reason}</p>
            ) : null}
            {entries.length ? (
              <details className="approval-args">
                <summary>Review arguments ({entries.length})</summary>
                <pre>{JSON.stringify(request.arguments, null, 2)}</pre>
              </details>
            ) : request.argumentKeys?.length ? (
              <div className="approval-keys">
                {request.argumentKeys.join(', ')}
              </div>
            ) : null}
            <div className="approval-actions">
              <button
                type="button"
                className="approval-btn approve"
                onClick={() => onRespond?.(request.requestId, true)}
              >
                <Check size={13} aria-hidden="true" />
                Approve
              </button>
              <button
                type="button"
                className="approval-btn reject"
                onClick={() => onRespond?.(request.requestId, false)}
              >
                <X size={13} aria-hidden="true" />
                Reject
              </button>
            </div>
          </div>
        );
      })}
    </div>
  );
}
