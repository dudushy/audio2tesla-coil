/** Quantos pixels vale 1 `--shy-responsive-unit` agora (o canvas e a escolha de colunas precisam do número). */
export function unitPx(): number {
  const probe = document.createElement('div');
  probe.style.position = 'absolute';
  probe.style.visibility = 'hidden';
  probe.style.width = 'calc(var(--shy-responsive-unit) * 100)';
  document.body.append(probe);
  const unit = probe.getBoundingClientRect().width / 100;
  probe.remove();
  return unit || 2;
}
