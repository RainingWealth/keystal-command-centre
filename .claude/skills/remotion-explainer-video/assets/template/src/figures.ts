/** Every amount shown on screen lives here. Scenes import it; qc.py fails on an amount typed anywhere else. */
export const figures = {
  price: 1_500_000,
  cash: 300_000,
  gap: 1_200_000,
} as const;

// Fails the render if the sums stop adding up.
if (figures.price - figures.cash !== figures.gap) throw new Error('figures.ts: price - cash must equal gap');

export const money = (n: number) => 'S$' + Math.round(n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',');
