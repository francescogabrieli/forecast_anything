// Progressive enhancement: the static page is complete without this script.
import { animate, inView, stagger } from 'motion';
import { PLATE, drawPlate, xAt } from './plate';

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

function draw(path: SVGPathElement, options: { duration: number; delay?: number; opacity?: [number, number] }) {
  const length = path.getTotalLength();
  path.style.strokeDasharray = `${length}`;
  path.style.strokeDashoffset = `${length}`;
  if (options.opacity) path.style.opacity = String(options.opacity[0]);
  const keyframes: Record<string, unknown> = { strokeDashoffset: [length, 0] };
  if (options.opacity) keyframes.opacity = options.opacity;
  return animate(path, keyframes, { duration: options.duration, delay: options.delay ?? 0, ease: [0.16, 1, 0.3, 1] }).then(() => {
    path.style.strokeDasharray = '';
    path.style.strokeDashoffset = '';
  });
}

function engrave() {
  if (!svg || reduced) return;
  draw(svg.querySelector<SVGPathElement>('.history')!, { duration: 1.4 });
  svg.querySelectorAll<SVGPathElement>('.future').forEach((path, i) => draw(path, { duration: 1.5, delay: 0.9 + i * 0.006, opacity: [0, 0.42] }));
  draw(svg.querySelector<SVGPathElement>('.median')!, { duration: 1.2, delay: 1.8 });
  const dots = svg.querySelectorAll<SVGCircleElement>('.later circle');
  dots.forEach(dot => (dot.style.opacity = '0'));
  animate(dots, { opacity: [0, 0.75] }, { duration: 0.4, delay: stagger(0.015, { startDelay: 2.6 }) });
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
sections();
copyButtons();
