export function Panel({ as: Tag = 'section', className = '', children, ...props }) {
  return (
    <Tag className={`panel ${className}`.trim()} {...props}>
      {children}
    </Tag>
  );
}

export function Badge({ tone = 'cyan', children, className = '' }) {
  return (
    <span className={`badge badge-${tone} ${className}`.trim()}>
      <span className="badge-dot" aria-hidden="true" />
      {children}
    </span>
  );
}

export function IconButton({ label, className = '', children, ...props }) {
  return (
    <button
      type="button"
      className={`icon-button ${className}`.trim()}
      aria-label={label}
      title={label}
      {...props}
    >
      {children}
    </button>
  );
}

export function ActionButton({ children, variant = 'ghost', className = '', ...props }) {
  return (
    <button
      type="button"
      className={`action-button action-button-${variant} ${className}`.trim()}
      {...props}
    >
      {children}
    </button>
  );
}

export function SectionLabel({ children, side }) {
  return (
    <div className="section-label">
      <span>{children}</span>
      {side ? <span className="section-label-side">{side}</span> : null}
    </div>
  );
}
