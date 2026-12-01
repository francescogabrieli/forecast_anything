// Progressive enhancement: the static page is complete without this script.
import { animate, inView, stagger } from 'motion';
import { PLATE, drawPlate, xAt } from './plate';
import { CUTS, VITE, drawVite, vx } from './vitePlate';

const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
const NS = 'http://www.w3.org/2000/svg';

const figure = document.querySelector<HTMLElement>('#plate');
const svg = figure?.querySelector('svg');
const control = figure?.querySelector<HTMLLabelElement>('.cut-control');
const range = control?.querySelector('input');

function redraw(cut: number) {
  if (!svg) return;
  const plate = drawPlate(cut);
  if (Number(figure!.dataset.cut) === plate.cut) return;
  finishIntro();
  finishIntro = () => {};
  figure!.dataset.cut = String(plate.cut);
  svg.querySelectorAll<SVGPathElement>('.future').forEach((path, i) => path.setAttribute('d', plate.futures[i]));
  svg.querySelector('.history')!.setAttribute('d', plate.history);
  svg.querySelector('.median')!.setAttribute('d', plate.median);
  const later = svg.querySelector('.later')!;
  later.replaceChildren(
    ...plate.later.map(([x, y]) => {
      const dot = document.createElementNS(NS, 'circle');
      dot.setAttribute('cx', String(x));
      dot.setAttribute('cy', String(y));
      dot.setAttribute('r', '2.2');
      return dot;
    }),
  );
  for (const selector of ['.cut-rule']) {
    const line = svg.querySelector(selector)!;
    line.setAttribute('x1', String(plate.cutX));
    line.setAttribute('x2', String(plate.cutX));
  }
  for (const selector of ['.cut-dot', '.cut-ring']) {
    const circle = svg.querySelector(selector)!;
    circle.setAttribute('cx', String(plate.cutX));
    circle.setAttribute('cy', String(plate.cutY));
  }
  svg.querySelector('.cut-label')!.setAttribute('x', String(plate.cutX + 14));
  svg.querySelector('.observed-label')!.setAttribute('x', String(plate.cutX - 200));
  svg.querySelector('.cut-index')!.setAttribute('d', `M${plate.cutX} 792l-7 -12h14z`);
  if (range && Number(range.value) !== plate.cut) range.value = String(plate.cut);
}

// The lines never move while they are drawn: a single clip uncovers them from
// left to right. Animating each of the jagged futures on its own made them jitter.
let finishIntro = () => {};

function wipe(targets: SVGElement[], from: number, to: number, options: { duration: number; delay?: number }) {
  const clip = document.createElementNS(NS, 'clipPath');
  clip.id = `wipe-${targets[0].getAttribute('class')}`;
  const rect = clip.appendChild(document.createElementNS(NS, 'rect'));
  for (const [name, value] of Object.entries({ x: from, y: 0, width: 0, height: PLATE.height })) rect.setAttribute(name, String(value));
  svg!.querySelector('defs')!.append(clip);
  targets.forEach(target => target.setAttribute('clip-path', `url(#${clip.id})`));
  const done = () => {
    targets.forEach(target => target.removeAttribute('clip-path'));
    clip.remove();
  };
  const controls = animate(0, to - from, {
    duration: options.duration,
    delay: options.delay ?? 0,
    ease: [0.45, 0, 0.25, 1],
    onUpdate: width => rect.setAttribute('width', String(width)),
    onComplete: done,
  });
  return () => {
    controls.stop();
    done();
  };
}

function engrave() {
  if (!svg || reduced) return;
  const history = svg.querySelector<SVGPathElement>('.history')!;
  const futures = svg.querySelector<SVGGElement>('.futures')!;
  const median = svg.querySelector<SVGPathElement>('.median')!;
  const cutX = xAt(Number(figure!.dataset.cut));
  // The margins keep the stroke ends inside the clip.
  const past = history.getBBox();
  const ahead = futures.getBBox();
  const wipes = [
    wipe([history], past.x - 4, cutX + 4, { duration: 1.1 }),
    wipe([futures, median], cutX - 4, ahead.x + ahead.width + 4, { duration: 1.8, delay: 0.9 }),
  ];
  const dots = svg.querySelectorAll<SVGCircleElement>('.later circle');
  dots.forEach(dot => (dot.style.opacity = '0'));
  animate(dots, { opacity: [0, 0.75] }, { duration: 0.4, delay: stagger(0.015, { startDelay: 2.4 }) });
  finishIntro = () => wipes.forEach(finish => finish());
}

function enableDragging() {
  if (!svg || !control || !range) return;
  control.hidden = false;
  figure!.dataset.draggable = '';
  range.addEventListener('input', () => redraw(Number(range.value)));
  const toCut = (event: PointerEvent) => {
    const matrix = svg.getScreenCTM();
    if (!matrix) return Number(figure!.dataset.cut);
    const x = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse()).x;
    return (x - xAt(0)) / PLATE.step;
  };
  let dragging = false;
  svg.addEventListener('pointerdown', event => {
    dragging = true;
    figure!.classList.add('dragging');
    svg.setPointerCapture(event.pointerId);
    redraw(toCut(event));
  });
  svg.addEventListener('pointermove', event => {
    if (dragging) redraw(toCut(event));
  });
  const stop = () => {
    dragging = false;
    figure!.classList.remove('dragging');
  };
  svg.addEventListener('pointerup', stop);
  svg.addEventListener('pointercancel', stop);
}

// The real plate: the same cutoff gesture, on data. No intro animation; it is evidence.
function viteCutoff() {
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

function sections() {
  if (reduced) return;
  document.querySelectorAll<HTMLElement>('.section').forEach(section => {
    const rule = section.querySelector('.rule');
    const heading = section.querySelector('h2');
    if (rule) (rule as HTMLElement).style.transform = 'scaleX(0)';
    inView(
      section,
      () => {
        if (rule) animate(rule, { transform: ['scaleX(0)', 'scaleX(1)'] }, { duration: 0.9, ease: [0.16, 1, 0.3, 1] });
        if (heading) animate(heading, { clipPath: ['inset(0 0 100% 0)', 'inset(0 0 0% 0)'], transform: ['translateY(0.2em)', 'translateY(0)'] }, { duration: 0.8, delay: 0.15, ease: [0.16, 1, 0.3, 1] });
      },
      { amount: 0.2 },
    );
  });
  document.querySelectorAll<HTMLElement>('.bar span').forEach(bar => {
    bar.style.transform = 'scaleX(0)';
    inView(bar, () => {
      animate(bar, { transform: ['scaleX(0)', 'scaleX(1)'] }, { duration: 1, delay: 0.1, ease: [0.16, 1, 0.3, 1] });
    }, { amount: 1 });
  });
}

function copyButtons() {
  if (!navigator.clipboard) return;
  document.querySelectorAll<HTMLButtonElement>('.copy').forEach(button => {
    button.hidden = false;
    button.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(button.dataset.copy ?? '');
        button.textContent = 'Copied';
        button.dataset.state = 'done';
      } catch {
        button.textContent = 'Select it';
      }
      setTimeout(() => {
        button.textContent = 'Copy';
        delete button.dataset.state;
      }, 1800);
    });
  });
}

try {
  engrave();
} finally {
  // Release the pre-JS gate in styles.css only after the start state is set, in the same task, so the finished plate never paints.
  document.documentElement.classList.remove('js');
}
enableDragging();
viteCutoff();
sections();
copyButtons();
