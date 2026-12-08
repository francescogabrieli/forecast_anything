// What a player can take away: a line of text and a picture of the score.
export interface Result {
  title: string;
  unit: string;
  you: number;
  model: number;
  won: boolean;
}

export const shareText = (wins: number, total: number) =>
  wins
    ? `I beat a forecasting model in ${wins} of ${total} rounds. Can you?`
    : `A forecasting model beat me in all ${total} rounds. Can you do better?`;

export async function scoreImage(results: Result[], short: (v: number) => string): Promise<string> {
  await Promise.all(['80px Anton', '24px "Libre Caslon Text"', '20px "JetBrains Mono"'].map(f => document.fonts.load(f)));
  const canvas = document.createElement('canvas');
  canvas.width = 1200;
  canvas.height = 630;
  const c = canvas.getContext('2d')!;
  const write = (text: string, x: number, y: number, font: string, fill = '#151310', align: CanvasTextAlign = 'left') => {
    c.font = font;
    c.fillStyle = fill;
    c.textAlign = align;
    c.fillText(text, x, y);
  };
  const rule = (y: number, width = 1.5) => {
    c.fillStyle = '#151310';
    c.fillRect(48, y, 1104, width);
  };
  const wins = results.filter(r => r.won).length;
  c.fillStyle = '#efe7d6';
  c.fillRect(0, 0, 1200, 630);
  write('FORECAST ANYTHING', 48, 62, '34px Anton');
  rule(84);
  write(wins ? 'I BEAT THE MODEL' : 'THE MODEL BEAT ME', 48, 200, '72px Anton');
  write(`${wins || results.length} OF ${results.length}`, 48, 360, '170px Anton', '#b8301c');
  write(wins ? 'Can you?' : 'Can you do better?', 48, 430, 'italic 36px "Libre Caslon Text"');
  results.forEach((r, i) => {
    const y = 150 + i * 74;
    write(r.title.toUpperCase(), 640, y, '30px Anton');
    write(r.won ? 'WIN' : 'LOST', 1152, y, '30px Anton', r.won ? '#2140a8' : '#4a443b', 'right');
    write(`me ${short(r.you)} · model ${short(r.model)}`, 640, y + 26, '17px "JetBrains Mono"', '#4a443b');
    c.fillStyle = 'rgb(21 19 16 / 0.25)';
    c.fillRect(640, y + 38, 512, 1);
  });
  rule(552);
  write('forecast-anything.vercel.app/play', 48, 594, '22px "JetBrains Mono"', '#2140a8');
  return canvas.toDataURL('image/png');
}
