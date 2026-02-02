interface StatusBadgeProps {
  status: 'ok' | 'degraded' | 'unreachable' | 'error';
}

export function StatusBadge({ status }: StatusBadgeProps) {
  const colors = {
    ok: 'bg-green-100 text-green-800',
    degraded: 'bg-yellow-100 text-yellow-800',
    unreachable: 'bg-red-100 text-red-800',
    error: 'bg-red-100 text-red-800',
  };

  return (
    <span
      className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ${colors[status]}`}
    >
      <span
        className={`w-2 h-2 mr-1.5 rounded-full ${
          status === 'ok'
            ? 'bg-green-400'
            : status === 'degraded'
            ? 'bg-yellow-400'
            : 'bg-red-400'
        }`}
      />
      {status.charAt(0).toUpperCase() + status.slice(1)}
    </span>
  );
}
