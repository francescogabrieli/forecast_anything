// The cutoff gesture on the real plate (Fig. 3): the same interaction as the hero,
// redrawn from data. motion.ts loads this module only when the figure nears the
// viewport, so the plate data stays off the first load. The static figure is
// already complete without it.
import { CUTS, VITE, drawVite, vx } from './vitePlate';

const NS = 'http://www.w3.org/2000/svg';

export function enableViteCutoff() {
  const figure = document.querySelector<HTMLElement>('#vite-plate');
  const svg = figure?.querySelector('svg');
  const control = figure?.querySelector<HTMLLabelElement>('.cut-control');
  const range = control?.querySelector('input');
  if (!figure || !svg || !control || !range) return;
  const axis = VITE.bottom + 24;
  const redraw = (cut: number) => {
    const plate = drawVite(cut);
    if (Number(figure.dataset.cut) === plate.cut) return;
    figure.dataset.cut = String(plate.cut);
    svg.querySelector('.band')!.setAttribute('d', plate.band);
    svg.querySelectorAll<SVGPathElement>('.future').forEach((path, i) => path.setAttribute('d', plate.futures[i]));
    svg.querySelector('.history')!.setAttribute('d', plate.history);
    svg.querySelector('.gap')!.setAttribute('d', plate.gaps);
    svg.querySelector('.median')!.setAttribute('d', plate.median);
    svg.querySelector('.later')!.replaceChildren(
      ...plate.later.map(([x, y]) => {
        const dot = document.createElementNS(NS, 'circle');
        dot.setAttribute('cx', String(x));
        dot.setAttribute('cy', String(y));
        dot.setAttribute('r', '3');
        return dot;
      }),
    );
    const rule = svg.querySelector('.cut-rule')!;
    rule.setAttribute('x1', String(plate.cutX));
    rule.setAttribute('x2', String(plate.cutX));
    const dot = svg.querySelector('.cut-dot')!;
    dot.setAttribute('cx', String(plate.cutX));
    dot.setAttribute('cy', String(plate.cutY));
    svg.querySelector('.cut-index')!.setAttribute('d', `M${plate.cutX} ${axis - 4}l-7 -12h14z`);
    const date = figure.querySelector<HTMLDataElement>('.readout .cut-date')!;
    date.value = date.textContent = plate.cutDay;
    figure.querySelector('.readout .inside')!.textContent = String(plate.inside);
    figure.querySelector('.readout .scored')!.textContent = String(plate.scored);
    range.setAttribute('aria-valuetext', plate.cutDay);
    // The range steps through published cutoffs only, so the keyboard never sticks on a gap.
    const index = CUTS.indexOf(plate.cut);
    if (Number(range.value) !== index) range.value = String(index);
  };
  control.hidden = false;
  figure.dataset.draggable = '';
  range.addEventListener('input', () => redraw(CUTS[Number(range.value)]));
  const toCut = (event: PointerEvent) => {
    const matrix = svg.getScreenCTM();
    if (!matrix) return Number(figure.dataset.cut);
    const x = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse()).x;
    return (x - vx(0)) / VITE.step;
  };
  let dragging = false;
  svg.addEventListener('pointerdown', event => {
    dragging = true;
    figure.classList.add('dragging');
    svg.setPointerCapture(event.pointerId);
    redraw(toCut(event));
  });
  svg.addEventListener('pointermove', event => {
    if (dragging) redraw(toCut(event));
  });
  const stop = () => {
    dragging = false;
    figure.classList.remove('dragging');
  };
  svg.addEventListener('pointerup', stop);
  svg.addEventListener('pointercancel', stop);
}
