export function signature(f: { name: string | null; fqn: string; params: { name: string | null; type: string | null; variadic: boolean; byref: boolean }[]; return_type: string | null }) {
  const ps = f.params
    .map((p) => `${p.type ? `${p.type} ` : ''}${p.byref ? '&' : ''}${p.variadic ? '...' : ''}$${p.name ?? '?'}`)
    .join(', ');
  return `${f.fqn}(${ps})${f.return_type ? `: ${f.return_type}` : ''}`;
}
