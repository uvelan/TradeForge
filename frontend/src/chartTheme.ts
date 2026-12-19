import {ColorType} from 'lightweight-charts';

// Canvas renderers need resolved colors instead of CSS custom properties.
export function chartTheme(host: HTMLElement) {
  const styles = getComputedStyle(host);
  const token = (name: string) => styles.getPropertyValue('--tf-' + name).trim();
  const grid = token('chart-grid');
  return {
    layout: {
      background: {type: ColorType.Solid as const, color: token('bg-canvas')},
      textColor: token('text-muted'),
      fontFamily: token('font-sans'),
      fontSize: 12,
      attributionLogo: true,
    },
    grid: {vertLines: {color: grid}, horzLines: {color: grid}},
  };
}
